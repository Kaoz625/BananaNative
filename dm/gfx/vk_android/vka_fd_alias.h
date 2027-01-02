// Optional non-placed guest-memory aliasing backends for drivers without working VK_EXT_map_memory_placed:
//   1. OPAQUE_FD (VK_KHR_external_memory_fd)
//   2. DMA_BUF_EXT (VK_EXT_external_memory_dma_buf)
//   3. AHardwareBuffer BLOB + SCM_RIGHTS dma_buf extraction (VK_ANDROID_external_memory_android_hardware_buffer)
// Never enable any backend until the device passes fixed-address MAP_FIXED bidirectional CPU aliasing,
// mprotect(PROT_READ / PROT_READ|PROT_WRITE), and (when a queue is supplied) bidirectional GPU<->alias DMA coherence.
// DM_VK_FD_ALIAS=0|1|auto|opaque|dmabuf|ahb selects allowed backends (default auto).
#pragma once
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <unistd.h>
#if defined(__ANDROID__) && !defined(NX_LINUX) && !defined(VKA_FD_HOST_TEST)
#include <android/hardware_buffer.h>
#endif

enum { VKA_FD_NONE = 0, VKA_FD_OPAQUE = 1, VKA_FD_DMABUF = 2, VKA_FD_AHB = 3 };

typedef struct {
    int (*allocate)(const void *desc, void **out_ahb);
    void (*release)(void *ahb);
    int (*lock)(void *ahb, uint64_t usage, int32_t fence, const void *rect, void **out_vaddr);
    int (*unlock)(void *ahb, int32_t *fence);
    int (*send_handle)(const void *ahb, int sock_fd);
} vka_ahb_ops;

typedef struct {
    VkBuffer buf;
    VkDeviceMemory mem;
    void *mapped;
    size_t map_size;
    int fd;
    int unmap_vk;
} vka_fd_memory;

typedef struct {
    int active;
    VkFence fe;
    VkCommandPool cp;
    void *spv;
    VkBuffer sb;
    VkDeviceMemory sm;
    vka_fd_memory m;
} vka_fd_inflight;

static inline const char *vka_fd_kind_name(int kind) {
    if (kind == VKA_FD_OPAQUE) return "opaque_fd";
    if (kind == VKA_FD_DMABUF) return "dma_buf";
    if (kind == VKA_FD_AHB) return "ahardwarebuffer";
    return "none";
}

static inline size_t vka_fd_page_size(void) {
    long ps = sysconf(_SC_PAGESIZE);
    return ps > 0 ? (size_t)ps : 4096u;
}

static inline void vka_fd_set_cloexec(int fd) {
    if (fd < 0) return;
    int fl = fcntl(fd, F_GETFD);
    if (fl >= 0 && !(fl & FD_CLOEXEC)) (void)fcntl(fd, F_SETFD, fl | FD_CLOEXEC);
}

static inline int vka_fd_mode(void) {
    const char *e = getenv("DM_VK_FD_ALIAS");
    if (!e || !*e || !strcmp(e, "1") || !strcmp(e, "auto")) return -1;
    if (!strcmp(e, "0")) return VKA_FD_NONE;
    if (!strcmp(e, "opaque")) return VKA_FD_OPAQUE;
    if (!strcmp(e, "dmabuf")) return VKA_FD_DMABUF;
    if (!strcmp(e, "ahb")) return VKA_FD_AHB;
    return -1;
}

static inline int vka_fd_enabled(void) { return vka_fd_mode() != VKA_FD_NONE; }

static inline VkBufferUsageFlags vka_guest_usage(int bda) {
    return VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT | VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT |
           VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_INDEX_BUFFER_BIT | VK_BUFFER_USAGE_VERTEX_BUFFER_BIT |
           VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT | VK_BUFFER_USAGE_UNIFORM_TEXEL_BUFFER_BIT |
           VK_BUFFER_USAGE_STORAGE_TEXEL_BUFFER_BIT | (bda ? VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT : 0);
}

