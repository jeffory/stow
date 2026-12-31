#define __STDC_WANT_LIB_EXT1__ 1
#include "stow_net.h"

#include <curl/curl.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#endif

#define BODY_CAP (256u << 20)

/* libcurl is opened at run time: the build of it that macOS ships has no SFTP, so prefer
 * Homebrew's and fall back to the system one with SFTP reported as missing. */
static struct {
    void *lib;
    CURLcode (*global_init)(long);
    CURL *(*easy_init)(void);
    void (*easy_cleanup)(CURL *);
    void (*easy_reset)(CURL *);
    CURLcode (*setopt)(CURL *, CURLoption, ...);
    CURLcode (*perform)(CURL *);
    CURLcode (*getinfo)(CURL *, CURLINFO, ...);
    const char *(*strerror)(CURLcode);
    struct curl_slist *(*slist_append)(struct curl_slist *, const char *);
    void (*slist_free)(struct curl_slist *);
    curl_version_info_data *(*version_info)(CURLversion);
} C;

static pthread_once_t g_once = PTHREAD_ONCE_INIT;
static int32_t g_features;

typedef struct {
    CURL *curl;
    struct curl_slist *lists[4];
    int list_opts[4];
    char error[CURL_ERROR_SIZE];
    uint8_t *body;
    size_t len, cap;
    FILE *file;
    int32_t slot;
    int32_t mode;
    int32_t trust;
    int32_t key_state;
    char fingerprint[96];
    int64_t last;
} Easy;

static struct {
    _Atomic int64_t now;
    _Atomic int32_t cancel;
} g_slots[STOW_SLOTS];

static bool has_protocol(curl_version_info_data *v, const char *name) {
    for (const char *const *p = v->protocols; p && *p; p++)
        if (strcmp(*p, name) == 0) return true;
    return false;
}

static bool load_from(const char *path) {
    void *lib = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!lib) return false;
#define SYM(field, name) \
    *(void **)&C.field = dlsym(lib, name); \
    if (!C.field) { dlclose(lib); return false; }
    SYM(global_init, "curl_global_init")
    SYM(easy_init, "curl_easy_init")
    SYM(easy_cleanup, "curl_easy_cleanup")
    SYM(easy_reset, "curl_easy_reset")
    SYM(setopt, "curl_easy_setopt")
    SYM(perform, "curl_easy_perform")
    SYM(getinfo, "curl_easy_getinfo")
    SYM(strerror, "curl_easy_strerror")
    SYM(slist_append, "curl_slist_append")
    SYM(slist_free, "curl_slist_free_all")
    SYM(version_info, "curl_version_info")
#undef SYM
    C.lib = lib;
    return true;
}

static void load_once(void) {
    stow_tool_paths();
    static const char *const paths[] = {
        "/opt/homebrew/opt/curl/lib/libcurl.4.dylib",
        "/usr/local/opt/curl/lib/libcurl.4.dylib",
        "/usr/lib/libcurl.4.dylib",
        "libcurl.so.4",
    };
    const char *override = getenv("STOW_LIBCURL");
    bool ok = override && *override && load_from(override);
    for (size_t i = 0; !ok && i < sizeof paths / sizeof *paths; i++) ok = load_from(paths[i]);
    if (!ok || C.global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) return;
    curl_version_info_data *v = C.version_info(CURLVERSION_NOW);
    g_features = 1;
    if (has_protocol(v, "sftp")) g_features |= 2;
    if (has_protocol(v, "ftps")) g_features |= 4;
    if (v->version_num >= 0x074b00) g_features |= 8;
}

int32_t stow_net_init(void) {
    pthread_once(&g_once, load_once);
    return g_features;
}

static uint64_t copy_out(const char *s, uint8_t *out, size_t cap) {
    size_t n = s ? strlen(s) : 0;
    if (n > cap) n = cap;
    if (n) memcpy(out, s, n);
    return n;
}

uint64_t stow_net_version(uint8_t *out, size_t cap) {
    if (!(stow_net_init() & 1)) return 0;
    return copy_out(C.version_info(CURLVERSION_NOW)->version, out, cap);
}

static char *dup_text(const uint8_t *s, size_t n) {
    char *t = malloc(n + 1);
    if (!t) return NULL;
    if (n) memcpy(t, s, n);
    t[n] = 0;
    return t;
}

