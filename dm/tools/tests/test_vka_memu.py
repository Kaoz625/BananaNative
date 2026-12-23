"""Mesh draws through compute (dm/gfx/vk_android/vka_memu*.c; docs/reference/rendering.md "Mesh draws through compute"): the generated headers are what their sources give
(the helper passes' SPIR-V from memu/*.comp, the test fixtures from dm/host/tests/memu/*.spvasm; skipped without glslangValidator / spirv-as), the record words the C header and
the GLSL passes share are one set, and the switches are documented. The SPIR-V conversion itself is checked by dm/host/tests t_android_memu."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

REPO = Path(__file__).resolve().parents[3]
VKA = REPO / 'dm/gfx/vk_android'


class Memu(unittest.TestCase):
    def regen(self, script, out):
        with tempfile.TemporaryDirectory() as td:
            copy = Path(td) / 'before.h'
            shutil.copy(out, copy)
            try:
                subprocess.run([sys.executable, str(script)], check=True, capture_output=True)
                self.assertEqual(out.read_text(), copy.read_text(), '%s is not what %s makes: run it and commit the header' % (out.name, script.name))
            finally:
                shutil.copy(copy, out)

    @unittest.skipUnless(shutil.which('glslangValidator') and shutil.which('spirv-val'), 'needs glslangValidator and spirv-val')
    def test_helper_header_current(self):
        self.regen(VKA / 'memu/spv.py', VKA / 'vka_memu_helpers_spv.h')

    @unittest.skipUnless(shutil.which('spirv-as') and shutil.which('spirv-val'), 'needs spirv-as and spirv-val')
    def test_fixture_header_current(self):
        self.regen(REPO / 'dm/host/tests/memu/gen.py', REPO / 'dm/host/tests/memu/memu_fixtures.h')

    def test_record_words(self):
        # Every record word has its own index below the record size, and the GLSL passes use only names the header defines
        abi = dict(re.findall(r'^#define (VKA_MEMU_\w+) (\d+)', (VKA / 'vka_memu_abi.h').read_text(), re.M))
        words = {k: int(v) for k, v in abi.items() if k.startswith('VKA_MEMU_R_')}
        size = int(abi['VKA_MEMU_REC_WORDS'])
        spans = {'VKA_MEMU_R_TASK_X': 3, 'VKA_MEMU_R_MESH_X': 3, 'VKA_MEMU_R_DRAW': 5}
        taken = {}
        for k, v in words.items():
            for w in range(v, v + spans.get(k, 1)):
                self.assertLess(w, size, k)
                self.assertNotIn(w, taken, '%s overlaps %s' % (k, taken.get(w)))
                taken[w] = k
        for src in (VKA / 'memu').glob('*'):
            if src.suffix in ('.comp', '.glsl'):
                for name in re.findall(r'VKA_MEMU_\w+', src.read_text()):
                    self.assertIn(name, abi, '%s uses %s' % (src.name, name))

    @unittest.skipUnless(shutil.which('c++'), 'needs a C++ compiler')
    def test_batch_allocations(self):
        # Exercise the helper source directly, with serial equivalents of the GPU
        # atomics. SPIR-V validation cannot tell whether two draw ranges overlap.
        src = (VKA / 'memu/memu_common.glsl').read_text()
        body = src[src.index('uint allocGroups('):].replace('inout uint ', 'uint &')
        harness = r"""
#include "vka_memu_abi.h"
#include <algorithm>
#include <cassert>
using std::min;
using std::max;
using uint = unsigned;
struct { uint first, n, cap; } pc = {0, 2, 36};
uint r[4 * VKA_MEMU_REC_WORDS], ctl[2];
uint atomicAdd(uint &u, uint v) { uint old = u; u += v; return old; }
void atomicMax(uint &u, uint v) { u = max(u, v); }
uint atomicCompSwap(uint &u, uint cmp, uint v) { uint old = u; if (old == cmp) u = v; return old; }
""" + body + r"""
int main() {
    // A task payload, then an indexed draw whose vertices and indices fit exactly.
    uint tasks = 1;
    assert(allocGroups(tasks, 5, 1) == 0);
    r[VKA_MEMU_R_FLAGS] = VKA_MEMU_F_INDEXED;
    r[VKA_MEMU_R_VW] = 4;
    r[VKA_MEMU_R_VSTRIDE] = 8;
    r[VKA_MEMU_R_PSTRIDE] = 6;
    r[VKA_MEMU_R_DRAWV] = 6;
    place(0, 2);
    assert(r[VKA_MEMU_R_TOTAL] == 2 && r[VKA_MEMU_R_VBASE] == 8);
    assert(r[VKA_MEMU_R_PBASE] == 24 && r[VKA_MEMU_R_DRAW] == 12);
    assert(ctl[VKA_MEMU_CTL_ASKED] == 36 && ctl[VKA_MEMU_CTL_OVERFLOW] == 0);
    // A fresh batch keeps submission feedback and has the entire arena again.
    pc.first = 2;
    uint base = pc.first * VKA_MEMU_REC_WORDS;
    r[base + VKA_MEMU_R_FLAGS] = VKA_MEMU_F_INTERLEAVED;
    r[base + VKA_MEMU_R_VSTRIDE] = 12;
    r[base + VKA_MEMU_R_MAXV] = 2;
    r[base + VKA_MEMU_R_VW] = 4;
    place(base, 4);
    assert(r[base + VKA_MEMU_R_TOTAL] == 3 && r[base + VKA_MEMU_R_PBASE] == 8);
    assert(ctl[VKA_MEMU_CTL_ASKED] == 48 && ctl[VKA_MEMU_CTL_OVERFLOW] == ~2u);
    // A large count must never wrap and let later work overwrite earlier output.
    uint n = ~0u;
    allocGroups(n, 12, 12);
    assert(!n && ctl[VKA_MEMU_CTL_ASKED] == ~0u);
    n = 1;
    allocGroups(n, 4, 4);
    assert(!n);
}
"""
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / 'alloc'
            subprocess.run(['c++', '-std=c++17', '-I', str(VKA), '-x', 'c++', '-', '-o', str(exe)],
                           input=harness, text=True, check=True)
            subprocess.run([str(exe)], check=True)

    def test_switches_documented(self):
        env = (REPO / 'docs/env_switches.tsv').read_text()
        for name in ('DM_VK_MESH_EMU', 'DM_VK_MESH_EMU_MB'):
            self.assertRegex(env, r'(?m)^%s\t' % name)


if __name__ == '__main__':
    unittest.main()
