// Deferred cleanup for Readiness probes whose GPU fences have not signalled.
#pragma once
#include <pthread.h>
#include "vka_fd_alias.h"

typedef struct {
    VkInstance inst; VkDevice dev;
    PFN_vkDestroyInstance destroy_inst; PFN_vkDestroyDevice destroy_dev;
    vka_fns f; vka_fd_inflight inf;
} readiness_pending;
static pthread_mutex_t g_pend_mu = PTHREAD_MUTEX_INITIALIZER;
enum { PENDING_MAX = 4 };
static readiness_pending g_pend[PENDING_MAX];
// Claim a slot before submission. An instance without a device belongs to a running
// check, so a concurrent check can neither take its slot nor reap it.
static readiness_pending *readiness_reserve(VkInstance inst) {
    readiness_pending *slot = NULL;
    pthread_mutex_lock(&g_pend_mu);
    for (size_t i = 0; i < PENDING_MAX; i++) if (!g_pend[i].inst) {
        slot = &g_pend[i];
        slot->inst = inst;
        break;
    }
    pthread_mutex_unlock(&g_pend_mu);
    return slot;
}
static void readiness_reap_pending(uint64_t wait_ns) {
    pthread_mutex_lock(&g_pend_mu);
    for (size_t i = 0; i < PENDING_MAX; i++) {
        if (!g_pend[i].dev) continue;
        if (!vka_fd_finish_device(&g_pend[i].f, g_pend[i].dev, g_pend[i].destroy_dev, &g_pend[i].inf, wait_ns)) continue;
        if (g_pend[i].inst && g_pend[i].destroy_inst) g_pend[i].destroy_inst(g_pend[i].inst, NULL);
        g_pend[i] = (readiness_pending){.inf = {.m = {.fd = -1}}};
    }
    pthread_mutex_unlock(&g_pend_mu);
}

static void readiness_publish(readiness_pending *slot, const readiness_pending *pend) {
    pthread_mutex_lock(&g_pend_mu);
    *slot = *pend;   // empty again if the fence completed
    pthread_mutex_unlock(&g_pend_mu);
}
