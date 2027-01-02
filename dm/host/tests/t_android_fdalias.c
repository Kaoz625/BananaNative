// SPDX-License-Identifier: MIT
// Host unit test for dm/gfx/vk_android/vka_fd_alias.h (3-tier non-placed guest-memory alias probe):
//   1. OPAQUE_FD passes MAP_FIXED, mprotect, and bidirectional GPU<->alias DMA coherence.
//   2. OPAQUE_FD returns VK_ERROR_FEATURE_NOT_PRESENT (-8, #565) -> falls back to DMA_BUF_EXT.
//   3. Missing vkGetMemoryFdKHR -> falls back to AHardwareBuffer BLOB via real AF_UNIX socketpair SCM_RIGHTS
//      with 2 fds sent in reverse order [page metadata fd, backing fd], validating canary selection,
//      allocationSize == ap.allocationSize, AHB refcount balance, vka_fd_unstage(), and zero fd leaks.
//   4. HOST_CACHED memory type fails GPU DMA coherence -> falls back to uncached HOST_VISIBLE|HOST_COHERENT.
//   5. All OPAQUE_FD memory types fail GPU DMA coherence -> falls back to AHB where GPU coherence passes.
//   6. DM_VK_FD_ALIAS=0|opaque|dmabuf|ahb|auto overrides.
//   7. GPU fence wait timeout keeps child objects and VkDevice alive until GPU work completes, then destroys both.
#define _DEFAULT_SOURCE
#define _DARWIN_C_SOURCE
#define VKA_FD_HOST_TEST 1
#define VK_NO_PROTOTYPES 1
#include <assert.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <unistd.h>
#include <vulkan/vulkan_core.h>

// Minimal Android Vulkan typedefs/structs so this test compiles cleanly on Linux/macOS without bionic.
struct AHardwareBuffer;
#ifndef VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID
#define VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID 0x00000400
#endif
#define VK_STRUCTURE_TYPE_ANDROID_HARDWARE_BUFFER_PROPERTIES_ANDROID ((VkStructureType)1000129001)
#define VK_STRUCTURE_TYPE_IMPORT_ANDROID_HARDWARE_BUFFER_INFO_ANDROID ((VkStructureType)1000129003)
typedef struct VkAndroidHardwareBufferPropertiesANDROID { VkStructureType sType; void *pNext; VkDeviceSize allocationSize; uint32_t memoryTypeBits; } VkAndroidHardwareBufferPropertiesANDROID;
typedef struct VkImportAndroidHardwareBufferInfoANDROID { VkStructureType sType; const void *pNext; struct AHardwareBuffer *buffer; } VkImportAndroidHardwareBufferInfoANDROID;
typedef VkResult (*PFN_vkGetAndroidHardwareBufferPropertiesANDROID)(VkDevice, const struct AHardwareBuffer *, VkAndroidHardwareBufferPropertiesANDROID *);

typedef struct {
    PFN_vkGetPhysicalDeviceExternalBufferProperties vkGetPhysicalDeviceExternalBufferProperties;
    PFN_vkDeviceWaitIdle vkDeviceWaitIdle; PFN_vkCreateBuffer vkCreateBuffer; PFN_vkDestroyBuffer vkDestroyBuffer;
    PFN_vkGetBufferMemoryRequirements vkGetBufferMemoryRequirements; PFN_vkBindBufferMemory vkBindBufferMemory;
    PFN_vkAllocateMemory vkAllocateMemory; PFN_vkFreeMemory vkFreeMemory; PFN_vkMapMemory vkMapMemory; PFN_vkUnmapMemory vkUnmapMemory;
    PFN_vkGetMemoryFdKHR vkGetMemoryFdKHR; PFN_vkGetAndroidHardwareBufferPropertiesANDROID vkGetAndroidHardwareBufferPropertiesANDROID;
    PFN_vkCreateCommandPool vkCreateCommandPool; PFN_vkDestroyCommandPool vkDestroyCommandPool; PFN_vkAllocateCommandBuffers vkAllocateCommandBuffers;
    PFN_vkResetCommandBuffer vkResetCommandBuffer; PFN_vkBeginCommandBuffer vkBeginCommandBuffer; PFN_vkEndCommandBuffer vkEndCommandBuffer;
    PFN_vkCreateFence vkCreateFence; PFN_vkDestroyFence vkDestroyFence; PFN_vkResetFences vkResetFences; PFN_vkWaitForFences vkWaitForFences;
    PFN_vkQueueSubmit vkQueueSubmit; PFN_vkCmdFillBuffer vkCmdFillBuffer; PFN_vkCmdCopyBuffer vkCmdCopyBuffer; PFN_vkCmdPipelineBarrier vkCmdPipelineBarrier;
} vka_fns;

