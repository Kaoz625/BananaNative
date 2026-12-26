// Synthetic guest tables exercise only the profile reader.
#include <assert.h>
#include "race.c"

static unsigned char heap[0x4000];
static uint64_t start(void *ctx) { return 1; }
static uint64_t end(void *ctx) { return sizeof heap; }
static duo_bool read_field(void *ctx, uint64_t a, void *out, size_t n) {
    if (a == 0x37e24d0 + 1) a = 0;
    if (a == 0x37e4f70 + 1) a = 8;
    if (a >= sizeof heap || n > sizeof heap - a) return 0;
    memcpy(out, heap+a, n);
    return 1;
}
static void link_at(int offset, uint64_t value) { memcpy(heap+offset, &value, sizeof value); }
static int live, position, grid, places;
static void integer(void *ctx, const char *key, int64_t value) {
    if (!strcmp(key, "live")) live = value;
    if (!strcmp(key, "position")) position = value;
    if (!strcmp(key, "grid")) grid = value;
    if (!strcmp(key, "places")) places = value;
}
static void string(void *ctx, const char *key, const char *value) {}
static void step(Race *r, duo_host *h) {
    for (int i = 0; i < 5; ++i) sample(r, h);
}
int main(void) {
    duo_host h = {.base=1, .read=read_field, .start=start, .end=end, .integer=integer, .string=string};
    Race r = {0};
    Course c = {.x=100,.z=20,.scale=2,.sine=1};
    Point v = project(&c,(Point){105,22});
    assert(v.x == -4 && v.z == 10);
    assert(!course_info((Bytes){0},(Bytes){0},0,0,&c));
    assert(!course_info((Bytes){heap,sizeof heap,0},(Bytes){0},0,0,&c));
    assert(!accept("F5D2AABBE31E639E0000000000000000"));
    assert(accept("F5D2AABBE31E639E38132F8D23AA5E3D"));
    link_at(0, 0x100);
    link_at(8, 0xb00);
    link_at(0xbf8, 0xc00);
    heap[0xc08] = 23;
    link_at(0x1c0, 0x300);
    link_at(0x308, 0x400);
    link_at(0x400, 0x500);
    link_at(0x508, 0x600);
    link_at(0x600, 0x700);
    link_at(0x2d8, 0x800);
    link_at(0x808, 0x900);
    for (int i = 0; i < KARTS; ++i) {
        link_at(0x900+8*i, 0x1000+i*256);
        heap[0x10dc+i*256] = 23-i;
    }
    step(&r, &h);
    assert(!live);
    heap[0x7c0] = 24;
    step(&r, &h);
    assert(live && position == 24);
    heap[0x10dc] = 22;
    step(&r, &h);
    assert(position == 24);
    heap[0x11dc] = 23;
    step(&r, &h);
    assert(position == 23 && places == 1 && grid == 24);
    Race mapped = {.course={.scale=1,.cosine=1}, .texture=malloc(1)};
    step(&mapped, &h);
    assert(mapped.map_size == 800);
    float wide = .54f;
    memcpy(heap+0x109c,&wide,4);
    step(&mapped, &h);
    assert(mapped.map_size == 640 && !mapped.count);
    free(mapped.texture);
    link_at(0x900, UINT64_MAX);
    for (int i = 0; i < 4; ++i) step(&r, &h);
    assert(!live && !r.count);
}