#if defined(__ANDROID__) && !defined(NX_LINUX) && !defined(VKA_FD_HOST_TEST)
static inline int vka_ahb_def_alloc(const void *d, void **o) { return AHardwareBuffer_allocate((const AHardwareBuffer_Desc *)d, (AHardwareBuffer **)o); }
static inline void vka_ahb_def_release(void *a) { AHardwareBuffer_release((AHardwareBuffer *)a); }
static inline int vka_ahb_def_lock(void *a, uint64_t u, int32_t fn, const void *r, void **v) { return AHardwareBuffer_lock((AHardwareBuffer *)a, u, fn, (const ARect *)r, v); }
static inline int vka_ahb_def_unlock(void *a, int32_t *fn) { return AHardwareBuffer_unlock((AHardwareBuffer *)a, fn); }
static inline int vka_ahb_def_send(const void *a, int s) { return AHardwareBuffer_sendHandleToUnixSocket((const AHardwareBuffer *)a, s); }
static inline const vka_ahb_ops *vka_ahb_get_ops(const vka_ahb_ops *override) {
    static const vka_ahb_ops def = {vka_ahb_def_alloc, vka_ahb_def_release, vka_ahb_def_lock, vka_ahb_def_unlock, vka_ahb_def_send};
    return override ? override : &def;
}
#else
static inline const vka_ahb_ops *vka_ahb_get_ops(const vka_ahb_ops *override) { return override; }
#endif

static inline const vka_ahb_ops *vka_ahb_ops_slot(int set, const vka_ahb_ops *ops) {
    static const vka_ahb_ops *cur;
    if (set) cur = ops;
    return vka_ahb_get_ops(cur);
}

static inline void vka_fd_set_ahb_ops(const vka_ahb_ops *ops) { (void)vka_ahb_ops_slot(1, ops); }

static inline void vka_fd_unstage(vka_fns *f, VkDevice dev, vka_fd_memory *m) {
    (void)f; (void)dev;
    if (m->fd >= 0) { close(m->fd); m->fd = -1; }
    if (!m->unmap_vk && m->mapped && m->map_size) { munmap(m->mapped, m->map_size); m->mapped = NULL; m->map_size = 0; }
}

static inline void vka_fd_destroy(vka_fns *f, VkDevice dev, vka_fd_memory *m) {
    vka_fd_unstage(f, dev, m);
    if (m->unmap_vk && m->mapped) f->vkUnmapMemory(dev, m->mem);
    if (m->buf) f->vkDestroyBuffer(dev, m->buf, NULL);
    if (m->mem) f->vkFreeMemory(dev, m->mem, NULL);
    *m = (vka_fd_memory){.fd = -1};
}

static inline uint32_t vka_fd_pick_type(const VkPhysicalDeviceMemoryProperties *mp, uint32_t bits, uint32_t forced_type) {
    const VkMemoryPropertyFlags hv = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    if (forced_type != UINT32_MAX) {
        if (forced_type < mp->memoryTypeCount && (bits & (1u << forced_type)) && (mp->memoryTypes[forced_type].propertyFlags & hv) == hv)
            return forced_type;
        return UINT32_MAX;
    }
    const VkMemoryPropertyFlags want[3] = {
        hv | VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT | VK_MEMORY_PROPERTY_HOST_CACHED_BIT,
        hv | VK_MEMORY_PROPERTY_HOST_CACHED_BIT,
        hv,
    };
    for (int w = 0; w < 3; w++) {
        for (uint32_t i = 0; i < mp->memoryTypeCount; i++) {
            if ((bits & (1u << i)) && (mp->memoryTypes[i].propertyFlags & want[w]) == want[w]) return i;
        }
    }
    return UINT32_MAX;
}

static inline int vka_ahb_recv_fds(int sock, int fds[16]) {
    int nfds = 0;
    for (int it = 0; it < 8; it++) {
        char data[256];
        _Alignas(struct cmsghdr) char cbuf[CMSG_SPACE(sizeof(int) * 16)];
        struct iovec iov = {data, sizeof data};
        struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1, .msg_control = cbuf, .msg_controllen = sizeof cbuf};
        ssize_t got = recvmsg(sock, &msg, MSG_DONTWAIT);
        if (got <= 0) break;
        for (struct cmsghdr *c = CMSG_FIRSTHDR(&msg); c; c = CMSG_NXTHDR(&msg, c)) {
            if (c->cmsg_level != SOL_SOCKET || c->cmsg_type != SCM_RIGHTS) continue;
            int k = (int)((c->cmsg_len - CMSG_LEN(0)) / sizeof(int));
            for (int j = 0; j < k && nfds < 16; j++) {
                int rfd = -1;
                memcpy(&rfd, (char *)CMSG_DATA(c) + (size_t)j * sizeof(int), sizeof(int));
                if (rfd >= 0) { vka_fd_set_cloexec(rfd); fds[nfds++] = rfd; }
            }
        }
    }
    return nfds;
}