#include "vka_readiness_pending.h"

typedef struct { int used, fd; size_t size; void *map; uint32_t type; int is_ahb; VkExternalMemoryHandleTypeFlagBits ht; } fake_mem;
typedef struct { int used; size_t size; fake_mem *mem; VkExternalMemoryHandleTypeFlagBits ht; int is_staging; } fake_buf;
typedef struct { int meta_fd, data_fd; size_t size; void *map; int locked; int refs; } fake_ahb;

static fake_mem g_mem_pool[64];
static fake_buf g_buf_pool[64];

static struct {
    int opaque_export_ok, dmabuf_export_ok, ahb_import_ok, fail_opaque_gpu_type_mask, fail_opaque_all_gpu;
    uint32_t pool_family;
    int force_fence_timeout, submit_calls, fence_timed_out, destroy_after_timeout;
    int live_ahbs, live_mems, live_bufs, live_cps, live_fences;
    int bad_unmap_calls, device_wait_idle_calls, destroy_dev_calls;
    VkDeviceSize last_ahb_alloc_size, ahb_prop_size;
    fake_buf *pending_fill_buf, *pending_copy_src, *pending_copy_dst;
    uint32_t pending_fill_val; size_t pending_fill_sz, pending_copy_sz; int pending_op;
} G;

static int mk_temp_fd_sized(size_t sz) {
    const char *dir = getenv("TMPDIR");
    if (!dir || !*dir) dir = "/tmp";
    char path[256];
    int nw = snprintf(path, sizeof path, "%s/t_fdalias_XXXXXX", dir);
    assert(nw > 0 && (size_t)nw < sizeof path);
    int fd = mkstemp(path);
    assert(fd >= 0);
    assert(unlink(path) == 0);
    vka_fd_set_cloexec(fd);
    assert(ftruncate(fd, (off_t)sz) == 0);
    return fd;
}

static int count_open_fds(void) {
    int n = 0;
    for (int fd = 0; fd < 1024; fd++) {
        if (fcntl(fd, F_GETFD) != -1) n++;
    }
    assert(n >= 3);
    return n;
}

static int ahb_alloc(const void *desc, void **out) {
    const struct { uint32_t w, h, l, fmt; uint64_t usage; uint32_t stride, rfu0; uint64_t rfu1; } *d = desc;
    assert(d->fmt == 0x21u && d->h == 1 && d->l == 1);
    fake_ahb *a = calloc(1, sizeof *a);
    assert(a);
    a->size = d->w;
    a->meta_fd = mk_temp_fd_sized(vka_fd_page_size());
    a->data_fd = mk_temp_fd_sized(a->size);
    a->map = mmap(NULL, a->size, PROT_READ | PROT_WRITE, MAP_SHARED, a->data_fd, 0);
    assert(a->map != MAP_FAILED);
    a->refs = 1;
    G.live_ahbs++;
    *out = a;
    return 0;
}

static void ahb_release(void *p) {
    fake_ahb *a = p;
    if (!a) return;
    if (--a->refs == 0) {
        munmap(a->map, a->size);
        close(a->meta_fd);
        close(a->data_fd);
        free(a);
        G.live_ahbs--;
    }
}

