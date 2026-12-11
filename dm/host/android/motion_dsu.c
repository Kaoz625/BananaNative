// DSU (cemuhook) motion client: a DSU server's slots (an app on the phone that streams a controller's motion) as players' six-axis sensors, through dm_motion_set_hid, so a
// controller's own sensors through Android (nxhost_input_motion) still come first and the phone's are the fallback. DM_DSU=1 turns it on; DM_DSU_SERVER and DM_DSU_SLOTS
// (motion_dsu.h) say where and for whom. It runs while the phone's sensors do (nxhost_motion_start / _stop: the game on screen and not paused)
#include "../dm.h"
#include "../dm_input.h"
#include "../motion_dsu.h"
#include "input_android.h"
#include <arpa/inet.h>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <sys/socket.h>
#include <unistd.h>

enum { DSU_SILENT_WARN_NS = 5000000000 };

typedef struct { struct sockaddr_in to; dsu_target slot[DSU_SLOTS]; char name[24]; } dsu_conf;
static pthread_mutex_t g_dsu_mu = PTHREAD_MUTEX_INITIALIZER;   // start / stop
static pthread_t g_dsu_th; static int g_dsu_on; static _Atomic int g_dsu_run;

static void dsu_ask(int fd, const dsu_conf *cf, uint32_t id) {
    for (int s = 0; s < DSU_SLOTS; s++) if (cf->slot[s].device[0] || cf->slot[s].player >= 0) { uint8_t q[DSU_REQUEST_SIZE]; (void)send(fd, q, dsu_request(q, id, s), 0); }
}
static int dsu_player(const dsu_target *t) { return t->device[0] ? nxhost_input_player_named(t->device) : t->player; }
static void *dsu_thread(void *arg) {
    dsu_conf *cf = arg;
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0 || connect(fd, (const struct sockaddr *)&cf->to, sizeof cf->to) < 0) {   // connected: datagrams from the server only
        LOG("[RED] input: DSU motion: no socket to %s (errno %d)", cf->name, errno);
        if (fd >= 0) close(fd);
        free(cf); return NULL;
    }
    uint32_t id = (uint32_t)now_ns() ^ (uint32_t)getpid();
    dsu_clock clk[DSU_SLOTS] = {0}; int cur[DSU_SLOTS] = {-1, -1, -1, -1}, heard = 0, warned = 0;   // cur: the player a slot drove last
    uint64_t started = now_ns(), asked = 0;
    while (atomic_load(&g_dsu_run)) {
        uint64_t now = now_ns();
        if (!asked || now - asked >= DSU_ASK_NS) {
            asked = now; dsu_ask(fd, cf, id);
            if (!heard && !warned && now - started >= DSU_SILENT_WARN_NS) { warned = 1; LOG("[RED] input: DSU motion: no pad data from %s in 5 s: is the server running and a controller connected?", cf->name); }
        }
        struct pollfd p = {fd, POLLIN, 0};
        if (poll(&p, 1, 100) <= 0) continue;
        uint8_t r[128]; ssize_t n;
        while ((n = recv(fd, r, sizeof r, MSG_DONTWAIT)) > 0) {   // ECONNREFUSED while no server listens: asked again next second
            dsu_sample s; if (!dsu_parse(r, (size_t)n, &s)) continue;
            heard = 1;
            int pl = dsu_player(&cf->slot[s.slot]);
            if (pl != cur[s.slot]) {
                if (cur[s.slot] >= 0) dm_motion_clear_hid(cur[s.slot]);
                cur[s.slot] = pl;
                if (pl >= 0) LOG("input: player %d: six-axis sensor from DSU slot %d (%s%s%s)", pl + 1, s.slot, cf->name, cf->slot[s.slot].device[0] ? ", " : "", cf->slot[s.slot].device);
            }
            if (pl < 0) continue;
            dm_motion_set_hid(pl, s.acc, s.rot, dsu_sample_ns(&clk[s.slot], s.ts_us, now_ns()));
        }
    }
    for (int s = 0; s < DSU_SLOTS; s++) if (cur[s] >= 0) dm_motion_clear_hid(cur[s]);
    close(fd); free(cf);
    return NULL;
}

static dsu_conf *dsu_conf_read(void) {
    dsu_conf *cf = calloc(1, sizeof *cf); if (!cf) return NULL;
    char host[16]; int port; const char *e = getenv("DM_DSU_SERVER");
    if (!dsu_server_parse(e, host, &port) || inet_pton(AF_INET, host, &cf->to.sin_addr) != 1) {
        LOG("[RED] input: DM_DSU_SERVER='%s' is not <IPv4 address>[:<port>]: using 127.0.0.1:%d", e, DSU_PORT);
        dsu_server_parse(NULL, host, &port); inet_pton(AF_INET, host, &cf->to.sin_addr);
    }
    cf->to.sin_family = AF_INET; cf->to.sin_port = htons((uint16_t)port);
    snprintf(cf->name, sizeof cf->name, "%s:%d", host, port);
    if (!dsu_slots_parse(e = getenv("DM_DSU_SLOTS"), DM_PLAYERS, cf->slot)) {
        LOG("[RED] input: DM_DSU_SLOTS='%s' is not up to %d players (1..%d, 0 none) or device names separated by commas: slot n drives player n + 1", e, DSU_SLOTS, DM_PLAYERS);
        dsu_slots_parse(NULL, DM_PLAYERS, cf->slot);
    }
    return cf;
}
void dm_dsu_motion_start(void) {
    const char *e = getenv("DM_DSU"); if (!e || atoi(e) <= 0) return;
    if ((e = getenv("DM_MOTION")) && !atoi(e)) return;
    pthread_mutex_lock(&g_dsu_mu);
    if (!g_dsu_on) {
        static int said;
        dsu_conf *cf = dsu_conf_read();
        if (cf && !said) {
            said = 1; char who[DSU_SLOTS * (DSU_DEVICE_NAME + 4)]; size_t n = 0;
            for (int s = 0; s < DSU_SLOTS; s++) {
                const dsu_target *t = &cf->slot[s];
                int w = t->device[0] ? snprintf(who + n, sizeof who - n, "%s%d: %s", s ? ", " : "", s, t->device)
                      : t->player >= 0 ? snprintf(who + n, sizeof who - n, "%s%d: player %d", s ? ", " : "", s, t->player + 1) : snprintf(who + n, sizeof who - n, "%s%d: none", s ? ", " : "", s);
                if (w > 0) n += (size_t)w;
            }
            LOG("input: DSU motion from %s: slot %s", cf->name, who);
        }
        atomic_store(&g_dsu_run, 1);
        g_dsu_on = cf && !pthread_create(&g_dsu_th, NULL, dsu_thread, cf);
        if (cf && !g_dsu_on) free(cf);
    }
    pthread_mutex_unlock(&g_dsu_mu);
}
void dm_dsu_motion_stop(void) {
    pthread_mutex_lock(&g_dsu_mu);
    if (g_dsu_on) { atomic_store(&g_dsu_run, 0); pthread_join(g_dsu_th, NULL); g_dsu_on = 0; }
    pthread_mutex_unlock(&g_dsu_mu);
}