static inline int vka_ahb_match_fd(const int *fds, int nfds, void *locked, size_t n, int *out_fd, void **out_map) {
    static const uint32_t canary[8] = {0x9e3779b9u, 0x85ebca6bu, 0xc2b2ae35u, 0x27d4eb2fu, 0x165667b1u, 0xd3a2646cu, 0xfd7046c5u, 0xb55a4f09u};
    uint32_t orig[8];
    memcpy(orig, locked, sizeof orig);
    memcpy(locked, canary, sizeof canary);
    *out_fd = -1; *out_map = NULL;
    for (int i = 0; i < nfds; i++) {
        off_t sz = lseek(fds[i], 0, SEEK_END);
        if (sz < (off_t)n) { close(fds[i]); continue; }
        void *m = mmap(NULL, n, PROT_READ | PROT_WRITE, MAP_SHARED, fds[i], 0);
        if (m == MAP_FAILED) { close(fds[i]); continue; }
        if (*out_fd < 0 && memcmp(m, canary, sizeof canary) == 0) {
            uint32_t flip = ~canary[0];
            memcpy(m, &flip, 4);
            if (memcmp(locked, &flip, 4) == 0) {
                memcpy(m, orig, sizeof orig);
                *out_fd = fds[i]; *out_map = m;
                continue;
            }
            memcpy(m, canary, sizeof canary);
        }
        munmap(m, n); close(fds[i]);
    }
    return *out_fd >= 0;
}

static inline int vka_ahb_extract_fd(const vka_ahb_ops *ops, void *ahb, size_t n, int *out_fd, void **out_map) {
    *out_fd = -1; *out_map = NULL;
    if (!ops || n < 32) return 0;
    const uint64_t cpu_rw = 0x30ull | 0x03ull;   // AHARDWAREBUFFER_USAGE_CPU_READ_OFTEN | CPU_WRITE_OFTEN
    void *locked = NULL;
    if (ops->lock(ahb, cpu_rw, -1, NULL, &locked) != 0 || !locked) return 0;
    int sv[2] = {-1, -1};
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv) != 0) { ops->unlock(ahb, NULL); return 0; }
    vka_fd_set_cloexec(sv[0]); vka_fd_set_cloexec(sv[1]);
    int sr = ops->send_handle(ahb, sv[0]);
    close(sv[0]);
    if (sr != 0) { close(sv[1]); ops->unlock(ahb, NULL); return 0; }
    int fds[16];
    int nfds = vka_ahb_recv_fds(sv[1], fds);
    close(sv[1]);
    int ok = vka_ahb_match_fd(fds, nfds, locked, n, out_fd, out_map);
    ops->unlock(ahb, NULL);
    return ok;
}