static int ahb_lock(void *p, uint64_t u, int32_t fn, const void *r, void **out) {
    (void)u; (void)fn; (void)r;
    fake_ahb *a = p;
    a->locked++;
    *out = a->map;
    return 0;
}

static int ahb_unlock(void *p, int32_t *fn) {
    fake_ahb *a = p;
    a->locked--;
    if (fn) *fn = -1;
    return 0;
}

static int ahb_send(const void *p, int sock) {
    const fake_ahb *a = p;
    int pair[2] = {a->meta_fd, a->data_fd};   // metadata fd first to verify canary selection
    char byte = 'H';
    _Alignas(struct cmsghdr) char cbuf[CMSG_SPACE(sizeof pair)];
    struct iovec iov = {&byte, 1};
    struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1, .msg_control = cbuf, .msg_controllen = sizeof cbuf};
    struct cmsghdr *c = CMSG_FIRSTHDR(&msg);
    c->cmsg_level = SOL_SOCKET;
    c->cmsg_type = SCM_RIGHTS;
    c->cmsg_len = CMSG_LEN(sizeof pair);
    memcpy(CMSG_DATA(c), pair, sizeof pair);
    return sendmsg(sock, &msg, 0) == 1 ? 0 : -1;
}

static const vka_ahb_ops k_ahb_ops = {ahb_alloc, ahb_release, ahb_lock, ahb_unlock, ahb_send};

