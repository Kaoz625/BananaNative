// The compiling-shaders screen on Linux (linux/host/prepare_screen.c): the words and the picture. front_sdl.c draws it and takes Skip, vka_present.c shows it
#pragma once
#include <stddef.h>
#include <stdint.h>
typedef struct { int done, total, left; } prep_state;   // left: seconds, -1 not known yet
// The host's answer (vka_pso.c nxhost_pso_prepare_status, "<taken> <total> <seconds left or -1>"); 0 = no hold to show
int prep_parse(const char *s, prep_state *st);
void prep_count(const prep_state *st, char *buf, size_t n);   // "812 of 1,875"
void prep_left(const prep_state *st, char *buf, size_t n);    // "About 40 s left"
typedef struct { uint8_t *px; int w, h; int bx, by, bw, bh; } prep_pic;   // RGBA8, rows packed; b*: the Skip button in it (bw 0: none)
// The picture for a window of win_w x win_h, shown in its middle; st NULL: the hold is over, the game has not drawn yet. 1 = drawn (px is the caller's to free)
int prep_draw(const prep_state *st, int win_w, int win_h, prep_pic *out);
// 1 when the window's pixel x, y is on the Skip button of a picture shown in the middle of the window
int prep_on_skip(const prep_pic *p, int win_w, int win_h, float x, float y);