static inline VkResult vka_fd_create_fd(vka_fns *f, VkPhysicalDevice pd, VkDevice dev, const VkPhysicalDeviceMemoryProperties *mp,
                                        VkDeviceSize n, int bda, VkExternalMemoryHandleTypeFlagBits ht, uint32_t forced_type, vka_fd_memory *out) {
    *out = (vka_fd_memory){.fd = -1, .unmap_vk = 1};
    if (!f->vkGetMemoryFdKHR || !f->vkGetPhysicalDeviceExternalBufferProperties) return VK_ERROR_EXTENSION_NOT_PRESENT;
    VkPhysicalDeviceExternalBufferInfo qi = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_BUFFER_INFO, .usage = vka_guest_usage(bda), .handleType = ht};
    VkExternalBufferProperties ep = {.sType = VK_STRUCTURE_TYPE_EXTERNAL_BUFFER_PROPERTIES};
    f->vkGetPhysicalDeviceExternalBufferProperties(pd, &qi, &ep);
    if (!(ep.externalMemoryProperties.externalMemoryFeatures & VK_EXTERNAL_MEMORY_FEATURE_EXPORTABLE_BIT)) return VK_ERROR_FEATURE_NOT_PRESENT;
    VkExternalMemoryBufferCreateInfo ei = {VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO, .handleTypes = ht};
    VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .pNext = &ei, .size = n, .usage = qi.usage, .sharingMode = VK_SHARING_MODE_EXCLUSIVE};
    VkResult r = f->vkCreateBuffer(dev, &bi, NULL, &out->buf);
    if (r) return r;
    VkMemoryRequirements mr = {0};
    f->vkGetBufferMemoryRequirements(dev, out->buf, &mr);
    uint32_t type = vka_fd_pick_type(mp, mr.memoryTypeBits, forced_type);
    if (type == UINT32_MAX) { r = VK_ERROR_FEATURE_NOT_PRESENT; goto fail; }
    VkMemoryAllocateFlagsInfo af = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO, .flags = VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT};
    VkMemoryDedicatedAllocateInfo ded = {VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO, .pNext = bda ? &af : NULL, .buffer = out->buf};
    VkExportMemoryAllocateInfo ex = {VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO, .pNext = &ded, .handleTypes = ht};
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .pNext = &ex, .allocationSize = mr.size, .memoryTypeIndex = type};
    if ((r = f->vkAllocateMemory(dev, &ai, NULL, &out->mem)) || (r = f->vkBindBufferMemory(dev, out->buf, out->mem, 0)) ||
        (r = f->vkMapMemory(dev, out->mem, 0, VK_WHOLE_SIZE, 0, &out->mapped))) goto fail;
    VkMemoryGetFdInfoKHR gi = {VK_STRUCTURE_TYPE_MEMORY_GET_FD_INFO_KHR, .memory = out->mem, .handleType = ht};
    if ((r = f->vkGetMemoryFdKHR(dev, &gi, &out->fd))) goto fail;
    vka_fd_set_cloexec(out->fd);
    return VK_SUCCESS;
fail:
    vka_fd_destroy(f, dev, out);
    return r;
}

