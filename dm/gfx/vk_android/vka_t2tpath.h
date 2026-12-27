// How a texture-to-texture copy is done on Vulkan (vka_exec.c copy_t2t)
#ifndef VKA_T2TPATH_H
#define VKA_T2TPATH_H
#include <stdint.h>

// A compressed copy moves whole encoded blocks, even when the last one
// contains padding at an image edge. Each image supplies its own texel extent.
static inline uint32_t t2t_block_extent(int32_t offset, uint32_t extent, uint32_t level, uint32_t block) {
    if (offset < 0 || !extent || !block || (uint32_t)offset % block || (uint32_t)offset >= level) return 0;
    uint32_t room = level - (uint32_t)offset;
    if (extent > room) return 0;
    uint32_t padding = (block - extent % block) % block;
    return padding > room - extent ? room : extent + padding;
}

enum {
    T2T_COPY = 1,     // vkCmdCopyImage: same size, no mirror, same block size and sample count
    T2T_BLIT,         // vkCmdBlitImage: scaled or mirrored, between formats of one kind
    T2T_DEPTH_DRAW,   // a full-viewport draw that samples the source and writes gl_FragDepth
    T2T_NONE,         // needs a draw the replay has not got: not done
};
// exact: a plain copy is possible; skind, dkind: vka_fmt.kind of the source and destination (0 float / unorm / snorm, 1 uint, 2 sint, 3 depth, 4 stencil, 5 depth-stencil);
// compressed: either is block-compressed; ms: either is multisampled; blit_dst: the destination's VkFormat has VK_FORMAT_FEATURE_BLIT_DST_BIT (optimal tiling).
// A blit into a format without BLIT_DST is invalid, and Vulkan does not require it for depth formats: Adreno 830's system driver has none for D16, D32, D24S8 or D32S8. A depth
// destination is then drawn; a stencil or depth-stencil one is not done (gl_FragDepth writes no stencil), nor is a colour one (no format of the games' needs it so far)
static inline int t2t_path(int exact, int skind, int dkind, int compressed, int ms, int blit_dst) {
    if (exact) return T2T_COPY;
    if (skind != dkind || (skind && skind < 3) || compressed || ms) return T2T_NONE;
    if (!blit_dst) return dkind == 3 ? T2T_DEPTH_DRAW : T2T_NONE;
    return T2T_BLIT;
}

// The scratch images of converting copies (vka_exec.c sconv_image_not): the slot for a w x h image of format f that is not image not (0: none; the copy uses that one
// already). *w, *h: the size asked for in, the size to make out. T2T_SC_HAVE: slot *at holds one large enough; T2T_SC_NEW: *at is free; T2T_SC_REPLACE: the image in *at
// goes once the GPU is done with it and a new one takes its place. A format's image grows to the largest width and height asked for (in steps of 64), so a source whose
// size climbs (dynamic resolution) keeps one slot, and with every slot taken by other formats the one used longest ago goes: a conversion is never left out for room
typedef struct { uint64_t img, use; int f; uint32_t w, h; } t2t_scratch;
enum { T2T_SC_HAVE, T2T_SC_NEW, T2T_SC_REPLACE };
static inline int t2t_scratch_slot(const t2t_scratch *e, int n, int cap, int f, uint32_t *w, uint32_t *h, uint64_t not, int *at) {
    int same = -1, old = -1;
    for (int i = 0; i < n; i++) {
        if (not && e[i].img == not) continue;
        if (e[i].f == f && e[i].w >= *w && e[i].h >= *h) { *at = i; *w = e[i].w; *h = e[i].h; return T2T_SC_HAVE; }
        if (e[i].f == f && same < 0) same = i;
        if (old < 0 || e[i].use < e[old].use) old = i;
    }
    if (same >= 0) { if (e[same].w > *w) *w = e[same].w; if (e[same].h > *h) *h = e[same].h; }
    *w = (*w + 63) & ~63u; *h = (*h + 63) & ~63u;
    if (same < 0 && n < cap) { *at = n; return T2T_SC_NEW; }
    *at = same >= 0 ? same : old;
    return T2T_SC_REPLACE;
}
#endif