static void m_ebp(VkPhysicalDevice pd, const VkPhysicalDeviceExternalBufferInfo *qi, VkExternalBufferProperties *ep) {
    (void)pd;
    memset(&ep->externalMemoryProperties, 0, sizeof ep->externalMemoryProperties);
    if (qi->handleType == VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT && G.opaque_export_ok)
        ep->externalMemoryProperties.externalMemoryFeatures = VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT;
    else if (qi->handleType == VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT && G.dmabuf_export_ok)
        ep->externalMemoryProperties.externalMemoryFeatures = VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT;
    else if (qi->handleType == VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID && G.ahb_import_ok)
        ep->externalMemoryProperties.externalMemoryFeatures = VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT;
}
static VkResult m_cb(VkDevice dev, const VkBufferCreateInfo *ci, const VkAllocationCallbacks *a, VkBuffer *out) {
    (void)dev; (void)a;
    for (size_t i = 0; i < 64; i++) {
        if (!g_buf_pool[i].used) {
            fake_buf *b = &g_buf_pool[i];
            memset(b, 0, sizeof *b);
            b->used = 1;
            b->size = (size_t)ci->size;
            if (ci->pNext) b->ht = (VkExternalMemoryHandleTypeFlagBits)((const VkExternalMemoryBufferCreateInfo *)ci->pNext)->handleTypes;
            else b->is_staging = 1;
            G.live_bufs++;
            *out = (VkBuffer)(uintptr_t)b;
            return VK_SUCCESS;
        }
    }
    return VK_ERROR_OUT_OF_HOST_MEMORY;
}
static void m_db(VkDevice dev, VkBuffer buf, const VkAllocationCallbacks *a) {
    (void)dev; (void)a;
    if (G.fence_timed_out) G.destroy_after_timeout++;
    fake_buf *b = (fake_buf *)(uintptr_t)buf;
    assert(b->used);
    b->used = 0;
    G.live_bufs--;
}
static void m_gbmr(VkDevice dev, VkBuffer buf, VkMemoryRequirements *mr) {
    (void)dev;
    fake_buf *b = (fake_buf *)(uintptr_t)buf;
    mr->size = b->size;
    mr->alignment = vka_fd_page_size();
    mr->memoryTypeBits = 0x7u;
}
static VkResult m_gahbp(VkDevice dev, const struct AHardwareBuffer *ahb, VkAndroidHardwareBufferPropertiesANDROID *ap) {
    (void)dev;
    const fake_ahb *a = (const fake_ahb *)ahb;
    ap->allocationSize = G.ahb_prop_size ? G.ahb_prop_size : a->size;
    ap->memoryTypeBits = 0x4u;   // uncached HOST_VISIBLE|HOST_COHERENT type 2
    return VK_SUCCESS;
}
static VkResult m_am(VkDevice dev, const VkMemoryAllocateInfo *ai, const VkAllocationCallbacks *a, VkDeviceMemory *out) {
    (void)dev; (void)a;
    fake_mem *m = NULL;
    for (size_t i = 0; i < 64; i++) if (!g_mem_pool[i].used) { m = &g_mem_pool[i]; break; }
    assert(m);
    memset(m, 0, sizeof *m);
    m->used = 1; m->fd = -1;
    m->size = (size_t)ai->allocationSize;
    m->type = ai->memoryTypeIndex;
    const VkBaseInStructure *ext = ai->pNext;
    for (int i = 0; i < 8 && ext; i++, ext = ext->pNext) {
        if (ext->sType == VK_STRUCTURE_TYPE_IMPORT_ANDROID_HARDWARE_BUFFER_INFO_ANDROID) {
            const VkImportAndroidHardwareBufferInfoANDROID *imp = (const void *)ext;
            fake_ahb *ah = (fake_ahb *)imp->buffer;
            G.last_ahb_alloc_size = ai->allocationSize;
            assert(ai->allocationSize == (G.ahb_prop_size ? G.ahb_prop_size : ah->size));
            m->is_ahb = 1;
            m->ht = VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID;
            m->fd = dup(ah->data_fd);
            assert(m->fd >= 0);
            vka_fd_set_cloexec(m->fd);
            m->map = mmap(NULL, ah->size, PROT_READ | PROT_WRITE, MAP_SHARED, m->fd, 0);
            assert(m->map != MAP_FAILED);
            m->size = ah->size;
            G.live_mems++;
            *out = (VkDeviceMemory)(uintptr_t)m;
            return VK_SUCCESS;
        }
        if (ext->sType == VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO) {
            m->ht = (VkExternalMemoryHandleTypeFlagBits)((const VkExportMemoryAllocateInfo *)ext)->handleTypes;
        }
    }
    m->fd = mk_temp_fd_sized(m->size);
    m->map = mmap(NULL, m->size, PROT_READ | PROT_WRITE, MAP_SHARED, m->fd, 0);
    assert(m->map != MAP_FAILED);
    G.live_mems++;
    *out = (VkDeviceMemory)(uintptr_t)m;
    return VK_SUCCESS;
}
static void m_fm(VkDevice dev, VkDeviceMemory mem, const VkAllocationCallbacks *a) {
    (void)dev; (void)a;
    if (G.fence_timed_out) G.destroy_after_timeout++;
    fake_mem *m = (fake_mem *)(uintptr_t)mem;
    assert(m->used);
    munmap(m->map, m->size);
    close(m->fd);
    m->used = 0; m->fd = -1; m->map = NULL;
    G.live_mems--;
}
static VkResult m_bbm(VkDevice dev, VkBuffer buf, VkDeviceMemory mem, VkDeviceSize off) {
    (void)dev; (void)off;
    ((fake_buf *)(uintptr_t)buf)->mem = (fake_mem *)(uintptr_t)mem;
    return VK_SUCCESS;
}
static VkResult m_mm(VkDevice dev, VkDeviceMemory mem, VkDeviceSize off, VkDeviceSize sz, VkMemoryMapFlags fl, void **p) {
    (void)dev; (void)off; (void)sz; (void)fl;
    fake_mem *m = (fake_mem *)(uintptr_t)mem;
    // VK_ANDROID_external_memory_android_hardware_buffer: staging uses AHardwareBuffer_lock / dma_buf mmap, not vkMapMemory
    assert(!m->is_ahb);
    *p = m->map;
    return VK_SUCCESS;
}
static void m_um(VkDevice dev, VkDeviceMemory mem) {
    (void)dev;
    if (G.fence_timed_out) G.destroy_after_timeout++;
    fake_mem *m = (fake_mem *)(uintptr_t)mem;
    if (m->is_ahb) G.bad_unmap_calls++;
}
static VkResult m_gmfd(VkDevice dev, const VkMemoryGetFdInfoKHR *gi, int *out_fd) {
    (void)dev;
    fake_mem *m = (fake_mem *)(uintptr_t)gi->memory;
    *out_fd = dup(m->fd);
    if (*out_fd >= 0) vka_fd_set_cloexec(*out_fd);
    return *out_fd >= 0 ? VK_SUCCESS : VK_ERROR_OUT_OF_HOST_MEMORY;
}
static VkResult m_ccp(VkDevice d, const VkCommandPoolCreateInfo *ci, const VkAllocationCallbacks *a, VkCommandPool *o) {
    (void)d; (void)a; G.pool_family = ci->queueFamilyIndex; G.live_cps++; *o = (VkCommandPool)(uintptr_t)0x11; return VK_SUCCESS;
}
static void m_dcp(VkDevice d, VkCommandPool p, const VkAllocationCallbacks *a) {
    (void)d; (void)p; (void)a; if (G.fence_timed_out) G.destroy_after_timeout++; G.live_cps--;
}
static VkResult m_acb(VkDevice d, const VkCommandBufferAllocateInfo *ai, VkCommandBuffer *o) {
    (void)d; (void)ai; *o = (VkCommandBuffer)(uintptr_t)0x22; return VK_SUCCESS;
}
static VkResult m_rcb(VkCommandBuffer cb, VkCommandBufferResetFlags f) { (void)cb; (void)f; return VK_SUCCESS; }
static VkResult m_bcb(VkCommandBuffer cb, const VkCommandBufferBeginInfo *bi) { (void)cb; (void)bi; G.pending_op = 0; return VK_SUCCESS; }
static VkResult m_ecb(VkCommandBuffer cb) { (void)cb; return VK_SUCCESS; }
static VkResult m_cf(VkDevice d, const VkFenceCreateInfo *ci, const VkAllocationCallbacks *a, VkFence *o) {
    (void)d; (void)ci; (void)a; G.live_fences++; *o = (VkFence)(uintptr_t)0x33; return VK_SUCCESS;
}
static void m_df(VkDevice d, VkFence f, const VkAllocationCallbacks *a) {
    (void)d; (void)f; (void)a; if (G.fence_timed_out) G.destroy_after_timeout++; G.live_fences--;
}
static VkResult m_dwi(VkDevice d) {
    (void)d; G.device_wait_idle_calls++;
    return G.force_fence_timeout ? VK_TIMEOUT : VK_SUCCESS;
}
static void m_dd(VkDevice d, const VkAllocationCallbacks *a) {
    (void)d; (void)a;
    assert(!G.force_fence_timeout && G.live_mems == 0 && G.live_bufs == 0 && G.live_cps == 0 && G.live_fences == 0);
    G.destroy_dev_calls++;
}
static VkResult m_rf(VkDevice d, uint32_t n, const VkFence *f) { (void)d; (void)n; (void)f; return VK_SUCCESS; }
static VkResult m_wff(VkDevice d, uint32_t n, const VkFence *f, VkBool32 all, uint64_t t) {
    (void)d; (void)n; (void)f; (void)all; (void)t;
    if (G.force_fence_timeout) { G.fence_timed_out = 1; return VK_TIMEOUT; }
    return VK_SUCCESS;
}
static void m_cpb(VkCommandBuffer cb, VkPipelineStageFlags s, VkPipelineStageFlags d, VkDependencyFlags f,
                  uint32_t mc, const VkMemoryBarrier *mb, uint32_t bc, const VkBufferMemoryBarrier *bb,
                  uint32_t ic, const VkImageMemoryBarrier *ib) {
    (void)cb; (void)s; (void)d; (void)f; (void)mc; (void)mb; (void)bc; (void)bb; (void)ic; (void)ib;
}
static void m_cfb(VkCommandBuffer cb, VkBuffer b, VkDeviceSize o, VkDeviceSize sz, uint32_t val) {
    (void)cb; (void)o;
    G.pending_op = 1; G.pending_fill_buf = (fake_buf *)(uintptr_t)b; G.pending_fill_val = val; G.pending_fill_sz = (size_t)sz;
}
static void m_ccbuf(VkCommandBuffer cb, VkBuffer src, VkBuffer dst, uint32_t rc, const VkBufferCopy *r) {
    (void)cb; (void)rc;
    G.pending_op = 2; G.pending_copy_src = (fake_buf *)(uintptr_t)src; G.pending_copy_dst = (fake_buf *)(uintptr_t)dst; G.pending_copy_sz = (size_t)r->size;
}
static VkResult m_qs(VkQueue q, uint32_t n, const VkSubmitInfo *si, VkFence fe) {
    (void)q; (void)n; (void)si; (void)fe;
    G.submit_calls++;
    if (G.force_fence_timeout) return VK_SUCCESS;
    if (G.pending_op == 1) {
        fake_mem *m = G.pending_fill_buf->mem;
        int corrupt = (m->ht == VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT) &&
                      (G.fail_opaque_all_gpu || (G.fail_opaque_gpu_type_mask & (1 << m->type)));
        uint32_t v = corrupt ? 0xdead0000u : G.pending_fill_val;
        uint32_t *w = m->map;
        for (size_t i = 0; i < G.pending_fill_sz / 4; i++) w[i] = v;
    } else if (G.pending_op == 2) {
        memcpy(G.pending_copy_dst->mem->map, G.pending_copy_src->mem->map, G.pending_copy_sz);
    }
    return VK_SUCCESS;
}

