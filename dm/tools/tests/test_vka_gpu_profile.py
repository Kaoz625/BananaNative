"""Check the replay profiler's step labels without a Vulkan device."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class MeshProfile(unittest.TestCase):
    def test_indirect_and_ordinary_work(self):
        directory = Path(__file__).resolve().parents[2] / "gfx/vk_android"
        header = (directory / "vka.h").read_text()
        src = (directory / "vka_gprof.c").read_text()
        phases = header[header.index("enum { GP_SETUP"):header.index("void vka_gp_memu")]
        types = src[src.index("enum { NK ="):src.index("} gp_what;") + len("} gp_what;")]
        notes = src[src.index("void vka_gp_note"):src.index("void vka_gp_sub_frame")]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "profile"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                           input=HEAD + phases + types + STATE + notes + CASES, text=True, check=True)
            subprocess.run([exe], check=True)


HEAD = """
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
"""

STATE = """
static int vka_gp_active = 1;
static gp_what g_w;
"""

CASES = """
int main(void) {
    char text[200];
    for (unsigned p = GP_SETUP; p <= GP_MESH; p++) {
        g_w = (gp_what){0};
        vka_gp_memu(p, 42);
        assert(g_w.memu == p && g_w.nc == 1 && !g_w.nv && !g_w.nm);
        what_str(&g_w, text, sizeof text);
        assert(strstr(text, "mesh emulation") && !strstr(text, "workgroups"));
        if (p == GP_TASK || p == GP_MESH) {
            vka_gp_memu(p, 42);
            what_str(&g_w, text, sizeof text);
            assert(strstr(text, "000000000000002a x2"));
        } else assert(!strstr(text, "002a"));
    }
    g_w = (gp_what){0};
    vka_gp_note('c', 42, 0, 17);
    what_str(&g_w, text, sizeof text);
    assert(!g_w.memu && strstr(text, "17 workgroups"));
    g_w = (gp_what){0};
    vka_gp_note('m', 42, 11, 5);
    vka_gp_note('v', 43, 12, 9);
    what_str(&g_w, text, sizeof text);
    assert(strstr(text, "1v 1m 0c") && strstr(text, "5 workgroups") && strstr(text, "9 vertices"));
}
"""
