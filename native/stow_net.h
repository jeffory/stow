/* Thin C ABI over libcurl. Policy lives in Blood; this file only owns what C must:
 * variadic setopt calls, callbacks, FILE streams and cross-thread progress slots. */
#ifndef STOW_NET_H
#define STOW_NET_H
#include <stddef.h>
#include <stdint.h>

#define STOW_SLOTS 16
#define STOW_TUNNELS 16

/* Library */
int32_t stow_net_init(void); /* bit 0: loaded, bit 1: sftp, bit 2: ftps, bit 3: aws-sigv4 */
uint64_t stow_net_version(uint8_t *out, size_t cap);

/* Handles. One handle belongs to one thread at a time and keeps its connections between resets. */
uint64_t stow_easy_new(void);
void stow_easy_free(uint64_t h);
void stow_easy_reset(uint64_t h);
int32_t stow_easy_str(uint64_t h, int32_t opt, const uint8_t *s, size_t n);
int32_t stow_easy_long(uint64_t h, int32_t opt, int64_t v);
int32_t stow_easy_list(uint64_t h, int32_t opt, const uint8_t *s, size_t n);
/* 0 refuses unknown SSH host keys, 1 records an unknown key. Changed keys always fail. */
void stow_easy_trust(uint64_t h, int32_t accept_new);

/* mode 0: body to memory, 1: download to path, 2: upload from path, 3: no body.
 * slot < 0 opts out of progress. Returns a CURLcode, or 1000 + errno for local file errors. */
int32_t stow_easy_perform(uint64_t h, int32_t mode, const uint8_t *path, size_t n, int32_t slot);
uint64_t stow_easy_body_len(uint64_t h);
uint64_t stow_easy_body(uint64_t h, uint8_t *out, size_t cap);
int64_t stow_easy_status(uint64_t h);
/* what 0: error text, 1: entry path, 2: SSH fingerprint */
uint64_t stow_easy_text(uint64_t h, int32_t what, uint8_t *out, size_t cap);
int32_t stow_easy_host_key_state(uint64_t h); /* 0 known, 1 unknown, 2 changed */

/* Progress slots shared with the UI thread. */
void stow_slot_arm(int32_t slot);
void stow_slot_cancel(int32_t slot);
int32_t stow_slot_cancelled(int32_t slot);
int64_t stow_slot_now(int32_t slot);
/* Aborts every request at its next progress callback and ends the tunnels, so the app can quit. */
void stow_net_quit(void);
int32_t stow_net_quitting(void);

/* Command line helpers. `words` are the program and its arguments, separated by NUL; "aws" stands
 * for $STOW_AWS when that is set. The results below zero are shared by both kinds. */
#define STOW_TOOL_FAILED (-1)
#define STOW_TOOL_CANCELLED (-2)
#define STOW_TOOL_TIMEOUT (-3)
#define STOW_TOOL_MISSING (-4)
void stow_tool_paths(void); /* adds Homebrew's folders to PATH; before any thread starts */
/* Runs to the end and returns the exit status. */
int32_t stow_tool_run(const uint8_t *words, size_t n, int32_t seconds, int32_t slot);
/* The end of what this thread's last helper printed. */
uint64_t stow_tool_text(uint8_t *out, size_t cap);

/* Tunnels: helpers that forward a local port and print it. Workers with the same key share one. */
int32_t stow_tunnel_hold(const uint8_t *key, size_t n); /* an id, or -1 when all are taken */
void stow_tunnel_release(int32_t id);
/* The local port, after starting the helper if it is not running. Needs a hold. */
int32_t stow_tunnel_port(int32_t id, const uint8_t *words, size_t n, int32_t slot);
/* Whether the helper has printed this. */
int32_t stow_tunnel_heard(int32_t id, const uint8_t *s, size_t n);
/* Ends a tunnel that has stopped answering, unless another worker holds it. */
void stow_tunnel_drop(int32_t id);
/* Ends every tunnel that nobody holds and whose key is not among these, separated by NUL. */
void stow_tunnel_keep(const uint8_t *keys, size_t n);
/* 1 if the caller must lend a login key now, because the last is older than this; others wait
 * until it calls `lent`. */
int32_t stow_tunnel_claim(int32_t id, int32_t seconds, int32_t slot);
void stow_tunnel_lent(int32_t id, int32_t ok);
void stow_tunnel_quit(void);

/* A self-pipe that lets workers wake the window loop. */
int32_t stow_wake_fd(void);
void stow_wake(void);
void stow_wake_drain(void);
#endif
