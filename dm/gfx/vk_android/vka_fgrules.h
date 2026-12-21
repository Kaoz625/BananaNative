// SPDX-License-Identifier: MIT
// The motion-vector frame generator's input rules (vka_fgmv.c, vka_fgui.c): which DLSS op records it takes and how it reads their depth and motion vectors. Pure
// arithmetic, no Vulkan (dm/host/tests/t_android_fgrules.c).
//
// Depth convention: the engine's passes take reversed Z (near 1, far 0). Each DLSS call says its own convention in NGX's flag 8 (DepthInverted, vka_updepth.h
// upd_forward), as FSR 3.1 reads it (vka_exec.c dlss_eval). A forward-Z call's depth is flipped (z' = 1 - z, fgmv/zflip.comp) into an R32F image the op pass reads
// instead; a reversed-Z call takes the path it always took. DM_FG_MV_DEPTH=auto|forward|reversed (live, vka_updepth.h upd_flip, as DM_VK_FSR3_DEPTH) overrides the
// convention for the flip only. The op must have low-resolution motion vectors (2) and must not be jittered (4); HDR (1) and the bits above 8 are not looked at.
#pragma once
#include <stdint.h>

// The op record's flags: low-res motion vectors set, jittered clear, either depth convention. A reversed-Z call (8 set) is taken exactly when it was before
// ((flags & 0xE) == 0xA)
static inline int fgr_flags_ok(uint32_t flags) { return (flags & 0x6u) == 0x2u; }

// The motion vector texture's format (a VkFormat's value): 1 RG16F (R16G16_SFLOAT, 83), 2 RGBA16F (R16G16B16A16_SFLOAT, 97; its .xy are the vectors), 0 not taken
enum { FGR_RG16F = 83, FGR_RGBA16F = 97 };
static inline int fgr_mv_kind(int vkfmt) { return vkfmt == FGR_RG16F ? 1 : vkfmt == FGR_RGBA16F ? 2 : 0; }
