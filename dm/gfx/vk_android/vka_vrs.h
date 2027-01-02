// Automatic fragment shading for unprofiled games. Target formats alone
// cannot distinguish a fullscreen effect from geometry in the same pass.
#pragma once
#include <stdint.h>

typedef struct {
    int hdr, depth, colors, samples, layers;
    uint32_t width, height;
} vkvr_target;

static inline int vkvr_candidate(vkvr_target t) {
    // Avoid small lookup tables, ordinary UI targets and deferred G-buffers.
    return t.hdr && t.depth && t.colors == 1 && t.samples == 1 && t.layers == 1 &&
           t.width >= 640 && t.height >= 360;
}

// Dynamic resolution often renders into the top-left portion of a larger
// allocation. Accept a proportional viewport, including the flipped Y form,
// only if the scissor covers it and it spans at least half the target area.
static inline int vkvr_screen(uint32_t w, uint32_t h, float x, float y, float vw, float vh,
                              int32_t sx, int32_t sy, uint32_t sw, uint32_t sh) {
    if (x != 0 || sx != 0 || sy != 0 || y != (vh < 0 ? -vh : 0)) return 0;
    if (vh < 0) vh = -vh;
    if (vw <= 0 || vh <= 0 || vw > w || vh > h || sw < vw || sh < vh) return 0;
    float delta = vw * h - vh * w;
    return delta >= -(float)w && delta <= (float)w && 2 * vw * vh >= (float)w * h;
}

typedef struct {
    int screen_triangle, full_view, rgb, sampled;
    int writes, discard, depth_write, stencil_write, coverage;
} vkvr_draw;

static inline int vkvr_auto(vkvr_draw d) {
    return d.screen_triangle && d.full_view && d.rgb && d.sampled &&
           !d.writes && !d.discard && !d.depth_write && !d.stencil_write && !d.coverage;
}

// Bits are VkSampleCountFlags reported for each square fragment size.
static inline unsigned vkvr_rate(unsigned two, unsigned four, unsigned samples, int requested) {
    if (requested >= 4 && (four & samples)) return 4;
    return requested >= 2 && (two & samples) ? 2 : 1;
}