static inline VkResult vka_fd_create_ahb(vka_fns *f, VkPhysicalDevice pd, VkDevice dev, const VkPhysicalDeviceMemoryProperties *mp,
                                         VkDeviceSize n, int bda, uint32_t forced_type, vka_fd_memory *out) {
    *out = (vka_fd_memory){.fd = -1, .unmap_vk = 0};
    const vka_ahb_ops *ops = vka_ahb_ops_slot(0, NULL);
    if (!ops || !f->vkGetAndroidHardwareBufferPropertiesANDROID || !f->vkGetPhysicalDeviceExternalBufferProperties)
        return VK_ERROR_EXTENSION_NOT_PRESENT;
    if (!n || n > 0xFFFFFFFFull) return VK_ERROR_OUT_OF_HOST_MEMORY;
    const VkExternalMemoryHandleTypeFlagBits ht = VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID;
    VkPhysicalDeviceExternalBufferInfo qi = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_BUFFER_INFO, .usage = vka_guest_usage(bda), .handleType = ht};
    VkExternalBufferProperties ep = {.sType = VK_STRUCTURE_TYPE_EXTERNAL_BUFFER_PROPERTIES};
    f->vkGetPhysicalDeviceExternalBufferProperties(pd, &qi, &ep);
    if (!(ep.externalMemoryProperties.externalMemoryFeatures & VK_EXTERNAL_MEMORY_FEATURE_IMPORTABLE_BIT)) return VK_ERROR_FEATURE_NOT_PRESENT;
    struct { uint32_t width, height, layers, format; uint64_t usage; uint32_t stride, rfu0; uint64_t rfu1; } desc = {
        (uint32_t)n, 1, 1, 0x21u, 0x33ull | (1ull << 24), 0, 0, 0,   // BLOB, CPU_READ/WRITE_OFTEN | GPU_DATA_BUFFER
    };
    void *ahb = NULL;
    if (ops->allocate(&desc, &ahb) != 0 || !ahb) return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    if (!vka_ahb_extract_fd(ops, ahb, (size_t)n, &out->fd, &out->mapped)) { ops->release(ahb); return VK_ERROR_MEMORY_MAP_FAILED; }
    out->map_size = (size_t)n;
    VkExternalMemoryBufferCreateInfo ei = {VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO, .handleTypes = ht};
    VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .pNext = &ei, .size = n, .usage = qi.usage, .sharingMode = VK_SHARING_MODE_EXCLUSIVE};
    VkResult r = f->vkCreateBuffer(dev, &bi, NULL, &out->buf);
    VkMemoryRequirements mr = {0};
    VkAndroidHardwareBufferPropertiesANDROID ap = {.sType = VK_STRUCTURE_TYPE_ANDROID_HARDWARE_BUFFER_PROPERTIES_ANDROID};
    if (!r) { f->vkGetBufferMemoryRequirements(dev, out->buf, &mr); r = f->vkGetAndroidHardwareBufferPropertiesANDROID(dev, (struct AHardwareBuffer *)ahb, &ap); }
    uint32_t type = r ? UINT32_MAX : vka_fd_pick_type(mp, mr.memoryTypeBits & ap.memoryTypeBits, forced_type);
    if (!r && type == UINT32_MAX) r = VK_ERROR_FEATURE_NOT_PRESENT;
    VkMemoryAllocateFlagsInfo af = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO, .flags = VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT};
    VkMemoryDedicatedAllocateInfo ded = {VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO, .pNext = bda ? &af : NULL, .buffer = out->buf};
    VkImportAndroidHardwareBufferInfoANDROID imp = {VK_STRUCTURE_TYPE_IMPORT_ANDROID_HARDWARE_BUFFER_INFO_ANDROID, .pNext = &ded, .buffer = (struct AHardwareBuffer *)ahb};
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .pNext = &imp, .allocationSize = ap.allocationSize, .memoryTypeIndex = type};
    if (!r) r = f->vkAllocateMemory(dev, &ai, NULL, &out->mem);
    if (!r) r = f->vkBindBufferMemory(dev, out->buf, out->mem, 0);
    ops->release(ahb);
    if (r) vka_fd_destroy(f, dev, out);
    return r;
}

static inline VkResult vka_fd_create_kind(vka_fns *f, VkPhysicalDevice pd, VkDevice dev, const VkPhysicalDeviceMemoryProperties *mp,
                                          VkDeviceSize n, int bda, int kind, uint32_t forced_type, vka_fd_memory *out) {
    if (kind == VKA_FD_OPAQUE) return vka_fd_create_fd(f, pd, dev, mp, n, bda, VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT, forced_type, out);
    if (kind == VKA_FD_DMABUF) return vka_fd_create_fd(f, pd, dev, mp, n, bda, VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT, forced_type, out);
    if (kind == VKA_FD_AHB) return vka_fd_create_ahb(f, pd, dev, mp, n, bda, forced_type, out);
    *out = (vka_fd_memory){.fd = -1};
    return VK_ERROR_FEATURE_NOT_PRESENT;
}

static inline VkResult vka_fd_create(vka_fns *f, VkPhysicalDevice pd, VkDevice dev, const VkPhysicalDeviceMemoryProperties *mp,
                                     VkDeviceSize n, int bda, int kind, uint32_t forced_type, vka_fd_memory *out) {
    return vka_fd_create_kind(f, pd, dev, mp, n, bda, kind ? kind : VKA_FD_OPAQUE, forced_type, out);
}

static inline int vka_fd_can_gpu_check(const vka_fns *f, VkQueue q) {
    return q != VK_NULL_HANDLE && f->vkCreateCommandPool && f->vkDestroyCommandPool && f->vkAllocateCommandBuffers &&
           f->vkResetCommandBuffer && f->vkBeginCommandBuffer && f->vkEndCommandBuffer && f->vkCreateFence &&
           f->vkDestroyFence && f->vkResetFences && f->vkWaitForFences && f->vkQueueSubmit &&
           f->vkCmdFillBuffer && f->vkCmdCopyBuffer && f->vkCmdPipelineBarrier;
}

