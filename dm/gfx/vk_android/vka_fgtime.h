// The desired present time of an image (vka_present.c present_one, VK_GOOGLE_display_timing), free of Vulkan so the host test (dm/host/tests/t_android_fgtime.c)
// can check it. Each time is chained on the one before: the time before plus the image's period, never before now.
// With frame generation and the refresh grid on (DM_VK_FG_GRID, live, 1), the time sits on the panel's refreshes (the last actual present time from display timing)
// and at least one refresh ahead of now. The chain then goes on from that time by a whole number of refreshes, and the part of a refresh left over is kept for the
// next image: a period of 1.5 refreshes (60 fps on a 90 Hz panel) gives 2, 1, 2, 1... refreshes, 60 a second. Rounded and chained on its own, each image took 2:
// 45 a second. Without frame generation, or with DM_VK_FG_GRID=0, the time is the chained one, not moved
#ifndef VKA_FGTIME_H
#define VKA_FGTIME_H
#include <stdint.h>

// The time t moved to the nearest refresh of the grid through vsync (refresh apart); t at or before vsync, or no vsync, is not moved
static inline uint64_t vkft_snap(uint64_t t, uint64_t vsync, uint64_t refresh) {
    if (!vsync || !refresh || t <= vsync) return t;
    uint64_t d = (t - vsync) % refresh;
    return d < refresh / 2 ? t - d : t + (refresh - d);
}
// The desired time of the next image. *last: the time given to the image before (0: no chain, it starts from now); *frac: the part of a refresh carried from
// it (ns, signed, 0 when the chain starts). period: the image's period (with frame generation at least one refresh, the caller's clamp); refresh: the panel's
// refresh (not 0); vsync: the last actual present time (0: not known); first: the image is a game frame's first; pace_game: DM_LSFG_PACE_GAME; grid: DM_VK_FG_GRID
static inline uint64_t vkft_next(uint64_t *last, int64_t *frac, uint64_t now, uint64_t period, uint64_t refresh, uint64_t vsync, int fg, int first, int pace_game, int grid) {
    int on_grid = fg && grid;
    uint64_t want;
    if (!*last) { want = now; *frac = 0; }
    else if (on_grid) {
        int64_t x = (int64_t)period + *frac, r = (int64_t)refresh, k = (x + r / 2) / r;
        if (k < 1) k = 1;
        want = *last + (uint64_t)k * refresh; *frac = x - k * r;
    } else { want = *last + period; *frac = 0; }
    if (want < now) { want = now; *frac = 0; }
    // A game frame's first image at most one hold from now, still a refresh after the image before (vka_present.c). A time moved back starts the part of a refresh again
    if (fg && first && *last && want > now + period && pace_game) {
        uint64_t p = now + period > *last + refresh ? now + period : *last + refresh;
        if (p != want) { want = p; *frac = 0; }
    }
    if (on_grid) {
        want = vkft_snap(want, vsync, refresh);
        while (want < now + refresh) want += refresh;
    }
    *last = want;
    return want;
}

// Generated images have ticket zero. Match feedback by the desired time actually
// submitted, so delayed reports, dropped frames and the other images of a group
// cannot teach the controller about the first image. All times are nanoseconds.
typedef struct {
    uint64_t pending[16], refresh, last;
    unsigned cursor, samples, misses, early;
    int requested, active;
} vkft_feedback;

static inline void vkft_observe(vkft_feedback *f, uint64_t desired, uint64_t actual, uint64_t earliest) {
    if (!desired || !actual || !f->refresh) return;
    for (unsigned i = 0; i < 16; ++i) {
        if (f->pending[i] != desired) continue;
        f->pending[i] = 0;
        // The compositor receives a deadline half a refresh before the intended latch.
        uint64_t target = desired + f->refresh / 2;
        if (!f->active) {
            f->misses += actual > target + f->refresh / 2;
            if (++f->samples == 8) {
                f->requested = f->misses >= 3;
                f->samples = f->misses = 0;
            }
        } else {
            // Recover latency only if the previous refresh was repeatedly feasible.
            if (earliest && earliest <= desired && desired - earliest >= f->refresh / 2 && actual <= target + f->refresh / 2) {
                if (++f->early >= 32) f->requested = 0;
            } else f->early = 0;
        }
        return;
    }
}

// Apply the offset after vkft_next. Feeding the adjusted time back into the
// cadence estimate would accumulate delay under load. Change only at group
// boundaries. Wait for a spare grid interval to retire the offset, allowing
// for phase jitter between compositor samples.
static inline uint64_t vkft_adjust(vkft_feedback *f, uint64_t target, uint64_t refresh, int first) {
    if (f->refresh != refresh || (f->last && target > f->last + 250000000ull))
        *f = (vkft_feedback){.refresh = refresh};
    if (first && f->active != f->requested && (f->requested || target > f->last + refresh / 2)) {
        int next = f->requested;
        uint64_t previous = f->last;
        *f = (vkft_feedback){.refresh = refresh, .last = previous, .active = next, .requested = next};
    }
    uint64_t adjusted = target + (f->active ? refresh : 0);
    f->last = adjusted;
    if (first) f->pending[f->cursor++ % 16] = adjusted - refresh / 2;
    return adjusted;
}
#endif
