"""Exercise host-side replay and archive paths on synthetic inputs."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

DM = Path(__file__).resolve().parents[2]
VK = DM / "gfx/vk_android"


def function(source, name):
    start = source.index(name)
    return source[start:source.index("\n}", start) + 2]


@unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
class OfflinePaths(unittest.TestCase):
    def run_c(self, code):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "check"
            subprocess.run(["cc", "-O2", "-std=c11", "-I", VK, "-I", DM / "third_party/vulkan-headers/include",
                            "-x", "c", "-", "-o", exe], input="""
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
""" + code, text=True, check=True)
            subprocess.run([exe], check=True)

    def test_sdk_zero_and_missing(self):
        src = (DM / "host/loader.c").read_text()
        for version, expected in [("0_12_17", 0), ("Generic_20_5", 20), ("", -1), ("99999999999", -1)]:
            self.run_c("""
#include <limits.h>
#include <strings.h>
static const char *find_bytes(const char *p, size_t n, const char *s, size_t len) {
    for (; n >= len; p++, n--) if (!memcmp(p, s, len)) return p;
    return NULL;
}
#define memmem find_bytes
typedef struct { const char *base; int ro_off, key_page_off; } module_t;
static int logs, scans;
#define LOG(...) (++logs)
static int dm_sdk_modules(module_t **ms, int n) {
    static char data[] = "NintendoSDK_nnSdk-""" + version + """";
    static module_t module = {data, 0, sizeof(data)-1};
    scans++;
    ms[0] = &module;
    return 1;
}
""" + function(src, "int dm_sdk_major(void)") + """
int main(void) {
    int major = dm_sdk_major();
    assert(major == """ + str(expected) + """ && dm_sdk_major() == major);
    assert(logs == 1 && scans == 1);
}
""")

    def test_lz4b_windows(self):
        self.run_c("""
typedef struct { uint64_t off, stored, size; } nup_z;
typedef struct { nup_z *z; } nup_aux;
typedef struct { int fd; nup_aux *aux; } romfs_img;
enum { B = 4096, N = 129, SIZE = (N-1)*B + 17, TABLE = 16 + 8*(N+1) };
static uint8_t file[TABLE + SIZE], raw[SIZE], out[SIZE];
static int calls;
static int romfs_image_read(int fd, void *p, size_t n, off_t off) {
    assert(off >= 0 && off+n <= sizeof file);
    calls++;
    memcpy(p, file+off, n);
    return 1;
}
""" + function((DM / "host/nx_nca.h").read_text(), "static int nx_lz4(") +
                   function((DM / "host/nup_image.h").read_text(), "static int nup_lz4b_read(") + """
int main(void) {
    memcpy(file, "LZ4B", 4);
    file[4] = 12; file[8] = N;
    uint64_t pos = TABLE;
    for (int i = 0; i < N; i++) {
        memcpy(file+16+8*i, &pos, 8);
        size_t len = i == N-1 ? 17 : B;
        memset(raw+B*i, i+1, len);
        if (i == 64) {
            file[pos++] = 0x1f; file[pos++] = i+1; file[pos++] = 1; file[pos++] = 0;
            int extra = B - 1 - 19 - 5;
            while (extra >= 255) { file[pos++] = 255; extra -= 255; }
            file[pos++] = extra; file[pos++] = 0x50;
            memset(file+pos, i+1, 5); pos += 5;
        } else { memcpy(file+pos, raw+B*i, len); pos += len; }
    }
    memcpy(file+TABLE-8, &pos, 8);
    nup_z z = {0, pos, SIZE};
    nup_aux aux = {&z}; romfs_img m = {0, &aux};
    for (int i = 0; i < N; i++) {
        size_t start = i*B+5, len = SIZE-start-2;
        calls = 0;
        assert(nup_lz4b_read(&m, 0, start, out, len));
        assert(!memcmp(out, raw+start, len));
        assert(calls == 3 + N-i + (N-i+63)/64);
    }
    assert(nup_lz4b_read(&m, 0, 64*B+12, out, 1) && *out == 65);
    assert(!nup_lz4b_read(&m, 0, SIZE, out, 1));
    memset(file+16+65*8, 0, 8);
    assert(!nup_lz4b_read(&m, 0, 0, out, SIZE));
}
""")
