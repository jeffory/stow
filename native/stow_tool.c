/* Command line helpers: short runs, and tunnels that stay open while several workers use them.
 * Which command to run and what its output means is decided in Blood. */
#include "stow_net.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

#define TEXT 4096
#define SECOND 1000000000ll
#define OPEN_LIMIT (60 * SECOND)
#define CLOSE_LIMIT (2 * SECOND)

typedef struct {
    char bytes[TEXT];
    size_t len;
} Text;

enum { IDLE, OPENING, READY, CLOSING };

typedef struct {
    char key[512];
    int state, holders, port;
    bool wanted, claimed;
    pid_t pid; /* zero once reaped, so a signal can never reach a stranger */
    int fd;
    int64_t since;       /* when the state began */
    int64_t asked, lent; /* when a key was being lent, and when that last worked */
    Text text;
} Tunnel;

static Tunnel g_tunnels[STOW_TUNNELS];
static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_change = PTHREAD_COND_INITIALIZER;
static _Thread_local Text g_said;

static int64_t now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * SECOND + t.tv_nsec;
}

/* Keeps the end, which is where a command says what went wrong. */
static void add_text(Text *t, const char *s, size_t n) {
    if (n > TEXT / 2) { s += n - TEXT / 2; n = TEXT / 2; }
    if (t->len + n >= TEXT) {
        size_t cut = t->len - (TEXT / 2 - 1);
        memmove(t->bytes, t->bytes + cut, t->len - cut);
        t->len -= cut;
    }
    memcpy(t->bytes + t->len, s, n);
    t->len += n;
    t->bytes[t->len] = 0;
}

static bool stopped(int32_t slot) { return stow_net_quitting() || (slot >= 0 && stow_slot_cancelled(slot)); }

void stow_tool_paths(void) {
    /* An app opened from Finder has only the system's own folders in PATH. */
    const char *path = getenv("PATH"), *home = getenv("HOME");
    char all[8192];
    int n = snprintf(all, sizeof all, "%s:/opt/homebrew/bin:/usr/local/bin:%s/.local/bin", path && *path ? path : "/usr/bin:/bin:/usr/sbin:/sbin", home ? home : "");
    if (n > 0 && (size_t)n < sizeof all) setenv("PATH", all, 1);
    setenv("AWS_PAGER", "", 1);
    setenv("AWS_CLI_AUTO_PROMPT", "off", 1);
}

/* Starts NUL-separated `words` in a process group of its own, with output and errors on one pipe. */
static int start(const uint8_t *words, size_t n, pid_t *pid, int *out) {
    char *copy = malloc(n + 1);
    char *argv[32];
    int argc = 0, fds[2];
    if (!copy) return ENOMEM;
    memcpy(copy, words, n);
    copy[n] = 0;
    for (size_t i = 0; i <= n && argc < 31; i += strlen(copy + i) + 1) argv[argc++] = copy + i;
    argv[argc] = NULL;
    char *own = getenv("STOW_AWS");
    if (own && *own && strcmp(argv[0], "aws") == 0) argv[0] = own;
    if (pipe(fds) != 0) { int err = errno; free(copy); return err; }
    fcntl(fds[0], F_SETFD, FD_CLOEXEC);
    fcntl(fds[1], F_SETFD, FD_CLOEXEC);

    posix_spawn_file_actions_t files;
    posix_spawnattr_t attr;
    sigset_t none, all;
    sigemptyset(&none);
    sigfillset(&all);
    posix_spawn_file_actions_init(&files);
    posix_spawn_file_actions_addopen(&files, 0, "/dev/null", O_RDONLY, 0);
    posix_spawn_file_actions_adddup2(&files, fds[1], 1);
    posix_spawn_file_actions_adddup2(&files, fds[1], 2);
    posix_spawnattr_init(&attr);
    posix_spawnattr_setpgroup(&attr, 0);
    posix_spawnattr_setsigmask(&attr, &none);
    posix_spawnattr_setsigdefault(&attr, &all);
    short flags = POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF;
#ifdef POSIX_SPAWN_CLOEXEC_DEFAULT
    flags |= POSIX_SPAWN_CLOEXEC_DEFAULT;
#endif
    posix_spawnattr_setflags(&attr, flags);
    int err = posix_spawnp(pid, argv[0], &files, &attr, argv, environ);
    posix_spawnattr_destroy(&attr);
    posix_spawn_file_actions_destroy(&files);
    close(fds[1]);
    if (err) close(fds[0]);
    else *out = fds[0];
    free(copy);
    return err;
}

static int32_t not_started(int err) {
    g_said.len = 0;
    add_text(&g_said, strerror(err), strlen(strerror(err)));
    return err == ENOENT ? STOW_TOOL_MISSING : STOW_TOOL_FAILED;
}

