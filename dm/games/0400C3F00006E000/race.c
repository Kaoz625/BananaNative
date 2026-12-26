// Read-only race telemetry for the 1.9.0 single-player Grand Prix layout.
// See the game note for the two race tables and the observed field offsets.
#include "duo_abi.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "course.h"
#ifdef __ANDROID__
#include "art.h"
#endif

enum { KARTS = 24, TRAIL = 512 };
typedef struct { float x, z; } Point;
typedef struct { Point pos; int rank; } Kart;
typedef struct {
    unsigned tick, misses, count, next;
    Course course;
    uint8_t *texture;
    char key[128];
    bool checked;
    int map_size;
    Point trail[TRAIL];
    int last_x[TRAIL], last_y[TRAIL];
} Race;

static duo_bool accept(const char *id) {
    return id && !strncasecmp(id, "f5d2aabbe31e639e38132f8d23aa5e3d", 32);
}

static void *create(const duo_host *host, const char *json) {
    (void)host;
    (void)json;
    return calloc(1, sizeof(Race));
}

static uint64_t pointer(const duo_host *h, uint64_t addr, unsigned offset) {
    uint64_t v;
    if (!addr || addr > UINT64_MAX - offset || !h->read(h->ctx, addr + offset, &v, sizeof v)) return 0;
    return v >= h->start(h->ctx) && v < h->end(h->ctx) ? v : 0;
}

static int snapshot(const duo_host *h, Kart k[KARTS], unsigned *grid) {
    uint64_t race = pointer(h, h->base, 0x37e24d0);
    uint64_t groups = pointer(h, pointer(h, race, 0xc0), 8);
    uint64_t group = pointer(h, groups, 0);
    uint64_t config = pointer(h, pointer(h, group, 8), 0);
    int count;
    if (!config || !h->read(h->ctx, config + 0xc0, &count, sizeof count) || count != KARTS) return 0;
    uint64_t players = pointer(h, pointer(h, h->base, 0x37e4f70), 0xf8);
    if (!players || !h->read(h->ctx, players + 8, grid, sizeof *grid) || *grid >= KARTS) return 0;
    uint64_t rows = pointer(h, pointer(h, race, 0x1d8), 8);
    uint64_t slots[KARTS];
    if (!rows || !h->read(h->ctx, rows, slots, sizeof slots)) return 0;
    unsigned seen = 0;
    for (int j = 0; j < KARTS; ++j) {
        struct Row { float x, y, z; uint8_t unused[0x34]; uint32_t rank; } data;
        _Static_assert(offsetof(struct Row, rank) == 0xdc - 0x9c, "race position and rank");
        if (slots[j] < h->start(h->ctx) || slots[j] >= h->end(h->ctx) ||
            !h->read(h->ctx, slots[j] + 0x9c, &data, sizeof data)) return 0;
        if (!isfinite(data.x) || !isfinite(data.z) || fabsf(data.x) > 100000 || fabsf(data.z) > 100000 ||
            data.rank >= KARTS || (seen & (1u << data.rank))) return 0;
        seen |= 1u << data.rank;
        k[j] = (Kart){{data.x, data.z}, data.rank};
    }
    return rows == pointer(h, pointer(h, race, 0x1d8), 8);
}

static void publish(const duo_host *h, const char *prefix, int j, int value) {
    char key[24];
    snprintf(key, sizeof key, "%s%d", prefix, j);
    h->integer(h->ctx, key, value);
}

static void destroy(void *instance) {
    Race *r = instance;
    free(r->texture);
    free(r);
}

#ifdef __ANDROID__
static duo_bool image(void *instance, const duo_host *h, const char *name, void *target, duo_pixels send) {
    Race *r = instance;
    if (!strcmp(name,"module:loading")) return artwork(h,true,target,send);
    if (!strcmp(name,"module:logo")) return artwork(h,false,target,send);
    if (!r->texture || strcmp(name,r->key)) return 0;
    unsigned side = fmaxf(r->course.width,r->course.height);
    send(target,side,side,r->texture,side*side*4);
    return 1;
}

const duo_extensions *eden_dsmod_get_extensions(uint32_t version, uint64_t hash) {
    static const duo_extensions ext = {.header={1,sizeof ext,DUO_EXT}, .image=image};
    return version == 1 && hash == DUO_EXT ? &ext : NULL;
}

static void load_course(Race *r, const duo_host *h, Point start) {
    Bytes arc = unpack(h, "System/GymlArchive/general_format.Product_190.sarc.zs", 16<<20);
    Bytes world = unpack(h, "RSDB/BancWorldTransformInfo.Product.190.rstbl.byml.zs", 2<<20);
    if (course_info(arc,world,start.x,start.z,&r->course)) {
        r->texture = track(h,&r->course);
        if (r->texture) {
            snprintf(r->key,sizeof r->key,"module:map_%s",r->course.id);
            h->log(h->ctx,0,r->key);
            h->string(h->ctx,"course",r->key);
        } else h->log(h->ctx,0,"Course texture unavailable");
    } else h->log(h->ctx,0,"No matching course at the grid");
    free((void *)arc.p);
    free((void *)world.p);
}
#endif

