// Memory probes use the replay's queue family and need the complete buffer lifecycle,
// including cleanup on partial allocation failure. The includer provides vka_fns.
#pragma once

static inline uint32_t vka_replay_queue_family(const VkQueueFamilyProperties *families, uint32_t count) {
    const VkQueueFlags required = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT;
    for (uint32_t i = 0; i < count; i++)
        if (families[i].queueCount && (families[i].queueFlags & required) == required) return i;
    return UINT32_MAX;
}

static inline int vka_probe_buffer_fns(const vka_fns *f) {
    return f->vkCreateBuffer && f->vkDestroyBuffer && f->vkGetBufferMemoryRequirements && f->vkBindBufferMemory &&
           f->vkAllocateMemory && f->vkFreeMemory && f->vkMapMemory && f->vkUnmapMemory;
}
