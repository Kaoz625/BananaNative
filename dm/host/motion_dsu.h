// DSU (cemuhook) motion client, the protocol half: the pad data request, the pad data packet, the server's clock and the switches. No sockets: android/motion_dsu.c sends and
// receives. Protocol: https://v1993.github.io/cemuhook-protocol/ (version 1001, little-endian, CRC-32 over the packet with its CRC field zero).
// A pad data packet (0x100002, 100 bytes) carries one sample in the DS4 frame cemuhook servers share: acceleration in G, flat at rest (0, -1, 0); rotation in degrees/s as
// pitch, yaw, roll. To the Switch frame (motion_phone_to_switch: x right, y to the far edge, z out of the face, acceleration as gravity's direction, rotation right-handed in
// rad/s) as yuzu-lineage clients take it: acc (x, -z, y), rot (pitch, roll, -yaw); measured with a Joy-Con 2 through a DSU server, docs/reference/services.md
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

enum { DSU_PORT = 26760, DSU_SLOTS = 4, DSU_VERSION = 1001, DSU_PAD_DATA = 0x100002, DSU_PAD_SIZE = 100, DSU_REQUEST_SIZE = 28, DSU_CONNECTED = 2 };
// A server drops a client that has not asked again within 5 s; asking every second keeps the subscription through a lost request
enum { DSU_ASK_NS = 1000000000 };
// Arrival later than this behind the server's own spacing re-anchors the server clock on the host clock (dsu_sample_ns)
enum { DSU_CLOCK_SLACK_NS = 20000000 };

typedef struct { int slot; uint64_t ts_us; float acc[3], rot[3]; } dsu_sample;
typedef struct { uint64_t base_us, base_ns, last_us; int set; } dsu_clock;