static Point project(const Course *c, Point p) {
    float x = p.x-c->x, z = p.z-c->z;
    return (Point){(x*c->cosine-z*c->sine)*c->scale,(x*c->sine+z*c->cosine)*c->scale};
}

static void sample(void *instance, const duo_host *h) {
    Race *r = instance;
    if (r->tick++ % 5) return;
    Kart k[KARTS];
    unsigned grid;
    if (!snapshot(h, k, &grid)) {
        // The game can swap two ranks during a sample. Discard torn snapshots.
        if (++r->misses == 4) {
            for (unsigned i = 0; i < r->count; ++i) publish(h, "path", i, 0);
            h->integer(h->ctx, "live", 0);
            r->count = r->next = 0;
            r->checked = false;
            free(r->texture);
            r->texture = NULL;
            r->map_size = 0;
            h->integer(h->ctx, "mapSize", 0);
        }
        return;
    }
    r->misses = 0;
#ifdef __ANDROID__
    if (!r->checked) {
        load_course(r,h,k[0].pos);
        r->checked = true;
    }
#endif
    if (r->texture) {
        // Texture and markers use the same scale. Leave room for the marker
        // radius when karts take shortcuts or run wide. Keep the chosen zoom
        // until the grid changes to avoid oscillation at the edge.
        Point screen[KARTS];
        float radius = 0;
        for (int j = 0; j < KARTS; ++j) {
            screen[j] = project(&r->course,k[j].pos);
            radius = fmaxf(radius,fmaxf(fabsf(screen[j].x),fabsf(screen[j].z)));
        }
        int size = r->map_size ? r->map_size : 800;
        while (size >= 480 && radius*size > 416) size -= 160;
        if (size < 480) {
            // The field has moved beyond the circuit, e.g. on a connecting road.
            free(r->texture);
            r->texture = NULL;
            size = 0;
        } else {
            for (int j = 0; j < KARTS; ++j)
                k[j].pos = (Point){size*screen[j].x,size*screen[j].z};
        }
        if (r->map_size != size) h->integer(h->ctx,"mapSize",size);
        r->map_size = size;
    }
    int order[KARTS];
    for (int j = 0; j < KARTS; ++j) order[k[j].rank] = j;
    int rank = k[0].rank;
    Point leader = k[order[0]].pos;
    Point prev = r->trail[(r->next + TRAIL - 1) % TRAIL];
    float dx = leader.x - prev.x, dz = leader.z - prev.z;
    if (!r->texture && (!r->count || dx*dx + dz*dz >= 36)) {
        int i = r->next;
        r->trail[i] = leader;
        r->last_x[i] = r->last_y[i] = -1000;
        r->next = (i+1) % TRAIL;
        if (r->count < TRAIL) {
            ++r->count;
            publish(h, "path", i, 1);
        }
    }
    float left = leader.x, right = left, top = leader.z, bottom = top;
    for (unsigned i = 0; i < KARTS + r->count; ++i) {
        Point p = i < KARTS ? k[i].pos : r->trail[i-KARTS];
        left = fminf(left, p.x);
        right = fmaxf(right, p.x);
        top = fminf(top, p.z);
        bottom = fmaxf(bottom, p.z);
    }
    float scale = 800 / fmaxf(180, fmaxf(right-left, bottom-top));
    float cx = (left+right)/2, cz = (top+bottom)/2;
    if (r->texture) { scale = 1; cx = cz = 0; }
    for (unsigned i = 0; i < r->count; ++i) {
        int x = lroundf((r->trail[i].x-cx)*scale), y = lroundf((r->trail[i].z-cz)*scale);
        if (x != r->last_x[i]) publish(h, "tx", i, x);
        if (y != r->last_y[i]) publish(h, "ty", i, y);
        r->last_x[i] = x;
        r->last_y[i] = y;
    }
    for (int j = 0; j < KARTS; ++j) {
        publish(h, "x", j, lroundf((k[j].pos.x-cx)*scale));
        publish(h, "y", j, lroundf((k[j].pos.z-cz)*scale));
        publish(h, "me", j, order[j] == 0);
        char key[24], text[24];
        snprintf(key, sizeof key, "row%d", j);
        if (order[j]) snprintf(text, sizeof text, "Kart %02d", order[j]+1);
        else strcpy(text, "YOU");
        h->string(h->ctx, key, text);
    }
    publish(h, "leadX", 0, lroundf((leader.x-cx)*scale));
    publish(h, "leadY", 0, lroundf((leader.z-cz)*scale));
    h->integer(h->ctx, "position", rank+1);
    h->integer(h->ctx, "grid", grid+1);
    h->integer(h->ctx, "places", (int)grid-rank);
    h->integer(h->ctx, "live", 1);
}

const duo_module *eden_dsmod_get_module(uint32_t version, uint64_t hash) {
    static const duo_module module = {
        .version = 1, .size = sizeof module, .hash = DUO_ABI, .title = UINT64_C(0x0400C3F00006E000),
        .name = "Race board", .required = DUO_ROM | DUO_IMAGES, .accept = accept, .create = create, .destroy = destroy, .sample = sample
    };
    return version == 1 && hash == DUO_ABI ? &module : NULL;
}