static vka_fns make_fns(int with_fd) {
    return (vka_fns){
        .vkGetPhysicalDeviceExternalBufferProperties = m_ebp, .vkDeviceWaitIdle = m_dwi,
        .vkCreateBuffer = m_cb, .vkDestroyBuffer = m_db, .vkGetBufferMemoryRequirements = m_gbmr,
        .vkBindBufferMemory = m_bbm, .vkAllocateMemory = m_am, .vkFreeMemory = m_fm,
        .vkMapMemory = m_mm, .vkUnmapMemory = m_um,
        .vkGetMemoryFdKHR = with_fd ? m_gmfd : NULL,
        .vkGetAndroidHardwareBufferPropertiesANDROID = m_gahbp,
        .vkCreateCommandPool = m_ccp, .vkDestroyCommandPool = m_dcp, .vkAllocateCommandBuffers = m_acb,
        .vkResetCommandBuffer = m_rcb, .vkBeginCommandBuffer = m_bcb, .vkEndCommandBuffer = m_ecb,
        .vkCreateFence = m_cf, .vkDestroyFence = m_df, .vkResetFences = m_rf, .vkWaitForFences = m_wff,
        .vkQueueSubmit = m_qs, .vkCmdFillBuffer = m_cfb, .vkCmdCopyBuffer = m_ccbuf, .vkCmdPipelineBarrier = m_cpb,
    };
}