static inline int vka_fd_gpu_submit(const vka_fns *f, VkDevice dev, VkQueue q, VkCommandBuffer cb, VkFence fe,
                                    VkBuffer ex_buf, VkBuffer sb, size_t n, int pass, int *in_flight) {
    VkCommandBufferBeginInfo cbi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    if (f->vkResetCommandBuffer(cb, 0) || f->vkBeginCommandBuffer(cb, &cbi)) return 0;
    if (pass == 0) f->vkCmdFillBuffer(cb, ex_buf, 0, n, 0xa5a5a5a5u);
    else { VkBufferCopy c = {0, 0, n}; f->vkCmdCopyBuffer(cb, ex_buf, sb, 1, &c); }
    VkMemoryBarrier mb = {VK_STRUCTURE_TYPE_MEMORY_BARRIER, .srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT, .dstAccessMask = VK_ACCESS_HOST_READ_BIT};
    f->vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &mb, 0, NULL, 0, NULL);
    if (f->vkEndCommandBuffer(cb)) return 0;
    VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &cb};
    if (f->vkResetFences(dev, 1, &fe) || f->vkQueueSubmit(q, 1, &si, fe)) return 0;
    if (f->vkWaitForFences(dev, 1, &fe, VK_TRUE, 2000000000ull) != VK_SUCCESS) {
        if (in_flight) *in_flight = 1;
        return 0;
    }
    return 1;
}

static inline int vka_fd_gpu_check(const vka_fns *f, VkDevice dev, VkQueue q, uint32_t qf,
                                   const VkPhysicalDeviceMemoryProperties *mp, VkBuffer ex_buf, volatile uint32_t *al, size_t n, vka_fd_inflight *inf) {
    int timed_out = 0;
    const size_t nw = n / 4;
    VkBuffer sb = VK_NULL_HANDLE; VkDeviceMemory sm = VK_NULL_HANDLE; void *spv = NULL;
    VkCommandPool cp = VK_NULL_HANDLE; VkCommandBuffer cb = VK_NULL_HANDLE; VkFence fe = VK_NULL_HANDLE;
    VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = n, .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT};
    VkResult r = f->vkCreateBuffer(dev, &bi, NULL, &sb);
    VkMemoryRequirements mr = {0};
    if (!r) f->vkGetBufferMemoryRequirements(dev, sb, &mr);
    uint32_t st = r ? UINT32_MAX : vka_fd_pick_type(mp, mr.memoryTypeBits, UINT32_MAX);
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .allocationSize = mr.size, .memoryTypeIndex = st};
    if (!r && st == UINT32_MAX) r = VK_ERROR_FEATURE_NOT_PRESENT;
    if (!r) r = f->vkAllocateMemory(dev, &ai, NULL, &sm);
    if (!r) r = f->vkBindBufferMemory(dev, sb, sm, 0);
    if (!r) r = f->vkMapMemory(dev, sm, 0, VK_WHOLE_SIZE, 0, &spv);
    VkCommandPoolCreateInfo pi = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, .queueFamilyIndex = qf};
    if (!r) r = f->vkCreateCommandPool(dev, &pi, NULL, &cp);
    VkCommandBufferAllocateInfo ca = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool = cp, .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount = 1};
    if (!r) r = f->vkAllocateCommandBuffers(dev, &ca, &cb);
    VkFenceCreateInfo fi = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    if (!r) r = f->vkCreateFence(dev, &fi, NULL, &fe);
    int ok = 0;
    if (!r) {
        volatile uint32_t *sp = (volatile uint32_t *)spv;
        for (size_t i = 0; i < nw; i++) al[i] = 0;
        if (vka_fd_gpu_submit(f, dev, q, cb, fe, ex_buf, sb, n, 0, &timed_out)) {
            int g_ok = 1, c_ok = 1;
            for (size_t i = 0; i < nw; i++) if (al[i] != 0xa5a5a5a5u) { g_ok = 0; break; }
            for (size_t i = 0; i < nw; i++) { al[i] = (uint32_t)i ^ 0x3c3c5a5au; sp[i] = 0; }
            if (g_ok && vka_fd_gpu_submit(f, dev, q, cb, fe, ex_buf, sb, n, 1, &timed_out)) {
                for (size_t i = 0; i < nw; i++) if (sp[i] != ((uint32_t)i ^ 0x3c3c5a5au)) { c_ok = 0; break; }
                ok = c_ok;
            }
        }
    }
    if (timed_out) {   // retain objects until caller observes GPU completion
        if (inf) *inf = (vka_fd_inflight){.active = 1, .fe = fe, .cp = cp, .spv = spv, .sb = sb, .sm = sm, .m = {.fd = -1}};
    } else {
        if (fe) f->vkDestroyFence(dev, fe, NULL);
        if (cp) f->vkDestroyCommandPool(dev, cp, NULL);
        if (spv) f->vkUnmapMemory(dev, sm);
        if (sb) f->vkDestroyBuffer(dev, sb, NULL);
        if (sm) f->vkFreeMemory(dev, sm, NULL);
    }
    return ok;
}

