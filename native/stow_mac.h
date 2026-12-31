/* macOS integration that ui 0.0.28 leaves out: Finder drops into the window, double
 * clicks on its title strip, the Trash, and the Dock icon. */
#ifndef STOW_MAC_H
#define STOW_MAC_H
#include <stddef.h>
#include <stdint.h>
/* Accept file drops on the app's window. Safe to call every turn; returns 1 once installed. */
int32_t stow_drop_install(void);
/* 0: nothing new, 1: hovering at x,y, 2: left, 3: dropped at x,y */
int32_t stow_drop_poll(float *x, float *y);
/* NUL-separated paths of the last drop. */
uint64_t stow_drop_paths(uint8_t *out, size_t cap);
/* From now on a double click in the top `height` points of the window fills the screen or goes back,
 * or does what System Settings says instead. Call once. */
void stow_title_install(float height);
int32_t stow_trash(const uint8_t *path, size_t n);
/* Bounce the Dock icon once, unless the app is already in front. */
void stow_attention(void);
#endif
