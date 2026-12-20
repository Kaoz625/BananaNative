"""Exercise the Android segment lookup without a Vulkan device."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class SegmentCache(unittest.TestCase):
    def test_hits_aliases_and_generation(self):
        src = (Path(__file__).resolve().parents[2] / "gfx/vk_android/vka_mem.c").read_text()
        search = src[src.index("static int sg_find"):src.index("static int sg_room")]
        cache = src[src.index("enum { NLC ="):src.index("int vka_addr(")]
        cache = "#define sg_find(a) (searches++, sg_find(a))\n" + cache
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "lookup"
            subprocess.run(["cc", "-std=gnu11", "-pthread", "-x", "c", "-", "-o", exe],
                           input=PRELUDE + search + cache + CASES, text=True, check=True)
            subprocess.run([exe], check=True)


PRELUDE = """
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef struct { uintptr_t lo, hi; } seg_t;
static seg_t g_sg[1024];
static int g_nsg;
static _Atomic uint64_t g_sg_gen, g_lkw_rec_ns, g_lkw_oth_ns;
static pthread_rwlock_t g_rw = PTHREAD_RWLOCK_INITIALIZER;
#define mono_ns() 0
#define VKA_ENV(k,d) (d)
#define __builtin_thread_pointer() ((void *)&g_rw)
static int searches;
"""

CASES = """
static void check(void) {
    seg_t tmp;
    uintptr_t block = 1u << 16;
    g_nsg = NLC;
    for (int i = 0; i < NLC; i++)
        g_sg[i] = (seg_t){i * block, (i + 1) * block};
    g_sg_gen++;
    for (int pass = 0; pass < 2; pass++) {
        searches = 0;
        for (int i = 0; i < NLC; i++) {
            const seg_t *s = lookup(i * block + 1, &tmp);
            assert(s && s->lo == i * block);
        }
        assert(searches == (pass ? 0 : NLC));
    }

    uintptr_t alias = NLC * block;
    g_nsg = 2;
    g_sg[1] = (seg_t){alias, alias + 32};
    g_sg_gen++;
    searches = 0;
    for (int i = 0; i < 2; i++) {
        assert(lookup(0, &tmp)->lo == 0);
        assert(lookup(alias + 31, &tmp)->lo == alias);
        assert(!lookup(alias + 32, &tmp));
    }
    assert(searches == 3);
    g_sg[1].lo += 32;
    g_sg[1].hi += 32;
    g_sg_gen++;
    assert(!lookup(alias, &tmp));
    assert(lookup(alias + 32, &tmp)->lo == alias + 32);
}
int main(void) {
    check();
    vka_mem_rec_thread();
    check();
    free(t_lc);
}
"""
