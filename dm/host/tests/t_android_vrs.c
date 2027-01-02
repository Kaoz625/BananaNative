#include <assert.h>
#include <stdio.h>
#include "../../gfx/vk_android/vka_vrs.h"

int main(void) {
    vkvr_target t = {1, 1, 1, 1, 1, 1920, 1080};
    assert(vkvr_candidate(t));
#define SKIP(field, value) do { vkvr_target a = t; a.field = value; assert(!vkvr_candidate(a)); } while (0)
    SKIP(hdr, 0); SKIP(depth, 0); SKIP(colors, 0); SKIP(colors, 3);
    SKIP(samples, 4); SKIP(layers, 2); SKIP(width, 256); SKIP(height, 128);
#undef SKIP

    assert(vkvr_screen(1920, 1080, 0, 0, 1920, 1080, 0, 0, 1920, 1080));
    assert(vkvr_screen(1920, 1080, 0, 972, 1728, -972, 0, 0, 1920, 1080));
    assert(!vkvr_screen(1920, 1080, 0, 0, 1920, 540, 0, 0, 1920, 1080));
    assert(!vkvr_screen(1920, 1080, 0, 0, 960, 540, 0, 0, 1920, 1080));
    assert(!vkvr_screen(1920, 1080, 0, 972, 1728, -972, 1, 0, 1727, 972));
    assert(!vkvr_screen(1920, 1080, 0, 0, 1920, 1080, 0, 0, 1920, 900));

    vkvr_draw d = {.screen_triangle = 1, .full_view = 1, .rgb = 1, .sampled = 1};
    assert(vkvr_auto(d));
#define SKIP(field, value) do { vkvr_draw a = d; a.field = value; assert(!vkvr_auto(a)); } while (0)
    SKIP(screen_triangle, 0); SKIP(full_view, 0); SKIP(rgb, 0); SKIP(sampled, 0);
    SKIP(writes, 1); SKIP(discard, 1); SKIP(depth_write, 1); SKIP(stencil_write, 1); SKIP(coverage, 1);
#undef SKIP

    // A maximum of 4x4 does not guarantee 4x4 with the pass's sample count.
    assert(vkvr_rate(0, 0, 1, 2) == 1);
    assert(vkvr_rate(3, 1, 1, 1) == 1);
    assert(vkvr_rate(3, 1, 1, 2) == 2);
    assert(vkvr_rate(3, 1, 1, 4) == 4);
    assert(vkvr_rate(3, 1, 2, 4) == 2);
    assert(vkvr_rate(3, 1, 4, 4) == 1);
    puts("t_android_vrs: ok");
}