static Easy *easy(uint64_t h) { return (Easy *)(uintptr_t)h; }

uint64_t stow_easy_new(void) {
    if (!(stow_net_init() & 1)) return 0;
    Easy *e = calloc(1, sizeof *e);
    if (!e) return 0;
    e->curl = C.easy_init();
    if (!e->curl) { free(e); return 0; }
    e->slot = -1;
    return (uint64_t)(uintptr_t)e;
}

static void drop_lists(Easy *e) {
    for (int i = 0; i < 4; i++) {
        C.slist_free(e->lists[i]);
        e->lists[i] = NULL;
        e->list_opts[i] = 0;
    }
}

void stow_easy_free(uint64_t h) {
    Easy *e = easy(h);
    if (!e) return;
    C.easy_cleanup(e->curl);
    drop_lists(e);
    free(e->body);
    free(e);
}

void stow_easy_reset(uint64_t h) {
    Easy *e = easy(h);
    if (!e) return;
    C.easy_reset(e->curl); /* keeps live connections */
    drop_lists(e);
    e->len = 0;
    e->error[0] = 0;
    e->fingerprint[0] = 0;
    e->key_state = 0;
    e->trust = 0;
}

int32_t stow_easy_str(uint64_t h, int32_t opt, const uint8_t *s, size_t n) {
    char *t = dup_text(s, n);
    if (!t) return CURLE_OUT_OF_MEMORY;
    CURLcode rc = C.setopt(easy(h)->curl, (CURLoption)opt, t); /* libcurl copies */
    memset_s(t, n + 1, 0, n + 1);
    free(t);
    return (int32_t)rc;
}

int32_t stow_easy_long(uint64_t h, int32_t opt, int64_t v) {
    if (opt >= CURLOPTTYPE_OFF_T) return (int32_t)C.setopt(easy(h)->curl, (CURLoption)opt, (curl_off_t)v);
    return (int32_t)C.setopt(easy(h)->curl, (CURLoption)opt, (long)v);
}

int32_t stow_easy_list(uint64_t h, int32_t opt, const uint8_t *s, size_t n) {
    Easy *e = easy(h);
    for (int i = 0; i < 4; i++) {
        if (e->list_opts[i] && e->list_opts[i] != opt) continue;
        char *t = dup_text(s, n);
        if (!t) return CURLE_OUT_OF_MEMORY;
        struct curl_slist *next = C.slist_append(e->lists[i], t);
        free(t);
        if (!next) return CURLE_OUT_OF_MEMORY;
        e->lists[i] = next;
        e->list_opts[i] = opt;
        return 0;
    }
    return CURLE_BAD_FUNCTION_ARGUMENT;
}

void stow_easy_trust(uint64_t h, int32_t accept_new) { easy(h)->trust = accept_new; }

static size_t on_write(char *p, size_t size, size_t n, void *user) {
    Easy *e = user;
    size_t want = size * n;
    if (e->mode == 1) return fwrite(p, 1, want, e->file);
    if (want > BODY_CAP - e->len) return 0;
    if (e->len + want > e->cap) {
        size_t cap = e->cap ? e->cap : 16384;
        while (cap < e->len + want) cap *= 2;
        uint8_t *next = realloc(e->body, cap);
        if (!next) return 0;
        e->body = next;
        e->cap = cap;
    }
    memcpy(e->body + e->len, p, want);
    e->len += want;
    return want;
}

static size_t on_read(char *p, size_t size, size_t n, void *user) {
    Easy *e = user;
    size_t got = fread(p, size, n, e->file);
    return got == 0 && ferror(e->file) ? CURL_READFUNC_ABORT : got * size;
}

static int on_seek(void *user, curl_off_t at, int origin) {
    return fseeko(((Easy *)user)->file, at, origin) == 0 ? CURL_SEEKFUNC_OK : CURL_SEEKFUNC_FAIL;
}

static _Atomic int32_t g_quit;
void stow_net_quit(void) {
    atomic_store(&g_quit, 1);
    stow_tunnel_quit();
}
int32_t stow_net_quitting(void) { return atomic_load(&g_quit); }