uint64_t stow_tool_text(uint8_t *out, size_t cap) {
    size_t n = g_said.len < cap ? g_said.len : cap;
    if (n) memcpy(out, g_said.bytes, n);
    return n;
}

int32_t stow_tool_run(const uint8_t *words, size_t n, int32_t seconds, int32_t slot) {
    pid_t pid;
    int fd, status = 0;
    g_said.len = 0;
    if (stopped(slot)) return STOW_TOOL_CANCELLED;
    int err = start(words, n, &pid, &fd);
    if (err) return not_started(err);
    int64_t end = now_ns() + seconds * SECOND;
    int32_t failed = 0;
    while (!failed) {
        struct pollfd p = {fd, POLLIN, 0};
        if (poll(&p, 1, 100) > 0) {
            char buf[1024];
            ssize_t got = read(fd, buf, sizeof buf);
            if (got == 0) break;
            if (got > 0) add_text(&g_said, buf, (size_t)got);
        }
        if (stopped(slot)) failed = STOW_TOOL_CANCELLED;
        else if (now_ns() > end) failed = STOW_TOOL_TIMEOUT;
    }
    close(fd);
    if (failed) kill(-pid, SIGKILL);
    while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    if (failed) return failed;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}

/* Call with the lock held. SIGINT is what the AWS plugin takes as "end the session". */
static void close_tunnel(Tunnel *t) {
    if (t->state != OPENING && t->state != READY) return;
    t->state = CLOSING;
    t->port = 0;
    t->since = now_ns();
    if (t->pid > 0) kill(-t->pid, SIGINT);
    pthread_cond_broadcast(&g_change);
}

/* Reads one tunnel's output until it ends. The plugin prints its port before "Waiting". */
static void *watch(void *arg) {
    Tunnel *t = arg;
    int fd = t->fd;
    while (true) {
        struct pollfd p = {fd, POLLIN, 0};
        int ready = poll(&p, 1, 200);
        pthread_mutex_lock(&g_lock);
        if (t->state == CLOSING && now_ns() - t->since > CLOSE_LIMIT) kill(-t->pid, SIGKILL);
        pthread_mutex_unlock(&g_lock);
        if (ready <= 0) continue;
        char buf[1024];
        ssize_t got = read(fd, buf, sizeof buf);
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0) break;
        pthread_mutex_lock(&g_lock);
        add_text(&t->text, buf, (size_t)got);
        if (t->state == OPENING) {
            const char *at = strstr(t->text.bytes, "Port ");
            int port = 0;
            if (at && strstr(at, "Waiting for connections") && sscanf(at, "Port %d opened", &port) == 1 && port > 0 && port < 65536) {
                t->port = port;
                t->state = READY;
                pthread_cond_broadcast(&g_change);
            }
        }
        pthread_mutex_unlock(&g_lock);
    }
    close(fd);
    for (int i = 0;; i++) {
        pthread_mutex_lock(&g_lock);
        pid_t got = waitpid(t->pid, NULL, WNOHANG);
        if (got != 0 && !(got < 0 && errno == EINTR)) {
            t->pid = 0;
            t->port = 0;
            t->state = IDLE;
            pthread_cond_broadcast(&g_change);
            pthread_mutex_unlock(&g_lock);
            return NULL;
        }
        if (i == 100) kill(-t->pid, SIGKILL);
        pthread_mutex_unlock(&g_lock);
        usleep(20000);
    }
}

static void wait_change(void) {
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    t.tv_nsec += 100000000;
    if (t.tv_nsec >= SECOND) { t.tv_nsec -= SECOND; t.tv_sec++; }
    pthread_cond_timedwait(&g_change, &g_lock, &t);
}

int32_t stow_tunnel_hold(const uint8_t *key, size_t n) {
    int32_t id = -1;
    if (n == 0 || n >= sizeof g_tunnels[0].key || memchr(key, 0, n)) return -1;
    pthread_mutex_lock(&g_lock);
    for (int32_t i = 0; i < STOW_TUNNELS; i++) {
        Tunnel *t = &g_tunnels[i];
        if (strlen(t->key) == n && memcmp(t->key, key, n) == 0) { id = i; break; }
        if (id < 0 && t->holders == 0 && t->state == IDLE && !t->wanted) id = i;
    }
    if (id >= 0) {
        Tunnel *t = &g_tunnels[id];
        if (strlen(t->key) != n || memcmp(t->key, key, n) != 0) {
            memcpy(t->key, key, n);
            t->key[n] = 0;
            t->lent = 0;
            t->text.len = 0;
            t->text.bytes[0] = 0;
        }
        t->holders++;
    }
    pthread_mutex_unlock(&g_lock);
    return id;
}

