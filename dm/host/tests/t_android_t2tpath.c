// How a texture-to-texture copy is done on Vulkan (dm/gfx/vk_android/vka_t2tpath.h): a plain copy when it can be one; a scaled or mirrored copy is a blit only into a format the
// driver reports as a blit destination. Vulkan does not require BLIT_DST for depth formats, and Adreno 830's system driver has none for D16, D32, D24S8 or D32S8. Mario Tennis
// Fever fills its 7168x7168 static shadow map's level 1 with a scaled depth copy from level 0; blitted there, the level stayed unwritten and far shadows were lost
#include <stdio.h>
#include "../../gfx/vk_android/vka_t2tpath.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    enum { COLOR = 0, UINT = 1, DEPTH = 3, STENCIL = 4, DS = 5 };
    CHECK(t2t_block_extent(0, 1020, 1020, 8) == 1020, "source copy extends past its right edge");
    CHECK(t2t_block_extent(0, 1020, 1024, 8) == 1024, "destination copy misses the padded block");
    CHECK(t2t_block_extent(0, 358, 358, 8) == 358 && t2t_block_extent(0, 358, 1024, 8) == 360,
          "source and destination heights need different edge extents");
    CHECK(t2t_block_extent(16, 7, 23, 8) == 7 && t2t_block_extent(16, 7, 40, 8) == 8,
          "edge padding uses the space after the offset");
    CHECK(!t2t_block_extent(4, 8, 24, 8) && !t2t_block_extent(16, 9, 24, 8), "illegal block offset or size accepted");
    CHECK(t2t_path(1, DEPTH, DEPTH, 0, 0, 0) == T2T_COPY, "a same-size depth copy was not a plain copy");
    CHECK(t2t_path(1, COLOR, COLOR, 0, 0, 1) == T2T_COPY, "a same-size colour copy was not a plain copy");
    CHECK(t2t_path(0, COLOR, COLOR, 0, 0, 1) == T2T_BLIT, "a scaled colour copy into a blit destination was not a blit");
    CHECK(t2t_path(0, DEPTH, DEPTH, 0, 0, 1) == T2T_BLIT, "a scaled depth copy into a format that is a blit destination was not a blit");
    CHECK(t2t_path(0, DEPTH, DEPTH, 0, 0, 0) == T2T_DEPTH_DRAW, "a scaled depth copy into a format that is no blit destination was not drawn (the shadow map's level 1 stays unwritten)");
    CHECK(t2t_path(0, DS, DS, 0, 0, 0) == T2T_NONE, "a scaled depth-stencil copy into no blit destination was blitted (invalid; a draw cannot write stencil)");
    CHECK(t2t_path(0, STENCIL, STENCIL, 0, 0, 0) == T2T_NONE, "a scaled stencil copy into no blit destination was blitted (invalid)");
    CHECK(t2t_path(0, COLOR, COLOR, 0, 0, 0) == T2T_NONE, "a scaled colour copy into a format that is no blit destination was blitted (invalid)");
    CHECK(t2t_path(0, UINT, UINT, 0, 0, 1) == T2T_NONE, "a scaled integer copy was blitted");
    CHECK(t2t_path(0, COLOR, DEPTH, 0, 0, 1) == T2T_NONE, "a copy between a colour and a depth format was blitted");
    CHECK(t2t_path(0, COLOR, COLOR, 1, 0, 1) == T2T_NONE, "a scaled compressed copy was blitted");
    CHECK(t2t_path(0, DEPTH, DEPTH, 0, 1, 0) == T2T_NONE, "a scaled multisampled depth copy was drawn");
    // The scratch images of converting copies. pick: as sconv_image_not, the slot's image made (a new handle) when there is none that serves
    enum { CAP = 8 }; t2t_scratch e[CAP]; int n = 0; uint64_t h_ = 0, use = 0; uint32_t w, h; int at, how;
#define PICK(f, W, H, not) (w = (W), h = (H), how = t2t_scratch_slot(e, n, CAP, (f), &w, &h, (not), &at), how == T2T_SC_HAVE ? (void)(e[at].use = ++use) : (void)(n += how == T2T_SC_NEW, e[at] = (t2t_scratch){++h_, ++use, (f), w, h}))
    PICK(1, 1000, 500, 0); CHECK(how == T2T_SC_NEW && at == 0 && w == 1024 && h == 512, "the first image: slot %d, %ux%u", at, w, h);
    PICK(1, 1000, 500, 0); CHECK(how == T2T_SC_HAVE && at == 0, "the same size again");
    PICK(1, 640, 360, 0); CHECK(how == T2T_SC_HAVE && at == 0 && e[0].w == 1024, "a smaller one uses it");
    uint64_t t1 = e[at].img; PICK(1, 640, 360, t1); CHECK(how == T2T_SC_NEW && e[at].img != t1, "a source and a destination of one format share an image");
    PICK(1, 1024, 512, t1); CHECK(how == T2T_SC_REPLACE && at == 1 && e[0].img == t1, "the image the copy uses already was taken");
    n = 0; for (uint32_t s = 100; s <= 1080; s += 7) PICK(1, s * 16 / 9, s, 0);
    CHECK(n == 1 && e[0].w >= 1920 && e[0].h >= 1077, "a climbing resolution keeps one slot (%d slots, %ux%u)", n, e[0].w, e[0].h);
    PICK(1, 64, 2000, 0); CHECK(n == 1 && w >= 1920 && h >= 2000, "it grows in one direction and keeps the other (%ux%u)", w, h);
    for (int f = 2; f <= CAP; f++) PICK(f, 64, 64, 0);
    CHECK(n == CAP, "one slot a format"); PICK(1, 64, 64, 0);   // (format 2 is now the one used longest ago)
    PICK(99, 64, 64, 0); CHECK(how == T2T_SC_REPLACE && n == CAP && at == 1 && e[0].f == 1, "full: slot %d went, not the one used longest ago", at);
    PICK(98, 64, 64, e[2].img); CHECK(how == T2T_SC_REPLACE && at == 3, "full: the image the copy uses already stays (slot %d went)", at);
    printf("%s: %s\n", __FILE__, fails ? "FAILED" : "ok");
    return fails != 0;
}