static int on_progress(void *user, curl_off_t dt, curl_off_t dn, curl_off_t ut, curl_off_t un) {
    (void)dt; (void)ut;
    Easy *e = user;
    if (atomic_load(&g_quit)) return 1;
    if (e->slot < 0) return 0;
    int64_t now = dn > un ? dn : un;
    if (e->file && now != e->last) {
        atomic_fetch_add(&g_slots[e->slot].now, now - e->last);
        e->last = now;
    }
    return atomic_load(&g_slots[e->slot].cancel);
}

static int on_host_key(CURL *c, const struct curl_khkey *known, const struct curl_khkey *found,
                       enum curl_khmatch match, void *user) {
    (void)c; (void)known;
    Easy *e = user;
    size_t n = found->len;
    uint8_t *raw = NULL;
    if (n) {
        raw = malloc(n);
        if (raw) memcpy(raw, found->key, n);
    } else if (found->key) {
        /* base64 */
        size_t len = strlen(found->key);
        raw = malloc(len);
        uint32_t acc = 0;
        int bits = 0;
        for (size_t i = 0; raw && i < len; i++) {
            char ch = found->key[i];
            int v = ch >= 'A' && ch <= 'Z' ? ch - 'A' : ch >= 'a' && ch <= 'z' ? ch - 'a' + 26
                : ch >= '0' && ch <= '9' ? ch - '0' + 52 : ch == '+' ? 62 : ch == '/' ? 63 : -1;
            if (v < 0) break;
            acc = acc << 6 | (uint32_t)v;
            bits += 6;
            if (bits >= 8) { bits -= 8; raw[n++] = (uint8_t)(acc >> bits); }
        }
    }
#ifdef __APPLE__
    if (raw) {
        static const char abc[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        uint8_t d[CC_SHA256_DIGEST_LENGTH + 1] = {0};
        CC_SHA256(raw, (CC_LONG)n, d);
        size_t o = (size_t)snprintf(e->fingerprint, sizeof e->fingerprint, "SHA256:");
        for (int i = 0; i < 43; i++) {
            int bit = i * 6, at = bit / 8, shift = 10 - bit % 8;
            uint32_t two = (uint32_t)d[at] << 8 | d[at + 1];
            e->fingerprint[o++] = abc[two >> shift & 63];
        }
        e->fingerprint[o] = 0;
    }
#endif
    free(raw);
    if (match == CURLKHMATCH_OK) { e->key_state = 0; return CURLKHSTAT_FINE; }
    if (match == CURLKHMATCH_MISSING) {
        e->key_state = 1;
        return e->trust ? CURLKHSTAT_FINE_ADD_TO_FILE : CURLKHSTAT_REJECT;
    }
    e->key_state = 2;
    return CURLKHSTAT_REJECT;
}

int32_t stow_easy_perform(uint64_t h, int32_t mode, const uint8_t *path, size_t n, int32_t slot) {
    Easy *e = easy(h);
    CURL *c = e->curl;
    e->len = 0;
    e->mode = mode;
    e->last = 0;
    e->error[0] = 0;
    e->slot = slot >= 0 && slot < STOW_SLOTS ? slot : -1;
    e->file = NULL;
    if (mode == 1 || mode == 2) {
        char *p = dup_text(path, n);
        if (!p) return CURLE_OUT_OF_MEMORY;
        e->file = fopen(p, mode == 1 ? "wb" : "rb");
        int err = errno;
        free(p);
        if (!e->file) return 1000 + err;
        fcntl(fileno(e->file), F_SETFD, FD_CLOEXEC);
        setvbuf(e->file, NULL, _IOFBF, 256 * 1024);
    }
    C.setopt(c, CURLOPT_ERRORBUFFER, e->error);
    C.setopt(c, CURLOPT_NOSIGNAL, 1L);
    C.setopt(c, CURLOPT_WRITEFUNCTION, on_write);
    C.setopt(c, CURLOPT_WRITEDATA, e);
    C.setopt(c, CURLOPT_XFERINFOFUNCTION, on_progress);
    C.setopt(c, CURLOPT_XFERINFODATA, e);
    C.setopt(c, CURLOPT_NOPROGRESS, 0L);
    if (g_features & 2) {
        C.setopt(c, CURLOPT_SSH_KEYFUNCTION, on_host_key);
        C.setopt(c, CURLOPT_SSH_KEYDATA, e);
    }
    if (mode == 2) {
        struct stat st;
        if (fstat(fileno(e->file), &st) != 0 || !S_ISREG(st.st_mode)) { fclose(e->file); e->file = NULL; return 1000 + EINVAL; }
        C.setopt(c, CURLOPT_UPLOAD, 1L);
        C.setopt(c, CURLOPT_READFUNCTION, on_read);
        C.setopt(c, CURLOPT_READDATA, e);
        C.setopt(c, CURLOPT_SEEKFUNCTION, on_seek);
        C.setopt(c, CURLOPT_SEEKDATA, e);
        C.setopt(c, CURLOPT_INFILESIZE_LARGE, (curl_off_t)st.st_size);
        C.setopt(c, CURLOPT_UPLOAD_BUFFERSIZE, 1L << 20);
    }
    if (mode == 1) C.setopt(c, CURLOPT_BUFFERSIZE, 512L * 1024);
    if (mode == 3) C.setopt(c, CURLOPT_NOBODY, 1L);
    for (int i = 0; i < 4; i++)
        if (e->lists[i]) C.setopt(c, (CURLoption)e->list_opts[i], e->lists[i]);
    CURLcode rc = C.perform(c);
    int32_t out = (int32_t)rc;
    if (e->file) {
        /* A full disk can surface only here, so a failed flush must fail the download. */
        int bad = fclose(e->file);
        int err = errno;
        e->file = NULL;
        if (bad && mode == 1 && rc == CURLE_OK) out = 1000 + err;
    }
    if (rc != CURLE_OK && !e->error[0]) snprintf(e->error, sizeof e->error, "%s", C.strerror(rc));
    return out;
}

uint64_t stow_easy_body_len(uint64_t h) { return easy(h)->len; }

uint64_t stow_easy_body(uint64_t h, uint8_t *out, size_t cap) {
    Easy *e = easy(h);
    size_t n = e->len < cap ? e->len : cap;
    if (n) memcpy(out, e->body, n);
    if (e->cap > (4u << 20)) { free(e->body); e->body = NULL; e->cap = e->len = 0; }
    return n;
}

int64_t stow_easy_status(uint64_t h) {
    long code = 0;
    C.getinfo(easy(h)->curl, CURLINFO_RESPONSE_CODE, &code);
    return code;
}

uint64_t stow_easy_text(uint64_t h, int32_t what, uint8_t *out, size_t cap) {
    Easy *e = easy(h);
    if (what == 0) return copy_out(e->error, out, cap);
    if (what == 2) return copy_out(e->fingerprint, out, cap);
    char *path = NULL;
    C.getinfo(e->curl, CURLINFO_FTP_ENTRY_PATH, &path);
    return copy_out(path, out, cap);
}

int32_t stow_easy_host_key_state(uint64_t h) { return easy(h)->key_state; }

void stow_slot_arm(int32_t slot) {
    atomic_store(&g_slots[slot].now, 0);
    atomic_store(&g_slots[slot].cancel, 0);
}
void stow_slot_cancel(int32_t slot) { atomic_store(&g_slots[slot].cancel, 1); }
int32_t stow_slot_cancelled(int32_t slot) { return slot < 0 ? 0 : atomic_load(&g_slots[slot].cancel); }
int64_t stow_slot_now(int32_t slot) { return atomic_load(&g_slots[slot].now); }

static int g_pipe[2] = {-1, -1};
static pthread_once_t g_pipe_once = PTHREAD_ONCE_INIT;

static void open_pipe(void) {
    if (pipe(g_pipe) != 0) return;
    for (int i = 0; i < 2; i++) {
        fcntl(g_pipe[i], F_SETFL, O_NONBLOCK);
        fcntl(g_pipe[i], F_SETFD, FD_CLOEXEC);
    }
}

int32_t stow_wake_fd(void) {
    pthread_once(&g_pipe_once, open_pipe);
    return g_pipe[0];
}
void stow_wake(void) {
    pthread_once(&g_pipe_once, open_pipe);
    ssize_t n = write(g_pipe[1], "w", 1); /* a full pipe is already a pending wake */
    (void)n;
}
void stow_wake_drain(void) {
    char buf[256];
    while (read(g_pipe[0], buf, sizeof buf) > 0) {}
}