static VkPhysicalDeviceMemoryProperties make_mp(void) {
    VkPhysicalDeviceMemoryProperties mp = {0};
    const VkMemoryPropertyFlags hv = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    mp.memoryTypeCount = 3;
    mp.memoryTypes[0].propertyFlags = hv | VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT | VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
    mp.memoryTypes[1].propertyFlags = hv | VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
    mp.memoryTypes[2].propertyFlags = hv;
    return mp;
}

int main(void) {
    vka_fd_set_ahb_ops(&k_ahb_ops);
    VkPhysicalDevice pd = (VkPhysicalDevice)(uintptr_t)1;
    VkDevice dev = (VkDevice)(uintptr_t)2;
    VkQueue q = (VkQueue)(uintptr_t)3;
    VkPhysicalDeviceMemoryProperties mp = make_mp();
    const size_t pg = vka_fd_page_size();
    const size_t tsz = pg * 4u > 65536u ? pg * 4u : 65536u;
    char why[160];
    int kind = 0; uint32_t ftype = UINT32_MAX;
    int fds0 = count_open_fds();

    // 1. OPAQUE_FD happy path
    memset(&G, 0, sizeof G);
    G.opaque_export_ok = 1;
    unsetenv("DM_VK_FD_ALIAS");
    vka_fns f = make_fns(1);
    VkQueueFamilyProperties families[] = {
        {.queueCount = 1, .queueFlags = VK_QUEUE_SPARSE_BINDING_BIT},
        {.queueCount = 1, .queueFlags = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT}
    };
    assert(vka_replay_queue_family(families, 1) == UINT32_MAX);
    uint32_t family = vka_replay_queue_family(families, 2);
    assert(family == 1);
    assert(vka_fd_probe(&f, pd, dev, q, family, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 1);
    assert(kind == VKA_FD_OPAQUE && ftype == 0 && G.pool_family == family);

    // A CPU alias alone proves nothing about GPU visibility.
    vka_fns missing = f;
    missing.vkCmdCopyBuffer = NULL;
    int submitted = G.submit_calls;
    assert(!vka_fd_probe(&missing, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why));
    assert(kind == VKA_FD_NONE && ftype == UINT32_MAX && strstr(why, "GPU DMA check"));
    missing = f;
    missing.vkUnmapMemory = NULL;
    assert(!vka_fd_probe(&missing, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why));
    assert(!vka_fd_probe(&f, pd, dev, VK_NULL_HANDLE, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why));
    assert(kind == VKA_FD_NONE && G.submit_calls == submitted);

    // 2. OPAQUE_FD rejected (-8, #565) -> fallback to DMA_BUF_EXT
    memset(&G, 0, sizeof G);
    G.dmabuf_export_ok = 1;
    assert(vka_fd_probe(&f, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 1);
    assert(kind == VKA_FD_DMABUF && ftype == 0);

    // 3. Missing vkGetMemoryFdKHR -> fallback to AHB BLOB + SCM_RIGHTS canary selection + unstage + allocationSize
    memset(&G, 0, sizeof G);
    G.ahb_import_ok = 1;
    G.ahb_prop_size = tsz * 2u;   // driver rounds imported AHB allocationSize above buffer req
    vka_fns f_nofd = make_fns(0);
    assert(vka_fd_probe(&f_nofd, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 1);
    assert(kind == VKA_FD_AHB && ftype == 2 && G.last_ahb_alloc_size == tsz * 2u && G.live_ahbs == 0 && G.bad_unmap_calls == 0);
    vka_fd_memory m;
    assert(vka_fd_create(&f_nofd, pd, dev, &mp, tsz, 1, kind, ftype, &m) == VK_SUCCESS);
    assert(m.unmap_vk == 0 && m.mapped != NULL && m.fd >= 0);
    void *at = mmap(NULL, tsz, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(at != MAP_FAILED);
    assert(mmap(at, tsz, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_FIXED, m.fd, 0) == at);
    vka_fd_unstage(&f_nofd, dev, &m);
    assert(m.fd == -1 && m.mapped == NULL);
    ((volatile uint32_t *)at)[0] = 0x12345678u;
    assert(((volatile uint32_t *)at)[0] == 0x12345678u);
    munmap(at, tsz);
    vka_fd_destroy(&f_nofd, dev, &m);
    assert(G.live_ahbs == 0 && G.live_mems == 0 && G.live_bufs == 0 && G.bad_unmap_calls == 0);

    // 4. HOST_CACHED types (0, 1) fail GPU DMA coherence -> falls back to uncached type 2
    memset(&G, 0, sizeof G);
    G.opaque_export_ok = 1;
    G.fail_opaque_gpu_type_mask = (1 << 0) | (1 << 1);
    assert(vka_fd_probe(&f, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 1);
    assert(kind == VKA_FD_OPAQUE && ftype == 2);

    // 5. All OPAQUE_FD memory types fail GPU DMA coherence -> falls back to AHB
    memset(&G, 0, sizeof G);
    G.opaque_export_ok = 1;
    G.ahb_import_ok = 1;
    G.fail_opaque_all_gpu = 1;
    assert(vka_fd_probe(&f, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 1);
    assert(kind == VKA_FD_AHB && ftype == 2);

    // 6. DM_VK_FD_ALIAS mode overrides
    memset(&G, 0, sizeof G);
    G.opaque_export_ok = G.dmabuf_export_ok = G.ahb_import_ok = 1;
    setenv("DM_VK_FD_ALIAS", "0", 1);
    assert(vka_fd_probe(&f, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 0 && kind == VKA_FD_NONE);
    setenv("DM_VK_FD_ALIAS", "ahb", 1);
    assert(vka_fd_probe(&f, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 1 && kind == VKA_FD_AHB);
    setenv("DM_VK_FD_ALIAS", "dmabuf", 1);
    assert(vka_fd_probe(&f, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 1 && kind == VKA_FD_DMABUF);
    setenv("DM_VK_FD_ALIAS", "opaque", 1);
    assert(vka_fd_probe(&f, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 1 && kind == VKA_FD_OPAQUE);
    setenv("DM_VK_FD_ALIAS", "auto", 1);
    assert(vka_fd_probe(&f, pd, dev, q, 0, &mp, 1, &kind, &ftype, NULL, why, sizeof why) == 1 && kind == VKA_FD_OPAQUE);
    unsetenv("DM_VK_FD_ALIAS");

    // 7. Fence wait timeout defers child + VkDevice destruction until GPU work completes
    memset(&G, 0, sizeof G);
    G.opaque_export_ok = G.ahb_import_ok = 1; G.force_fence_timeout = 1;
    vka_fd_inflight inf = {.m = {.fd = -1}};
    assert(vka_fd_probe(&f, pd, dev, q, 0, &mp, 1, &kind, &ftype, &inf, why, sizeof why) == 0);
    assert(inf.active == 1 && inf.fe && inf.cp && inf.sb && inf.sm && inf.m.buf && inf.m.mem && inf.m.fd == -1);
    assert(G.fence_timed_out == 1 && G.submit_calls == 1 && G.destroy_after_timeout == 0);
    assert(G.live_mems == 2 && G.live_bufs == 2 && G.live_cps == 1 && G.live_fences == 1);
    assert(vka_fd_finish_device(&f, dev, m_dd, &inf, 0) == 0);   // still in flight: refuse teardown
    assert(inf.active == 1 && G.destroy_dev_calls == 0 && G.destroy_after_timeout == 0);
    assert(G.live_mems == 2 && G.live_bufs == 2 && G.live_cps == 1 && G.live_fences == 1);
    // A timed-out probe and three running probes fill the table. No fifth
    // submission until the pending fence completes or another probe finishes.
    readiness_pending *slots[PENDING_MAX];
    for (int i = 0; i < PENDING_MAX; i++) {
        slots[i] = readiness_reserve((VkInstance)(uintptr_t)(i + 1));
        assert(slots[i]);
    }
    readiness_pending pending = {.inst = slots[0]->inst, .dev = dev, .destroy_dev = m_dd, .f = f, .inf = inf};
    readiness_publish(slots[0], &pending);
    readiness_reap_pending(0);
    assert(!readiness_reserve((VkInstance)(uintptr_t)5) && !G.destroy_dev_calls);
    G.force_fence_timeout = 0; G.fence_timed_out = 0;
    readiness_reap_pending(0);
    assert(readiness_reserve((VkInstance)(uintptr_t)5) == slots[0]);
    assert(G.device_wait_idle_calls == 1 && G.destroy_dev_calls == 1);
    assert(G.live_mems == 0 && G.live_bufs == 0 && G.live_cps == 0 && G.live_fences == 0);

    int fds1 = count_open_fds();
    assert(fds0 == fds1);
    printf("t_android_fdalias: ok (7 cases, pg=%zu, fds=%d->%d)\n", pg, fds0, fds1);
    return 0;
}
