// The motion-vector frame generator's input rules (dm/gfx/vk_android/vka_fgrules.h, with vka_updepth.h; used by vka_fgmv.c and vka_fgui.c):
// 1. The op flags gate: every reversed-Z call (flag 8 set; Fire Emblem Fortune's Weave's 0xa / 0x2000000a / 0xb) is taken exactly when the old rule
//    (flags & 0xE) == 0xA took it; a forward-Z call (Xenoblade Chronicles 3 - Nintendo Switch 2 Edition's 0x3) with low-res unjittered vectors is taken too;
//    jittered or full-resolution vectors are refused under both conventions.
// 2. The motion vector formats: RG16F and RGBA16F, nothing else.
// 3. The depth flip per call (upd_forward, upd_flip with DM_FG_MV_DEPTH): a reversed-Z call without the switch is never flipped (the path before this change).
#include <stdio.h>
#include <stdint.h>
#include "../../gfx/vk_android/vka_fgrules.h"
#include "../../gfx/vk_android/vka_updepth.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    // 1. the flags gate, over the low byte and a few high bits
    for (uint32_t hi = 0; hi < 4; hi++)
        for (uint32_t lo = 0; lo < 256; lo++) {
            uint32_t f = lo | hi << 25;
            int old = (f & 0xEu) == 0xAu;
            if (f & 8u) CHECK(fgr_flags_ok(f) == old, "reversed-Z flags %#x: %d, the old rule %d", f, fgr_flags_ok(f), old);
            else CHECK(fgr_flags_ok(f) == ((f & 6u) == 2u), "forward-Z flags %#x", f);
        }
    static const uint32_t fefw[] = {0xa, 0x2000000a, 0xb, 0x2000000b};
    for (unsigned i = 0; i < sizeof fefw / sizeof *fefw; i++) CHECK(fgr_flags_ok(fefw[i]) && !upd_forward(fefw[i]), "reversed-Z %#x", fefw[i]);
    CHECK(fgr_flags_ok(0x3) && upd_forward(0x3), "the forward-Z call 0x3 refused");
    CHECK(!fgr_flags_ok(0x7) && !fgr_flags_ok(0xe) && !fgr_flags_ok(0x8) && !fgr_flags_ok(0x1), "jittered or full-resolution vectors taken");
    // 2. motion formats
    CHECK(fgr_mv_kind(83) == 1 && fgr_mv_kind(97) == 2 && !fgr_mv_kind(0) && !fgr_mv_kind(76) && !fgr_mv_kind(103) && !fgr_mv_kind(109), "motion formats");
    // 3. the flip per call, with and without DM_FG_MV_DEPTH
    int bad;
    CHECK(!upd_flip(NULL, upd_forward(0x2000000a), &bad) && !bad, "reversed-Z, no switch: flipped");
    CHECK(!upd_flip("", upd_forward(0xa), &bad) && !upd_flip("auto", upd_forward(0xa), &bad), "reversed-Z, auto: flipped");
    CHECK(upd_flip(NULL, upd_forward(0x3), &bad) && !bad, "forward-Z, no switch: not flipped");
    CHECK(!upd_flip("reversed", upd_forward(0x3), &bad) && upd_flip("forward", upd_forward(0xa), &bad), "the switch does not override");
    CHECK(upd_flip("bogus", upd_forward(0x3), &bad) && bad, "a bad value is not auto");
    if (fails) { printf("t_android_fgrules: %d failures\n", fails); return 1; }
    printf("t_android_fgrules: ok\n");
    return 0;
}