static inline int vka_fd_test_one(vka_fns *f, VkPhysicalDevice pd, VkDevice dev, VkQueue q, uint32_t qf,
                                  const VkPhysicalDeviceMemoryProperties *mp, int bda, int kind, uint32_t type,
                                  vka_fd_inflight *inf, char *why, size_t whyn) {
    const size_t pg = vka_fd_page_size();
    const size_t n = pg * 4u > 65536u ? pg * 4u : 65536u, nw = n / 4u;
    vka_fd_memory m;
    VkResult r = vka_fd_create_kind(f, pd, dev, mp, n, bda, kind, type, &m);
    if (r) { snprintf(why, whyn, "%s type %u: allocation failed (%d)", vka_fd_kind_name(kind), type, r); return 0; }
    void *at = mmap(NULL, n, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    int ok = 0;
    if (at != MAP_FAILED) {
        void *a = mmap(at, n, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_FIXED, m.fd, 0);
        if (a != MAP_FAILED) {
            volatile uint32_t *orig = (volatile uint32_t *)m.mapped, *alias = (volatile uint32_t *)a;
            ok = 1;
            for (size_t i = 0; i < nw; i++) orig[i] = (uint32_t)i ^ 0x5eed1234u;
            for (size_t i = 0; i < nw; i++) if (alias[i] != ((uint32_t)i ^ 0x5eed1234u)) { ok = 0; break; }
            for (size_t i = 0; i < nw; i++) alias[i] = (uint32_t)i ^ 0xc0ffee00u;
            if (mprotect((char *)a + pg, pg, PROT_READ) || mprotect((char *)a + pg, pg, PROT_READ | PROT_WRITE)) ok = 0;
            for (size_t i = 0; i < nw; i++) if (orig[i] != ((uint32_t)i ^ 0xc0ffee00u) || alias[i] != orig[i]) { ok = 0; break; }
            if (!ok) snprintf(why, whyn, "%s type %u: failed bidirectional fixed alias or mprotect", vka_fd_kind_name(kind), type);
            else if (vka_fd_can_gpu_check(f, q)) {
                ok = vka_fd_gpu_check(f, dev, q, qf, mp, m.buf, alias, n, inf);
                if (inf && inf->active)
                    snprintf(why, whyn, "%s (type %u, %#x): GPU DMA coherence fence wait timed out", vka_fd_kind_name(kind), type, mp->memoryTypes[type].propertyFlags);
                else
                    snprintf(why, whyn, "%s (type %u, %#x): %s fixed alias, mprotect, and GPU DMA coherence",
                             vka_fd_kind_name(kind), type, mp->memoryTypes[type].propertyFlags, ok ? "passed" : "failed");
            } else {
                snprintf(why, whyn, "%s (type %u, %#x): passed bidirectional fixed alias and mprotect (no queue for GPU DMA check)",
                         vka_fd_kind_name(kind), type, mp->memoryTypes[type].propertyFlags);
            }
        } else snprintf(why, whyn, "%s type %u: mmap failed (errno %d)", vka_fd_kind_name(kind), type, errno);
        munmap(at, n);
    } else snprintf(why, whyn, "%s type %u: reservation failed (errno %d)", vka_fd_kind_name(kind), type, errno);
    if (inf && inf->active) { vka_fd_unstage(f, dev, &m); inf->m = m; }
    else vka_fd_destroy(f, dev, &m);
    return ok;
}

static inline int vka_fd_probe(vka_fns *f, VkPhysicalDevice pd, VkDevice dev, VkQueue q, uint32_t qf,
                               const VkPhysicalDeviceMemoryProperties *mp, int bda, int *out_kind, uint32_t *out_type,
                               vka_fd_inflight *out_inf, char *why, size_t whyn) {
    vka_fd_inflight local_inf = {.m = {.fd = -1}}, *inf = out_inf ? out_inf : &local_inf;
    *inf = local_inf;
    int mode = vka_fd_mode();
    if (out_kind) *out_kind = VKA_FD_NONE;
    if (out_type) *out_type = UINT32_MAX;
    if (mode == VKA_FD_NONE) { snprintf(why, whyn, "disabled by DM_VK_FD_ALIAS=0"); return 0; }
    const int order[3] = {VKA_FD_OPAQUE, VKA_FD_DMABUF, VKA_FD_AHB};
    const VkMemoryPropertyFlags hv = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    const VkMemoryPropertyFlags tiers[3] = {hv | VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT | VK_MEMORY_PROPERTY_HOST_CACHED_BIT, hv | VK_MEMORY_PROPERTY_HOST_CACHED_BIT, hv};
    char last[160] = "no compatible backend or host-visible memory type";
    for (int ki = 0; ki < 3; ki++) {
        int kind = order[ki];
        if (mode != -1 && mode != kind) continue;
        uint32_t tried_mask = 0;
        for (int ti = 0; ti < 3; ti++) {
            for (uint32_t t = 0; t < mp->memoryTypeCount && t < 32; t++) {
                if ((tried_mask & (1u << t)) || (mp->memoryTypes[t].propertyFlags & tiers[ti]) != tiers[ti]) continue;
                tried_mask |= 1u << t;
                if (vka_fd_test_one(f, pd, dev, q, qf, mp, bda, kind, t, inf, last, sizeof last)) {
                    if (out_kind) *out_kind = kind;
                    if (out_type) *out_type = t;
                    snprintf(why, whyn, "%s", last); return 1;
                }
                if (inf->active) { snprintf(why, whyn, "%s", last); return 0; }
            }
        }
    }
    snprintf(why, whyn, "%s", last); return 0;
}

static inline int vka_fd_finish_device(vka_fns *f, VkDevice dev, PFN_vkDestroyDevice destroy_dev, vka_fd_inflight *inf, uint64_t wait_ns) {
    if (inf && inf->active) {
        VkResult r = VK_TIMEOUT;
        if (inf->fe && f && f->vkWaitForFences) r = f->vkWaitForFences(dev, 1, &inf->fe, VK_TRUE, wait_ns);
        else if (f && f->vkDeviceWaitIdle) r = f->vkDeviceWaitIdle(dev);
        if (r == VK_SUCCESS && f && f->vkDeviceWaitIdle) {
            VkResult ir = f->vkDeviceWaitIdle(dev);
            if (ir != VK_SUCCESS && ir != VK_ERROR_DEVICE_LOST) r = ir;
        }
        if (r != VK_SUCCESS && r != VK_ERROR_DEVICE_LOST) return 0;
        if (inf->fe && f->vkDestroyFence) f->vkDestroyFence(dev, inf->fe, NULL);
        if (inf->cp && f->vkDestroyCommandPool) f->vkDestroyCommandPool(dev, inf->cp, NULL);
        if (inf->spv && f->vkUnmapMemory) f->vkUnmapMemory(dev, inf->sm);
        if (inf->sb && f->vkDestroyBuffer) f->vkDestroyBuffer(dev, inf->sb, NULL);
        if (inf->sm && f->vkFreeMemory) f->vkFreeMemory(dev, inf->sm, NULL);
        vka_fd_destroy(f, dev, &inf->m);
        *inf = (vka_fd_inflight){.m = {.fd = -1}};
    }
    if (dev && destroy_dev) destroy_dev(dev, NULL);
    return 1;
}