static inline uint32_t dsu_crc32(const uint8_t *p, size_t n) {
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; i++) { c ^= p[i]; for (int k = 0; k < 8; k++) c = c >> 1 ^ (0xEDB88320u & -(c & 1)); }
    return ~c;
}
static inline void dsu_put16(uint8_t *p, uint32_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static inline void dsu_put32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> 8 * i); }
static inline uint32_t dsu_get32(const uint8_t *p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static inline float dsu_getf(const uint8_t *p) { uint32_t v = dsu_get32(p); float f; memcpy(&f, &v, sizeof f); return f; }

// The pad data request for one slot (flags 1: by slot), DSU_REQUEST_SIZE bytes
static inline size_t dsu_request(uint8_t out[DSU_REQUEST_SIZE], uint32_t client_id, int slot) {
    memset(out, 0, DSU_REQUEST_SIZE);
    memcpy(out, "DSUC", 4); dsu_put16(out + 4, DSU_VERSION); dsu_put16(out + 6, DSU_REQUEST_SIZE - 16);
    dsu_put32(out + 12, client_id); dsu_put32(out + 16, DSU_PAD_DATA);
    out[20] = 1; out[21] = (uint8_t)slot;
    dsu_put32(out + 8, dsu_crc32(out, DSU_REQUEST_SIZE));
    return DSU_REQUEST_SIZE;
}

// A connected slot's sample from a pad data packet, in the Switch frame. 0 for anything else: another message, a bad CRC, a short packet, a slot that is not connected
static inline int dsu_parse(const uint8_t *r, size_t n, dsu_sample *out) {
    if (n < DSU_PAD_SIZE || memcmp(r, "DSUS", 4) || (r[4] | r[5] << 8) != DSU_VERSION) return 0;
    if (16 + (r[6] | r[7] << 8) != DSU_PAD_SIZE || dsu_get32(r + 16) != DSU_PAD_DATA) return 0;
    uint8_t c[DSU_PAD_SIZE]; memcpy(c, r, sizeof c); memset(c + 8, 0, 4);
    if (dsu_crc32(c, sizeof c) != dsu_get32(r + 8) || r[20] >= DSU_SLOTS || r[21] != DSU_CONNECTED) return 0;
    out->slot = r[20];
    out->ts_us = (uint64_t)dsu_get32(r + 68) | (uint64_t)dsu_get32(r + 72) << 32;
    float ax = dsu_getf(r + 76), ay = dsu_getf(r + 80), az = dsu_getf(r + 84), pitch = dsu_getf(r + 88), yaw = dsu_getf(r + 92), roll = dsu_getf(r + 96);
    const float rad = (float)M_PI / 180.f;
    out->acc[0] = ax; out->acc[1] = -az; out->acc[2] = ay;
    out->rot[0] = pitch * rad; out->rot[1] = roll * rad; out->rot[2] = -yaw * rad;
    for (int i = 0; i < 3; i++) if (!isfinite(out->acc[i]) || !isfinite(out->rot[i])) return 0;
    return 1;
}

// The sample's time on the host clock (now_ns): the server's spacing, anchored on the arrival that came soonest, never in the future. A server that sends no timestamp, or the same
// one again, gets the arrival time
static inline uint64_t dsu_sample_ns(dsu_clock *c, uint64_t ts_us, uint64_t now) {
    if (!ts_us || (c->set && ts_us <= c->last_us)) { c->set = 0; return now; }
    uint64_t t = c->set ? c->base_ns + (ts_us - c->base_us) * 1000 : 0;
    if (!c->set || t > now || now - t > DSU_CLOCK_SLACK_NS) { c->base_us = ts_us; c->base_ns = now; c->set = 1; t = now; }
    c->last_us = ts_us;
    return t;
}

// The client thread (android/motion_dsu.c): started with the phone's sensors when DM_DSU=1, stopped with them; both may be called again
void dm_dsu_motion_start(void);
void dm_dsu_motion_stop(void);

// DM_DSU_SERVER: "<IPv4 address>[:<port>]", default 127.0.0.1:26760. 0 when it is not that
static inline int dsu_server_parse(const char *s, char host[16], int *port) {
    strcpy(host, "127.0.0.1"); *port = DSU_PORT;
    if (!s || !*s) return 1;
    const char *colon = strchr(s, ':'); size_t n = colon ? (size_t)(colon - s) : strlen(s);
    if (!n || n > 15) return 0;
    for (size_t i = 0; i < n; i++) if (!(s[i] == '.' || (s[i] >= '0' && s[i] <= '9'))) return 0;
    if (colon) { char *end; long p = strtol(colon + 1, &end, 10); if (*end || p < 1 || p > 65535) return 0; *port = (int)p; }
    memcpy(host, s, n); host[n] = 0;
    return 1;
}

// A slot's target: the player an Android input device of that name is, looked up at each sample (device[0] set: it follows the device to another player and drives
// none while the device has no player), or a fixed player (0-based, -1 none)
enum { DSU_DEVICE_NAME = 64 };
typedef struct { int player; char device[DSU_DEVICE_NAME]; } dsu_target;

// DM_DSU_SLOTS: comma separated from slot 0, each slot's player (1..players, 0 for none) or an input device's name as Android gives it (anything not all digits);
// default slot n drives player n + 1, a slot not given none. 0 when it is not that
static inline int dsu_slots_parse(const char *s, int players, dsu_target t[DSU_SLOTS]) {
    dsu_target out[DSU_SLOTS]; int k = 0;
    memset(out, 0, sizeof out);
    for (int i = 0; i < DSU_SLOTS; i++) out[i].player = !s || !*s ? (i < players ? i : -1) : -1;
    for (const char *p = s; p && *p; k++) {
        const char *e = strchr(p, ','); size_t n = e ? (size_t)(e - p) : strlen(p);
        if (!n || n >= DSU_DEVICE_NAME || k == DSU_SLOTS) return 0;
        size_t digits = strspn(p, "0123456789");
        if (digits >= n) {
            long v = strtol(p, NULL, 10);
            if (v > players) return 0;
            out[k].player = (int)v - 1;
        } else memcpy(out[k].device, p, n);
        if (!e) break;
        if (!e[1]) return 0;
        p = e + 1;
    }
    memcpy(t, out, sizeof out);
    return 1;
}
