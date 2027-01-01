// What each slot of the pool tables holds (vka_tex.c "What each slot of the pool tables holds"): a slot is written only when the view it would get differs from the one it
// holds, judged by the view handle and the generation of its image views (a guest serial survives image replacement). Pure C, no Vulkan: the unit test
// dm/host/tests/t_android_poolslot.c checks it
#pragma once
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct { const void *v; uint64_t generation; } vkps_ent;
typedef struct { vkps_ent *e; uint32_t n; uint64_t writes, changes; } vkps;   // one table (a binding of the pool set)

// The handle table can bypass a lookup only for the current non-null image.
static inline int vkps_current(const vkps *t, uint32_t id, uint64_t generation, int dirty) {
    // Re-registering the same backing can select a different mip, layer or format.
    return !dirty && generation && id < t->n && t->e[id].generation == generation;
}

// A previously written slot can outlive its image. Clear it once when
// resolution fails on a device that supports null descriptors.
static inline int vkps_clear(vkps *t, uint32_t id) {
    if (id >= t->n || !t->e[id].v) return 0;
    t->e[id] = (vkps_ent){0};
    t->changes++;
    t->writes++;
    return 1;
}

// Slot id will hold view v of the image with this generation: 1 = write it (another view than it holds, or nothing known), 0 = it holds that view already. *old: the view it held
// (NULL: none known); a write over a known view counts as a change (a slot rewritten under parts that may read it)
static inline int vkps_put(vkps *t, uint32_t id, const void *v, uint64_t generation, const void **old) {
    if (old) *old = NULL;
    if (!v) return 0;
    if (id >= t->n) {
        uint32_t n = t->n ? t->n : 1024; while (n <= id) n *= 2;
        vkps_ent *a = realloc(t->e, (size_t)n * sizeof *a); if (!a) return 1;
        memset(a + t->n, 0, (size_t)(n - t->n) * sizeof *a); t->e = a; t->n = n;
    }
    vkps_ent *s = &t->e[id];
    if (s->v == v && s->generation == generation) return 0;
    if (old) *old = s->v;
    if (s->v) t->changes++;
    s->v = v; s->generation = generation; t->writes++;
    return 1;
}
static inline void vkps_free(vkps *t) { free(t->e); memset(t, 0, sizeof *t); }
