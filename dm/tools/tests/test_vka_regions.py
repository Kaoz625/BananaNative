"""Run the replay's small-copy overlap set without a Vulkan device."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class RegionCopies(unittest.TestCase):
    def test_dense_map(self):
        src = (Path(__file__).resolve().parents[2] / "gfx/vk_android/vka_tex.c").read_text()
        functions = src[src.index("enum { RW_SMALL"):src.index("static int rw_small(")]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "regions"
            subprocess.run(["cc", "-std=c11", "-x", "c", "-", "-o", exe],
                           input=PRELUDE + functions + CASES, text=True, check=True)
            subprocess.run([exe], check=True)


PRELUDE = """
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
typedef void vka_img;
"""

CASES = """
int main(void) {
    const void *image = (void *)0x12340000;
    for (int pass = 0; pass < 2; ++pass)
        for (int y = 0; y < 128; ++y)
            for (int x = 0; x < 128; ++x) {
                uint64_t k = rw_key(image, 0, 0, x, y);
                assert(rw_set_has(k) == pass);
                assert(rw_set_add(k));
            }
    assert(g_rw_n == 128 * 128);
    // Check actual probe lengths after growth. A single cluster makes this quadratic.
    unsigned probes = 0;
    for (unsigned i = 0; i < g_rw_cap; ++i) {
        if (!g_rw_set[i]) continue;
        probes += (i - (uint32_t)g_rw_set[i]) & (g_rw_cap - 1);
    }
    assert(probes < 4 * g_rw_n);
    assert(!rw_set_has(rw_key(image, 0, 1, 0, 0)));
    rw_reset();
    assert(!rw_set_has(rw_key(image, 0, 0, 0, 0)));
    free(g_rw_set);
}
"""