void stow_tunnel_release(int32_t id) {
    pthread_mutex_lock(&g_lock);
    g_tunnels[id].holders--;
    pthread_mutex_unlock(&g_lock);
}

int32_t stow_tunnel_port(int32_t id, const uint8_t *words, size_t n, int32_t slot) {
    Tunnel *t = &g_tunnels[id];
    int32_t out = 0;
    bool tried = false;
    g_said.len = 0;
    pthread_mutex_lock(&g_lock);
    while (!out) {
        if (stopped(slot)) out = STOW_TOOL_CANCELLED;
        else if (t->state == READY) out = t->port;
        else if (t->state == IDLE && tried) out = STOW_TOOL_FAILED;
        else if (t->state == IDLE) {
            pthread_t thread;
            t->text.len = 0;
            t->text.bytes[0] = 0;
            int err = start(words, n, &t->pid, &t->fd);
            if (err) { t->pid = 0; out = not_started(err); break; }
            t->state = OPENING;
            t->since = now_ns();
            tried = true;
            if (pthread_create(&thread, NULL, watch, t) == 0) { pthread_detach(thread); continue; }
            kill(-t->pid, SIGKILL);
            waitpid(t->pid, NULL, 0);
            close(t->fd);
            t->pid = 0;
            t->state = IDLE;
        } else if (t->state == OPENING && now_ns() - t->since > OPEN_LIMIT) {
            close_tunnel(t);
            out = STOW_TOOL_TIMEOUT;
        } else {
            /* Someone else's attempt counts as this caller's too. */
            if (t->state == OPENING) tried = true;
            wait_change();
        }
    }
    if (out == STOW_TOOL_FAILED || out == STOW_TOOL_TIMEOUT) add_text(&g_said, t->text.bytes, t->text.len);
    pthread_mutex_unlock(&g_lock);
    return out;
}

int32_t stow_tunnel_heard(int32_t id, const uint8_t *s, size_t n) {
    pthread_mutex_lock(&g_lock);
    int32_t found = memmem(g_tunnels[id].text.bytes, g_tunnels[id].text.len, s, n) != NULL;
    pthread_mutex_unlock(&g_lock);
    return found;
}

void stow_tunnel_drop(int32_t id) {
    pthread_mutex_lock(&g_lock);
    if (g_tunnels[id].holders <= 1) close_tunnel(&g_tunnels[id]);
    pthread_mutex_unlock(&g_lock);
}

void stow_tunnel_keep(const uint8_t *keys, size_t n) {
    pthread_mutex_lock(&g_lock);
    for (int i = 0; i < STOW_TUNNELS; i++) {
        Tunnel *t = &g_tunnels[i];
        size_t len = strlen(t->key);
        t->wanted = false;
        for (size_t a = 0; len && a < n;) {
            const uint8_t *end = memchr(keys + a, 0, n - a);
            size_t b = end ? (size_t)(end - keys) : n;
            if (b - a == len && memcmp(keys + a, t->key, len) == 0) t->wanted = true;
            a = b + 1;
        }
        if (!t->wanted && t->holders == 0) close_tunnel(t);
    }
    pthread_mutex_unlock(&g_lock);
}

int32_t stow_tunnel_claim(int32_t id, int32_t seconds, int32_t slot) {
    Tunnel *t = &g_tunnels[id];
    int32_t mine = 0;
    pthread_mutex_lock(&g_lock);
    while (t->claimed && !stopped(slot)) wait_change();
    if (!t->claimed && (t->lent == 0 || now_ns() - t->lent > seconds * SECOND)) {
        t->claimed = true;
        t->asked = now_ns();
        mine = 1;
    }
    pthread_mutex_unlock(&g_lock);
    return mine;
}

void stow_tunnel_lent(int32_t id, int32_t ok) {
    pthread_mutex_lock(&g_lock);
    g_tunnels[id].claimed = false;
    g_tunnels[id].lent = ok ? g_tunnels[id].asked : 0;
    pthread_cond_broadcast(&g_change);
    pthread_mutex_unlock(&g_lock);
}

void stow_tunnel_quit(void) {
    int64_t begun = now_ns();
    pthread_mutex_lock(&g_lock);
    for (int i = 0; i < STOW_TUNNELS; i++) close_tunnel(&g_tunnels[i]);
    while (true) {
        int left = 0;
        int64_t waited = now_ns() - begun;
        for (int i = 0; i < STOW_TUNNELS; i++) {
            if (g_tunnels[i].pid <= 0) continue;
            left++;
            if (waited > CLOSE_LIMIT) kill(-g_tunnels[i].pid, SIGKILL);
        }
        if (!left || waited > CLOSE_LIMIT + SECOND) break;
        wait_change();
    }
    pthread_mutex_unlock(&g_lock);
}
