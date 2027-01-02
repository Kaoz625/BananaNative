// A NUP container (github.com/a55uka/nup, SPEC.md 1.0-draft; android/NUP.md) as a RomFS image: one package's RomFS subtree is turned into the
// in-memory index a DMROMFS1 image has (romfs_image.h), so hle_fs.c's lookups, listings and sizes are the same code for both.
//
// Naming: "<file>.nup", "<file>.nup:<selector>" or "<file>.nup:<selector>/romfs", the selector being base, update/<decimal version> or
// addon/<16 hex digits>; with none, the highest-version update's RomFS, else the base's. The host's own add-on mounts use "aoc/<index>": the addon
// package whose title ID's low 12 bits are the index (pack_android.py's index, tid - application - 0x1000).
//
// A file with several base packages holds a program a base (a Switch 2 Edition beside the original game): "program<n>/<selector>" names program n's, n the low
// nibble of the package's title ID, and a selector without it program 0's (android/NUP.md "Programs"), as in an NX archive (nx_image.h). Add-ons are of every program.
//
// Files: a raw file (codec 0) is an image entry like a DMROMFS1 file (a = its extent's offset in the .nup, b = its size) and is read with pread.
// A zstd file (codec 1, one frame for the whole file) has IMG_ENT_ZSTD set, a = its index in the image's nup_z table; it is decompressed whole
// into memory when the game opens it and kept while it is open, then in a small least-recently-used cache (DM_NUP_CACHE_MB, default 128: memory is tight on the phone, MKW runs with under 700 MB free, and a file decompresses again in milliseconds).
// The largest compressed file in Donkey Kong Bananza is 53 MiB and only 8 are over 16 MiB, so whole-file buffers stay small; a cache on disk
// would have given back what compression saved (5.6 GiB of compressed files that shrink by 13 %).
// A large file (DM_NUP_DISK_MB, default 64 MiB and more; 0 = none) is decompressed by streaming into an unlinked temporary file ($TMPDIR, the app's
// cache folder on Android) and mapped read-only: its pages are the file's (clean page cache the kernel reclaims under pressure, read in again when
// touched), not anonymous memory, and it is decompressed once for the image's life. Pokemon Pokopia's 0x38f972af.fdata is 2.38 GiB: decompressed
// into memory it took 2.38 GiB of anonymous memory for as long as it was open, and the extent's 2.4 GiB buffer beside it while it was decompressed
// (12.5 GB resident at boot with the placed pools, killed by the low-memory killer). Without a temporary file it falls back to memory, as before.
// The large files are kept between starts (DM_NUP_KEEP, default on where DM_TEMP is set): Xenoblade Chronicles X's 9.5 GiB sts.ard took 110-120 s of every start to
// decompress. A kept file is $DM_NUP_DIR/<SHA-256 of its content, from the .nup's TOC> (default folder $DM_TEMP/nup; dm/tools/nup_unpack.py writes the same files in
// Prepare), so a changed .nup never reads another one's bytes. It is written under a name of its own (.part-<pid>-...), synced and only then renamed, so a run stopped part way leaves no file that looks whole, and only when its bytes have that SHA-256.
// <SHA-256>.ok beside it holds the size and the modification time it had when its bytes were last checked, and its own time is the file's last use. A start that finds
// them unchanged maps the file without reading it; any other (written to since, or with no .ok) is hashed first and, when it is damaged, removed and unpacked again.
// Damage that leaves the time alone (failing storage) is found by Prepare, which hashes every file. A file is not kept when that would leave less than
// NUP_KEEP_FREE on the storage. Files no start has used for NUP_KEEP_DAYS go when a new one is written (an earlier version of the game's).
#pragma once
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dirent.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <time.h>
#include <unistd.h>
#include "romfs_image.h"
#include "nsp_toc.h"
#include "plat/plat.h"

// zstd's decompressor (dm/third_party/zstd/zstddeclib.c): DM_NUP_ZSTD is defined where it is linked (the Android host, android/host/CMakeLists.txt,
// and the unit tests). Without it (the Mac and iOS hosts) a compressed file fails to open with a red line (nup_z_get); raw files read as usual
#ifdef DM_NUP_ZSTD
size_t ZSTD_decompress(void *dst, size_t dst_cap, const void *src, size_t src_size);
unsigned ZSTD_isError(size_t code);
const char *ZSTD_getErrorName(size_t code);
typedef struct ZSTD_DCtx_s ZSTD_DStream;
typedef struct ZSTD_inBuffer_s { const void *src; size_t size; size_t pos; } ZSTD_inBuffer;
typedef struct ZSTD_outBuffer_s { void *dst; size_t size; size_t pos; } ZSTD_outBuffer;
ZSTD_DStream *ZSTD_createDStream(void);
size_t ZSTD_freeDStream(ZSTD_DStream *zds);
size_t ZSTD_decompressStream(ZSTD_DStream *zds, ZSTD_outBuffer *output, ZSTD_inBuffer *input);
#endif
#include <sys/mman.h>
#include <time.h>
static inline uint64_t dm_now_ns_nup(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec; }

#define IMG_ENT_ZSTD 4   // in memory only (a NUP image): a = index in nup_z
#define IMG_ENT_LZ4B 0x40 // in memory only: a = extent index in nup_aux.z
#define NUP_NONE 0xFFFFFFFFu

typedef struct {
    uint64_t off, stored, size;
    uint8_t sha[32];       // the content's SHA-256 as the TOC records it (names a kept file)
    uint8_t *buf;          // the decompressed file, or NULL
    uint8_t mapped;        // buf is a read-only map of a temporary file (a large file): kept for the image's life, not in the cache's budget
    uint32_t refs;         // opens holding buf
    uint8_t loading;       // a thread is decompressing it (the others wait on nup_aux.cv)
    uint64_t used;         // LRU stamp
} nup_z;
typedef struct {
    pthread_mutex_t lock; pthread_cond_t cv;
    uint64_t nz, held, budget, clock, disk_min, ndec;   // disk_min: files of this size and more go to a temporary file (0: none); ndec: decompressions
    nup_z *z;
    char what[160];        // "<file> package <selector>", for messages
} nup_aux;

static int nx_lz4(const uint8_t *src, size_t sn, uint8_t *dst, size_t dn);

static int nup_lz4b_read(romfs_img *m, uint64_t index, uint64_t off, void *dst, size_t size) {
    const nup_aux *aux = m->aux;
    const nup_z *z = &aux->z[index];
    uint8_t h[16];
    uint64_t offsets[65], window = 0, limit = 0;
    if (!size) return 1;
    if (off >= z->size || size > z->size - off) return 0;
    if (z->stored < sizeof h || !romfs_image_read(m->fd, h, sizeof h, (off_t)z->off)) return 0;
    uint32_t shift, count, flags;
    memcpy(&shift, h + 4, 4); memcpy(&count, h + 8, 4); memcpy(&flags, h + 12, 4);
    if (memcmp(h, "LZ4B", 4) || shift < 12 || shift > 16 || flags) return 0;
    uint64_t block_size = 1u << shift, table = 16 + 8ull * (count + 1ull);
    uint64_t first, last;
    if (count != (z->size - 1) / block_size + 1 || table > z->stored ||
        !romfs_image_read(m->fd, &first, 8, (off_t)(z->off + 16)) ||
        !romfs_image_read(m->fd, &last, 8, (off_t)(z->off + table - 8)) ||
        first != table || last != z->stored) return 0;

    uint8_t *scratch = NULL, *out = dst;
    int ok = 0;
    while (size) {
        uint64_t i = off / block_size, inside = off % block_size;
        uint64_t raw = z->size - i * block_size;
        if (raw > block_size) raw = block_size;
        // Adjacent blocks share an endpoint. Read only the requested span, in bounded windows.
        if (i >= limit) {
            uint64_t blocks = (off + size - 1) / block_size - i + 1;
            if (blocks > 64) blocks = 64;
            if (!romfs_image_read(m->fd, offsets, (blocks + 1) * sizeof *offsets,
                                  (off_t)(z->off + 16 + 8 * i))) goto done;
            window = i;
            limit = i + blocks;
        }
        uint64_t start = offsets[i - window], end = offsets[i - window + 1];
        if (start < table || end <= start || end > z->stored || end - start > raw) goto done;
        size_t take = raw - inside < size ? (size_t)(raw - inside) : size;
        if (!scratch && !(scratch = malloc(2 * block_size))) goto done;
        // A copy into guest memory can fault into the dirty-page handler if a texture upload
        // protected the destination again. A pread into that same page would return EFAULT.
        const uint8_t *bytes = scratch;
        if (end - start == raw) {
            if (!romfs_image_read(m->fd, scratch, take, (off_t)(z->off + start + inside))) goto done;
        } else {
            uint8_t *decoded = scratch + block_size;
            if (!romfs_image_read(m->fd, scratch, (size_t)(end - start), (off_t)(z->off + start)) ||
                nx_lz4(scratch, (size_t)(end - start), decoded, (size_t)raw)) goto done;
            bytes = decoded + inside;
        }
        memcpy(out, bytes, take);
        out += take; off += take; size -= take;
    }
    ok = 1;
done:
    free(scratch);
    return ok;
}

static void nup_aux_free(void *p) {
    nup_aux *a = p; if (!a) return;
    for (uint64_t i = 0; i < a->nz; i++) { if (a->z[i].mapped) munmap(a->z[i].buf, a->z[i].size ? (size_t)a->z[i].size : 1); else free(a->z[i].buf); }
    free(a->z); pthread_mutex_destroy(&a->lock); pthread_cond_destroy(&a->cv); free(a);
}

// "<file>.nup[:<selector>[/romfs]]" → the file's path in file (NUL-terminated) and the selector in sel ("" for none, "/romfs" dropped). 0 for a
// spec that does not name a .nup. A plaintext NSP ("<file>.nsp...", nsp_toc.h) and an NX archive ("<file>.nx...", nx_image.h) are named the same way
static int nup_split(const char *spec, char *file, size_t fn, char *sel, size_t sn) {
    const char *c = NULL; size_t xl = 0;   // xl: the extension's length with its dot
    for (const char *p = spec; *p; p++) {
        if (!strncmp(p, ".nup:", 5) || !strncmp(p, ".nsp:", 5)) { c = p; xl = 4; }
        else if (!strncmp(p, ".nx:", 4)) { c = p; xl = 3; }
    }
    size_t L = strlen(spec);
    if (!c) {
        if (!((L >= 4 && (!strcmp(spec + L - 4, ".nup") || !strcmp(spec + L - 4, ".nsp"))) || (L >= 3 && !strcmp(spec + L - 3, ".nx")))) return 0;
        if (L >= fn) return 0;
        memcpy(file, spec, L + 1); if (sn) sel[0] = 0; return 1;
    }
    size_t flen = (size_t)(c - spec) + xl;
    if (flen >= fn || strlen(c + xl + 1) >= sn) return 0;
    memcpy(file, spec, flen); file[flen] = 0;
    strlcpy(sel, c + xl + 1, sn);
    size_t s = strlen(sel);
    while (s && sel[s - 1] == '/') sel[--s] = 0;
    if (s >= 6 && !strcmp(sel + s - 6, "/romfs")) sel[s - 6] = 0;
    return 1;
}
static int nup_is_spec(const char *spec) { char file[1100], sel[128]; return spec && nup_split(spec, file, sizeof file, sel, sizeof sel); }

// A .nup's file part may be "fd:<n>/<name>" in place of a path: descriptor n, which the launcher opened for a .nup picked with Android's file picker (an app may open
// such a document only through its provider, by no path; android/NUP.md "A .nup used where it is"). <name> is only for messages. Each image opens its own duplicate
// (reads are pread only, so the shared file position never matters) and closes it with the image; the launcher's descriptor stays open for the process's life.
// 1 and *fd for that form, 0 for a path; -1 (errno EBADF) for the form with a descriptor that is not open
static int nup_fd_spec(const char *file, int *fd) {
    if (strncmp(file, "fd:", 3) || file[3] < '0' || file[3] > '9') return 0;
    char *end; long n = strtol(file + 3, &end, 10);
    if ((*end != '/' && *end) || n < 0 || n > INT_MAX) return 0;
    if (fcntl((int)n, F_GETFD) < 0) { errno = EBADF; return -1; }
    *fd = (int)n; return 1;
}
// A read descriptor of the .nup a spec's file part names (its path, or a duplicate of fd:<n>); -1 with errno
static int nup_open_file(const char *file) {
    int fd = -1, k = nup_fd_spec(file, &fd);
    if (k < 0) return -1;
    if (k) return fcntl(fd, F_DUPFD_CLOEXEC, 0);
    return open(file, O_RDONLY | O_CLOEXEC);
}

static uint32_t nup_u32(const uint8_t *p) { uint32_t v; memcpy(&v, p, 4); return v; }
static uint64_t nup_u64(const uint8_t *p) { uint64_t v; memcpy(&v, p, 8); return v; }
// An NX archive (nx_image.h, included at the end of this file): a file that begins with "NXAR" is opened there, whatever its name
static romfs_img *nx_image_open_fd(int fd, uint64_t fsize, const char *file, const char *sel, char *why, size_t wn);

// Only bounded directory records are needed to infer an omitted program RomFS.
typedef struct {
    const uint8_t *dirs, *kids, *pool;
    uint64_t nd, nkids, pool_size;
} nup_dirs;

static int nup_dir_children(const nup_dirs *t, uint32_t id, uint64_t *first, uint64_t *count) {
    if (id >= t->nd) return 0;
    const uint8_t *d = t->dirs + 0x18ull * id;
    *first = nup_u32(d + 8); *count = nup_u32(d + 12);
    return *first <= t->nkids && *count <= t->nkids - *first;
}

static uint32_t nup_child_dir(const nup_dirs *t, uint32_t parent, const char *name) {
    uint64_t first, count;
    if (!nup_dir_children(t, parent, &first, &count)) return NUP_NONE;
    size_t len = strlen(name);
    uint32_t match = NUP_NONE;
    for (uint64_t i = 0; i < count; i++) {
        uint32_t id = nup_u32(t->kids + 4 * (first + i));
        if (id >= t->nd) continue;
        const uint8_t *d = t->dirs + 0x18ull * id;
        uint32_t off = nup_u32(d);
        if (nup_u32(d + 4) != len || off > t->pool_size || len > t->pool_size - off ||
            memcmp(t->pool + off, name, len)) continue;
        if (match != NUP_NONE) return NUP_NONE;
        match = id;
    }
    return match;
}

static uint32_t nup_program_romfs(const nup_dirs *t, uint32_t root, uint32_t exefs) {
    if (exefs >= t->nd) return NUP_NONE;
    if (nup_child_dir(t, root, "exefs") == exefs) return nup_child_dir(t, root, "romfs");
    uint32_t programs = nup_child_dir(t, root, "program"), match = NUP_NONE;
    uint64_t first, count;
    if (!nup_dir_children(t, programs, &first, &count)) return NUP_NONE;
    for (uint64_t i = 0; i < count; i++) {
        uint32_t id = nup_u32(t->kids + 4 * (first + i));
        if (nup_child_dir(t, id, "exefs") != exefs) continue;
        if (match != NUP_NONE) return NUP_NONE;
        match = id;
    }
    return nup_child_dir(t, match, "romfs");
}

// Opens spec as an image; NULL with errno set (EINVAL for a file that is not a valid NUP or a selector naming no package) and a reason in why.
static romfs_img *nup_image_open(const char *spec, char *why, size_t wn) {
    char file[1100], sel[128]; uint8_t sb[0x80]; uint8_t *toc = NULL; romfs_img *m = NULL; nup_aux *aux = NULL; uint32_t *queue = NULL; uint8_t *seen = NULL;
    int fd = -1, e = EINVAL; struct stat st;
#define NUP_BAD(...) do { snprintf(why, wn, __VA_ARGS__); goto bad; } while (0)
    if (!nup_split(spec, file, sizeof file, sel, sizeof sel)) NUP_BAD("not a .nup path");
    if ((fd = nup_open_file(file)) < 0) { e = errno; NUP_BAD("cannot open %s", file); }
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || !romfs_image_read(fd, sb, sizeof sb, 0)) { e = errno ? errno : EINVAL; NUP_BAD("cannot read the superblock (not a file?)"); }
    e = EINVAL;
    if (!memcmp(sb, "NXAR", 4)) { int f = fd; fd = -1; return nx_image_open_fd(f, (uint64_t)st.st_size, file, sel, why, wn); }   // (nothing else is allocated yet)
    int nsp = !memcmp(sb, "PFS0", 4);   // a plaintext NSP: its TOC is made from it, its files are extents of it at any alignment (nsp_toc.h)
    if (!nsp && memcmp(sb, "NUP\x01", 4)) NUP_BAD("not a NUP file (magic)");
    uint16_t hsize; memcpy(&hsize, sb + 4, 2);
    uint64_t toc_off = nup_u64(sb + 8), toc_size = nup_u64(sb + 0x10), blob = nup_u64(sb + 0x38), fsize = nup_u64(sb + 0x40);
    uint32_t npk = nup_u32(sb + 0x48), sflags = nup_u32(sb + 0x4C);
    if (nsp) {
        if (!nsp_toc_build(fd, (uint64_t)st.st_size, &toc, &toc_size, &npk, why, wn)) { e = EINVAL; goto bad; }
        blob = 0; fsize = (uint64_t)st.st_size;
    } else {
    if (hsize < 0x80 || toc_off < hsize || blob < hsize || blob > fsize || blob % 16 || toc_size < 0x30 || toc_size > (1ull << 31) || toc_off > fsize || toc_size > fsize - toc_off || fsize != (uint64_t)st.st_size)
        NUP_BAD("superblock sizes do not match the file (copied in part?)");
    if (sflags) NUP_BAD("unknown superblock flags %#x", sflags);
    if (!npk) NUP_BAD("no packages");
    if (!(toc = malloc((size_t)toc_size))) { e = ENOMEM; NUP_BAD("out of memory for the TOC"); }
    if (!romfs_image_read(fd, toc, (size_t)toc_size, (off_t)toc_off)) { e = errno ? errno : EINVAL; NUP_BAD("cannot read the TOC"); }
    e = EINVAL;
    { uint8_t h[32]; plat_sha256(toc, (size_t)toc_size, h); if (memcmp(h, sb + 0x18, 32)) NUP_BAD("the TOC's SHA-256 does not match (a damaged file)"); }
    }
    if (memcmp(toc, "TOC\x01", 4) || nup_u32(toc + 4) != npk) NUP_BAD("bad TOC header");
    uint64_t nd = nup_u64(toc + 8), nf = nup_u64(toc + 0x10), pool_off = nup_u64(toc + 0x18), pool_size = nup_u64(toc + 0x20);
    uint64_t o_pk = 0x30, o_dir = o_pk + 0x40ull * npk;
    if (nd > toc_size / 0x18 || nf > toc_size / 0x50 || nd + nf > UINT32_MAX) NUP_BAD("bad TOC counts");
    uint64_t o_file = o_dir + 0x18 * nd, o_kids = o_file + 0x50 * nf;
    if (o_kids > toc_size || pool_off < o_kids || pool_off > toc_size || pool_size > toc_size - pool_off) NUP_BAD("TOC regions out of bounds");
    uint64_t nkids = (pool_off - o_kids) / 4;   // the children array runs up to the string pool (SPEC §3: the pool comes after it)
    const uint8_t *pool = toc + pool_off;

    // The package
    nup_dirs dirs = {toc + o_dir, toc + o_kids, pool, nd, nkids, pool_size};
    int64_t pick = -1; uint32_t best_ver = 0, root = NUP_NONE; int want_kind = -1; uint64_t want_tid = 0; uint32_t want_ver = 0; int aoc = -1;
    int prog = 0, nbase = 0;   // the program asked for, and the base packages: with one, every package is of program 0 whatever its title ID
    if (!strncmp(sel, "program", 7) && sel[7] >= '0' && sel[7] <= '9') {
        char *end; long v = strtol(sel + 7, &end, 10);
        if (*end != '/' || !end[1] || v > 15 || (sel[7] == '0' && end != sel + 8)) NUP_BAD("unknown selector \"%s\" (program<n>/ goes before base, update/<version> or addon/<title ID>)", sel);
        prog = (int)v; memmove(sel, end + 1, strlen(end + 1) + 1);
    }
    for (uint32_t i = 0; i < npk; i++) nbase += toc[o_pk + 0x40ull * i + 0x18] == 0;
    if (nbase > 1) {   // as nup.py _programs: bases of one game, an index each, program 0 among them, and every update of one of them
        uint64_t app = 0; uint32_t have = 0;
        for (uint32_t i = 0; i < npk; i++) {
            const uint8_t *p = toc + o_pk + 0x40ull * i; if (p[0x18] != 0) continue;
            uint64_t tid = nup_u64(p), a = tid & 0x00fffffffffffff0ull; uint32_t bit = 1u << (tid & 0xf);
            if (have && a != app) NUP_BAD("base packages of more than one game");
            if (have & bit) NUP_BAD("more than one base package of program %u", (unsigned)(tid & 0xf));
            app = a; have |= bit;
        }
        if (!(have & 1)) NUP_BAD("%d base packages, none of them of program 0", nbase);
        for (uint32_t i = 0; i < npk; i++) {
            const uint8_t *p = toc + o_pk + 0x40ull * i; uint64_t tid = nup_u64(p);
            if (p[0x18] == 1 && ((tid & 0x00fffffffffffff0ull) != app || !(have & 1u << (tid & 0xf)))) NUP_BAD("package %u (%016llX) is of none of the base packages", i, (unsigned long long)tid);
        }
        if (!(have & 1u << prog)) NUP_BAD("the file has no program %d", prog);
    } else if (prog) NUP_BAD("the file holds one program: no program %d", prog);
    if (!sel[0]) want_kind = -2;   // the highest-version update, else the base
    else if (!strcmp(sel, "base")) want_kind = 0;
    else if (!strncmp(sel, "update/", 7) && sel[7] && strspn(sel + 7, "0123456789") == strlen(sel + 7)) { want_kind = 1; want_ver = (uint32_t)strtoul(sel + 7, NULL, 10); }
    else if (!strncmp(sel, "addon/", 6) && strlen(sel + 6) == 16 && strspn(sel + 6, "0123456789abcdefABCDEF") == 16) { want_kind = 2; want_tid = strtoull(sel + 6, NULL, 16); }
    else if (!strncmp(sel, "aoc/", 4) && sel[4] && strspn(sel + 4, "0123456789") == strlen(sel + 4)) { want_kind = 2; aoc = atoi(sel + 4); }
    else NUP_BAD("unknown selector \"%s\" (base, update/<version> or addon/<title ID>)", sel);
    for (uint32_t i = 0; i < npk; i++) {
        const uint8_t *p = toc + o_pk + 0x40ull * i; uint8_t kind = p[0x18];
        if (kind >= 5) NUP_BAD("package %u: unknown kind %u", i, kind);
        if (nbase > 1 && kind <= 1 && (int)(p[0] & 0xf) != prog) continue;   // another program's
        uint32_t romfs = nup_u32(p + 0x10);
        if (romfs == NUP_NONE && kind <= 1) romfs = nup_program_romfs(&dirs, nup_u32(p + 8), nup_u32(p + 12));
        if (romfs == NUP_NONE) continue;
        uint64_t tid = nup_u64(p); uint32_t ver = nup_u32(p + 0x14);
        if (want_kind == -2) { if (kind == 1 && (pick < 0 || toc[o_pk + 0x40 * pick + 0x18] != 1 || ver > best_ver)) { pick = i; best_ver = ver; root = romfs; }
                               else if (kind == 0 && pick < 0) { pick = i; root = romfs; } }
        else if (kind == 2 && want_kind == 2 && (aoc >= 0 ? (int)(tid & 0xfff) == aoc : tid == want_tid)) {
            // an add-on: its newest version (a container can hold an add-on and a later version of it; Horizon installs only the newest, which replaces the older)
            if (pick < 0 || ver > best_ver) { pick = i; best_ver = ver; root = romfs; }
        }
        else if (kind == want_kind && want_kind != 2 && (want_kind == 0 || (want_kind == 1 && ver == want_ver))) { pick = i; root = romfs; break; }
    }
    if (pick < 0) NUP_BAD("no package %s with a RomFS", sel[0] ? sel : "(update or base)");
    if (root >= nd) NUP_BAD("package romfs_dir out of range");

    // Breadth-first walk from the RomFS root: entry 0 is the root, each directory's children are one run of entries (romfs_image_open's shape)
    uint64_t n = 1, names = 0, nz = 0;
    if (!(queue = malloc(sizeof *queue * (size_t)(nd + 1))) || !(seen = calloc((size_t)nd, 1))) { e = ENOMEM; NUP_BAD("out of memory"); }
    // pass 1: count entries, name bytes and compressed files, and check the tree
    { uint64_t qh = 0, qt = 0; queue[qt++] = root; seen[root] = 1;
      while (qh < qt) {
          const uint8_t *d = toc + o_dir + 0x18ull * queue[qh++];
          uint64_t first = nup_u32(d + 8), cnt = nup_u32(d + 12);
          if (first > nkids || cnt > nkids - first) NUP_BAD("a directory's children are out of range");
          const uint8_t *prev = NULL; uint32_t plen = 0;
          for (uint64_t j = 0; j < cnt; j++) {
              uint32_t id = nup_u32(toc + o_kids + 4 * (first + j));
              if (id >= nd + nf) NUP_BAD("a child node id is out of range");
              const uint8_t *r = id < nd ? toc + o_dir + 0x18ull * id : toc + o_file + 0x50ull * (id - nd);
              uint32_t no = nup_u32(r), nl = nup_u32(r + 4);
              if ((uint64_t)no + nl > pool_size || !nl || nl > 0x300) NUP_BAD("a name is out of range");
              const uint8_t *nm = pool + no;
              if (memchr(nm, 0, nl) || memchr(nm, '/', nl) || (nl == 1 && nm[0] == '.') || (nl == 2 && !memcmp(nm, "..", 2))) NUP_BAD("a name is not a plain file name");
              if (prev) { int c = memcmp(prev, nm, plen < nl ? plen : nl); if (c > 0 || (!c && plen >= nl)) NUP_BAD("children are not sorted by name (or repeat a name)"); }
              prev = nm; plen = nl;
              if (id < nd) { if (seen[id]) NUP_BAD("a directory is reached twice"); seen[id] = 1; queue[qt++] = id; }
              else {
                  uint64_t size = nup_u64(r + 8), xo = nup_u64(r + 0x10), xs = nup_u64(r + 0x18); uint8_t codec = r[0x40];
                  if (codec > 2) NUP_BAD("unknown codec %u", codec);
                  if (size && (xo < blob || (xo % 16 && !nsp) || xs > fsize - xo || xo > fsize)) NUP_BAD("a file's extent is out of bounds");
                  if (!nsp && xs && xo < toc_off + toc_size && xo + xs > toc_off) NUP_BAD("a file overlaps the TOC");
                  if (!codec && xs != size) NUP_BAD("a raw file's extent is not its size");
                  if (codec) { if (!xs || !size || r[0x41]) NUP_BAD("an invalid compressed extent"); nz++; }
              }
              n++; names += nl;
          }
      }
    }
    if (n > UINT32_MAX) NUP_BAD("too many entries");
    // pass 2: the entries, in the same order
    size_t isz = (size_t)n * sizeof(img_ent) + (size_t)names;
    if (!(m = calloc(1, sizeof *m))) { e = ENOMEM; NUP_BAD("out of memory"); }
    m->fd = fd; fd = -1;
    if (!(m->e = malloc(isz ? isz : 1)) || !(aux = calloc(1, sizeof *aux))) { e = ENOMEM; NUP_BAD("out of memory"); }
    pthread_mutex_init(&aux->lock, NULL); pthread_cond_init(&aux->cv, NULL);
    if (nz && !(aux->z = calloc((size_t)nz, sizeof *aux->z))) { e = ENOMEM; NUP_BAD("out of memory"); }
    m->n = n; m->names = (const char *)m->e + n * sizeof(img_ent); aux->nz = nz;
    { const char *mb = getenv("DM_NUP_CACHE_MB"); aux->budget = (uint64_t)(mb && *mb ? atoll(mb) : 128) << 20; }
    { const char *mb = getenv("DM_NUP_DISK_MB"); aux->disk_min = (uint64_t)((mb && *mb ? strtod(mb, NULL) : 64) * 1048576.0); }   // (a fraction of a MiB: the unit test)
    { const char *b = strrchr(file, '/'); snprintf(aux->what, sizeof aux->what, "%s package %s", b ? b + 1 : file, sel[0] ? sel : "(newest)"); }
    m->aux = aux; m->aux_free = nup_aux_free;
    { char *np = (char *)m->names; uint64_t at = 0, k = 1, zi = 0, qh = 0, qt = 0;
      memset(&m->e[0], 0, sizeof m->e[0]); queue[qt++] = root;
      // entry k of a directory is dequeued in entry order: the queue holds NUP dir ids and, in step, the image entries they became (entry 0, then each directory child in turn)
      uint64_t *ent_of = malloc(sizeof *ent_of * (size_t)(nd + 1)); if (!ent_of) { e = ENOMEM; NUP_BAD("out of memory"); }
      ent_of[0] = 0;
      while (qh < qt) {
          uint64_t me = ent_of[qh]; const uint8_t *d = toc + o_dir + 0x18ull * queue[qh++];
          uint64_t first = nup_u32(d + 8), cnt = nup_u32(d + 12);
          m->e[me].a = k; m->e[me].b = cnt;
          for (uint64_t j = 0; j < cnt; j++, k++) {
              uint32_t id = nup_u32(toc + o_kids + 4 * (first + j));
              const uint8_t *r = id < nd ? toc + o_dir + 0x18ull * id : toc + o_file + 0x50ull * (id - nd);
              uint32_t no = nup_u32(r), nl = nup_u32(r + 4);
              img_ent *x = &m->e[k]; memset(x, 0, sizeof *x);
              x->name = (uint32_t)at; x->nlen = (uint16_t)nl; memcpy(np + at, pool + no, nl); at += nl;
              if (id < nd) { ent_of[qt] = k; queue[qt++] = id; }
              else {
                  x->type = 1; x->b = nup_u64(r + 8);
                  if (r[0x40]) {
                      nup_z *z = &aux->z[zi]; z->off = nup_u64(r + 0x10); z->stored = nup_u64(r + 0x18); z->size = x->b; memcpy(z->sha, r + 0x20, sizeof z->sha);
                      x->a = zi++; x->flags = r[0x40] == 2 ? IMG_ENT_LZ4B : IMG_ENT_ZSTD;
                  }
                  else x->a = nup_u64(r + 0x10);
              }
          }
      }
      free(ent_of);
    }
    free(queue); free(seen); free(toc);
    return m;
bad:
    if (m) { m->aux = NULL; romfs_image_close(m); m = NULL; } else if (fd >= 0) close(fd);
    nup_aux_free(aux); free(queue); free(seen); free(toc);
    errno = e; return NULL;
#undef NUP_BAD
}

// Frees cached buffers no open holds, oldest first, until the cache fits its budget (or only held ones are left). Called with a->lock held
static void nup_z_trim(nup_aux *a) {
    while (a->held > a->budget) {
        nup_z *old = NULL;
        for (uint64_t i = 0; i < a->nz; i++) { nup_z *z = &a->z[i]; if (z->buf && !z->mapped && !z->refs && !z->loading && (!old || z->used < old->used)) old = z; }
        if (!old) return;
        free(old->buf); old->buf = NULL; a->held -= old->size;
    }
}
#ifdef DM_NUP_ZSTD
#define NUP_KEEP_FREE (4ull << 30)   // what must stay free on the storage once a file is kept
#define NUP_KEEP_DAYS 30
// The folder of the kept files and z's name in it; 0 when none are kept (DM_NUP_KEEP=0, no DM_NUP_DIR or DM_TEMP, or a TOC without the file's SHA-256)
static int nup_keep_names(const nup_z *z, char *dir, size_t dn, char *path, size_t pn) {
    const char *on = getenv("DM_NUP_KEEP"), *own = getenv("DM_NUP_DIR"), *t = own && *own ? own : getenv("DM_TEMP"); char hex[65]; uint8_t any = 0;
    if ((on && !strcmp(on, "0")) || !t || !*t) return 0;
    for (int i = 0; i < 32; i++) { any |= z->sha[i]; snprintf(hex + 2 * i, 3, "%02x", z->sha[i]); }
    return any && snprintf(dir, dn, t == own ? "%s" : "%s/nup", t) < (int)dn && snprintf(path, pn, "%s/%s", dir, hex) < (int)pn;
}
#ifdef __APPLE__
#define NUP_MTIM st_mtimespec
#else
#define NUP_MTIM st_mtim
#endif
// The record beside a kept file (<path>.ok; dm/tools/nup_unpack.py writes the same line): its size and modification time when its bytes were last checked
static void nup_keep_line(const struct stat *st, char *b, size_t n) {
    snprintf(b, n, "%llu %lld %09ld\n", (unsigned long long)st->st_size, (long long)st->NUP_MTIM.tv_sec, (long)st->NUP_MTIM.tv_nsec);
}
static int nup_keep_checked(const char *path, const struct stat *st) {
    char ok[1110], want[80], got[80] = ""; snprintf(ok, sizeof ok, "%s.ok", path); nup_keep_line(st, want, sizeof want);
    int f = open(ok, O_RDONLY | O_CLOEXEC); if (f < 0) return 0;
    ssize_t n = read(f, got, sizeof got - 1); close(f);
    if (n != (ssize_t)strlen(want) || memcmp(got, want, (size_t)n)) return 0;
    utimensat(AT_FDCWD, ok, NULL, 0);   // its last use (nup_keep_sweep)
    return 1;
}
static void nup_keep_record(const char *path, int t) {
    struct stat st; char ok[1110], b[80]; if (fstat(t, &st)) return;
    snprintf(ok, sizeof ok, "%s.ok", path); nup_keep_line(&st, b, sizeof b);
    int f = open(ok, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600); if (f < 0) return;   // without a record the next start hashes the file: nothing is lost
    if (write(f, b, strlen(b)) != (ssize_t)strlen(b)) unlink(ok);
    close(f);
}
static void nup_keep_remove(const char *path) { char ok[1110]; snprintf(ok, sizeof ok, "%s.ok", path); unlink(ok); unlink(path); }
// Whether an open file's bytes have z's SHA-256. Read, not mapped: storage that fails gives an error here, not a SIGBUS
static int nup_keep_sound(int t, const nup_z *z) {
    enum { CH = 8 << 20 }; uint8_t *b = malloc(CH), h[32]; plat_sha256_t c; uint64_t at = 0; if (!b) return 0;
    plat_sha256_init(&c);
    while (at < z->size) {
        ssize_t n = pread(t, b, CH, (off_t)at);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        plat_sha256_update(&c, b, (size_t)n); at += (uint64_t)n;
    }
    free(b); plat_sha256_final(h, &c);
    return at == z->size && !memcmp(h, z->sha, 32);
}
// z's kept file, mapped read-only; NULL when there is none. One of another size, or whose bytes are not z's, is removed
static uint8_t *nup_z_kept(const nup_z *z) {
    char dir[1024], path[1100]; struct stat st; void *p = MAP_FAILED;
    if (!z->size || !nup_keep_names(z, dir, sizeof dir, path, sizeof path)) return NULL;
    int t = open(path, O_RDONLY | O_CLOEXEC); if (t < 0) return NULL;
    if (fstat(t, &st) || !S_ISREG(st.st_mode) || (uint64_t)st.st_size != z->size) { LOG("fs NUP: the kept file %s is not the %llu bytes it should be: written again", path, (unsigned long long)z->size); nup_keep_remove(path); }
    else {
        int ok = nup_keep_checked(path, &st);
        if (!ok) {   // written to since it was checked, or never recorded: read it once
            uint64_t t0 = dm_now_ns_nup(); ok = nup_keep_sound(t, z);
            LOG("fs NUP: the kept file %s: %s (%.1f s to check it)", path, ok ? "its bytes are right" : "damaged, written again", (dm_now_ns_nup() - t0) / 1e9);
            if (ok) nup_keep_record(path, t); else nup_keep_remove(path);
        }
        if (ok) p = mmap(NULL, (size_t)z->size, PROT_READ, MAP_SHARED, t, 0);
    }
    close(t);
    return p == MAP_FAILED ? NULL : p;
}
// Removes what no start will use: the part files of other processes (runs stopped while they wrote) and kept files unused for NUP_KEEP_DAYS
// (the later of their own time and their record's), with their records. Only names this file gives (nup_unpack.py sweep does the same)
static void nup_keep_sweep(const char *dir) {
    DIR *d = opendir(dir); if (!d) return;
    char mine[40]; int mn = snprintf(mine, sizeof mine, ".part-%ld-", (long)getpid()); time_t now = time(NULL);
    for (struct dirent *x; (x = readdir(d));) {
        struct stat st; int part = !strncmp(x->d_name, ".part-", 6);
        size_t n = strlen(x->d_name); int rec = n == 67 && !strcmp(x->d_name + 64, ".ok");
        if (part ? !strncmp(x->d_name, mine, (size_t)mn) : (n != 64 && !rec) || strspn(x->d_name, "0123456789abcdef") != 64) continue;
        if (fstatat(dirfd(d), x->d_name, &st, AT_SYMLINK_NOFOLLOW) || !S_ISREG(st.st_mode)) continue;
        char other[72]; struct stat so; snprintf(other, sizeof other, rec ? "%.64s" : "%.64s.ok", x->d_name);
        int has = !part && !fstatat(dirfd(d), other, &so, AT_SYMLINK_NOFOLLOW);
        if (rec) { if (!has) unlinkat(dirfd(d), x->d_name, 0); continue; }   // (a record goes with its file)
        time_t used = has && so.st_mtime > st.st_mtime ? so.st_mtime : st.st_mtime;
        if (part || now - used > (time_t)NUP_KEEP_DAYS * 86400) { unlinkat(dirfd(d), x->d_name, 0); if (has) unlinkat(dirfd(d), other, 0); }
    }
    closedir(d);
}
// Separate opens (even on different mounts) can unpack into the same game's directory.
// Charge only the bytes still to write against the free space seen by every other writer.
static pthread_mutex_t nup_keep_mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t nup_keep_pending;
static int nup_keep_reserve(uint64_t room, uint64_t size) {   // under nup_keep_mu, including the statvfs snapshot
    if (room < NUP_KEEP_FREE || room - NUP_KEEP_FREE < nup_keep_pending || room - NUP_KEEP_FREE - nup_keep_pending < size) return 0;
    nup_keep_pending += size;
    return 1;
}
static void nup_keep_release(uint64_t size) {
    pthread_mutex_lock(&nup_keep_mu);
    nup_keep_pending -= size;
    pthread_mutex_unlock(&nup_keep_mu);
}

// The SHA-256 of what is being written, on a thread of its own, a chunk at a time: the decompressor fills the other buffer meanwhile (the Android build hashes in plain C,
// slower than zstd decompresses)
typedef struct { plat_sha256_t c; const uint8_t *p; size_t n; pthread_t th; int on; } nup_hasher;
static void *nup_hash_run(void *v) { nup_hasher *h = v; plat_sha256_update(&h->c, h->p, h->n); return NULL; }
static void nup_hash_wait(nup_hasher *h) { if (h->on) { pthread_join(h->th, NULL); h->on = 0; } }
static void nup_hash_add(nup_hasher *h, const uint8_t *p, size_t n) {   // p stays as it is until the next call or nup_hash_wait
    nup_hash_wait(h); h->p = p; h->n = n;
    if (pthread_create(&h->th, NULL, nup_hash_run, h)) nup_hash_run(h); else h->on = 1;
}
// A large file: its frame decompressed by streaming (8 MiB at a time) into a temporary file, mapped read-only: with *keep one that stays for the next start
// (nup_z_kept; *keep is cleared when it could not, or when the bytes do not have z's SHA-256), else an unlinked one. NULL when there is no temporary file (the caller falls back to memory) or the frame is
// bad (*bad set, the reason in why)
static uint8_t *nup_z_disk(int fd, const nup_z *z, int *keep, int *bad, char *why, size_t wn) {
    const char *td = getenv("TMPDIR"); char path[1200], dir[1024], kept[1100]; struct statvfs vs; int t = -1;
    if (*keep) {
        *keep = 0;
        if (nup_keep_names(z, dir, sizeof dir, kept, sizeof kept) && (!mkdir(dir, 0700) || errno == EEXIST)) {
            nup_keep_sweep(dir);
            pthread_mutex_lock(&nup_keep_mu);
            uint64_t room = statvfs(dir, &vs) ? 0 : (uint64_t)vs.f_bavail * vs.f_frsize;
            int reserved = nup_keep_reserve(room, z->size);
            pthread_mutex_unlock(&nup_keep_mu);
            if (!reserved) LOG("fs NUP: a %llu MiB file is not kept for the next start: %llu MiB free before pending writes", (unsigned long long)(z->size >> 20), (unsigned long long)(room >> 20));
            else {
                snprintf(path, sizeof path, "%s/.part-%ld-XXXXXX", dir, (long)getpid());
                if ((t = mkstemp(path)) >= 0) *keep = 1;
                else nup_keep_release(z->size);
            }
        }
    }
    if (t < 0) { snprintf(path, sizeof path, "%s/nup-XXXXXX", td && *td ? td : "/tmp"); t = mkstemp(path); }
    if (t < 0) { LOG("[RED] fs NUP: no temporary file in %s (errno %d): a %llu MiB compressed file is decompressed into memory", td && *td ? td : "/tmp", errno, (unsigned long long)(z->size >> 20)); return NULL; }
    if (!*keep) unlink(path);
    enum { CH = 8 << 20 };
    uint8_t *in = malloc(CH), *outb = malloc(CH), *outb2 = *keep ? malloc(CH) : NULL; ZSTD_DStream *ds = ZSTD_createDStream(); uint64_t done = 0, rd = 0; int e = 0, wr = 0; size_t last = 0;
    nup_hasher hs = {.on = 0}; plat_sha256_init(&hs.c);
    if (!in || !outb || (*keep && !outb2) || !ds) e = ENOMEM;
    while (!e && rd < z->stored) {
        size_t n = z->stored - rd < CH ? (size_t)(z->stored - rd) : CH;
        if (!romfs_image_read(fd, in, n, (off_t)(z->off + rd))) { e = errno ? errno : EIO; snprintf(why, wn, "cannot read the extent (errno %d)", e); *bad = 1; break; }
        rd += n;
        ZSTD_inBuffer ib = {in, n, 0};
        // Until this chunk is consumed, and at the extent's end until the decoder has given out all it holds (a full output buffer may leave decoded bytes inside it)
        for (int more = 1; !e && more;) {
            ZSTD_outBuffer ob = {outb, CH, 0};
            size_t r = ZSTD_decompressStream(ds, &ob, &ib); last = r;
            if (ZSTD_isError(r)) { LOG("[RED] fs NUP: streaming zstd refused a %llu MiB file (%s): decompressed into memory", (unsigned long long)(z->size >> 20), ZSTD_getErrorName(r)); e = EIO; break; }   // (e.g. a frame window beyond the streaming limit: the one-shot decoder has none)
            more = ib.pos < ib.size || (rd == z->stored && r != 0 && ob.pos == ob.size);
            if (done + ob.pos > z->size) { snprintf(why, wn, "zstd: the frame is longer than the file's %llu bytes", (unsigned long long)z->size); e = EIO; *bad = 1; break; }
            for (size_t w = 0; w < ob.pos;) { ssize_t k = pwrite(t, outb + w, ob.pos - w, (off_t)(done + w)); if (k <= 0) { e = errno ? errno : EIO; wr = 1; break; } w += (size_t)k; }
            if (e) break;
            done += ob.pos;
            if (*keep) nup_keep_release(ob.pos);
            if (*keep) { nup_hash_add(&hs, outb, ob.pos); uint8_t *x = outb; outb = outb2; outb2 = x; }   // (the thread before is done: outb2 is free)
        }
    }
    if (!e && done != z->size) { snprintf(why, wn, "zstd: short frame (%llu of %llu bytes; %llu of %llu stored bytes read, the decoder %s)", (unsigned long long)done, (unsigned long long)z->size, (unsigned long long)rd, (unsigned long long)z->stored, last ? "still wanted input: the extent is cut short" : "ended its frame there"); e = EIO; *bad = 1; }
    nup_hash_wait(&hs); free(in); free(outb); free(outb2); if (ds) ZSTD_freeDStream(ds);
    if (*keep && done < z->size) nup_keep_release(z->size - done);
    if (!e && *keep) {
        uint8_t h[32]; plat_sha256_final(h, &hs.c);
        if (memcmp(h, z->sha, 32)) {   // this start reads it as it would with nothing kept; the next does not take it for a good one
            LOG("[RED] fs NUP: a %llu MiB file does not match its SHA-256 (the .nup is damaged: copy it again): not kept for the next start", (unsigned long long)(z->size >> 20));
            unlink(path); *keep = 0;
        }
    }
    if (!e && *keep && fsync(t)) { e = errno ? errno : EIO; wr = 1; }   // (synced before it takes its name: a power cut leaves no whole-looking file)
    if (*keep && (e || rename(path, kept))) {
        unlink(path); *keep = 0;
        if (wr) {   // the folder does not take the file (a FAT32 card's 4 GiB limit, a full or removed card): as without one, a temporary file in $TMPDIR
            LOG("fs NUP: a %llu MiB file cannot be kept in %s (errno %d): a temporary file for this start", (unsigned long long)(z->size >> 20), dir, e);
            close(t); int no = 0; return nup_z_disk(fd, z, &no, bad, why, wn);
        }
    }
    if (*keep) nup_keep_record(kept, t);
    void *p = MAP_FAILED;
    if (!e) p = mmap(NULL, z->size ? (size_t)z->size : 1, PROT_READ, MAP_SHARED, t, 0);
    close(t);   // (the map keeps the file; unlinked, it goes with the map)
    if (p == MAP_FAILED) { if (!*bad && e != EIO) LOG("[RED] fs NUP: no temporary file for a %llu MiB compressed file in %s (errno %d): decompressed into memory", (unsigned long long)(z->size >> 20), td && *td ? td : "/tmp", e ? e : errno); return NULL; }
    return p;
}
#endif
// The decompressed bytes of compressed file zi, held for the caller (one reference: nup_z_put gives it back). NULL with errno set on failure, the
// reason in why. A file being decompressed by another thread is waited for, not decompressed twice
static const uint8_t *nup_z_get(romfs_img *m, uint64_t zi, char *why, size_t wn) {
    nup_aux *a = m->aux; nup_z *z = &a->z[zi];
    pthread_mutex_lock(&a->lock);
    while (z->loading) pthread_cond_wait(&a->cv, &a->lock);
    if (z->buf) { z->refs++; z->used = ++a->clock; pthread_mutex_unlock(&a->lock); return z->buf; }
    z->loading = 1; pthread_mutex_unlock(&a->lock);
    uint8_t *out = NULL, *src = NULL; int e = 0;
#ifndef DM_NUP_ZSTD
    snprintf(why, wn, "this host is built without a zstd decompressor (DM_NUP_ZSTD)"); e = ENOTSUP;
#else
    int bad = 0; uint8_t mapped = 0;
    if (a->disk_min && z->size >= a->disk_min) {
        uint64_t t0 = dm_now_ns_nup(); int keep = 1;
        if ((out = nup_z_kept(z))) { mapped = 1; LOG("fs NUP: a %.0f MiB compressed file of %s: the file kept from an earlier start, mapped read-only", z->size / 1048576.0, a->what); }
        else if ((out = nup_z_disk(m->fd, z, &keep, &bad, why, wn))) { mapped = 1; LOG("fs NUP: a %.0f MiB compressed file of %s decompressed into a temporary file (%.1f s), mapped read-only%s", z->size / 1048576.0, a->what, (dm_now_ns_nup() - t0) / 1e9, keep ? ", kept for the next start" : ""); }
        else if (bad) e = EIO;
    }
    if (mapped || e) {}
    else if (!(out = malloc(z->size ? (size_t)z->size : 1)) || !(src = malloc((size_t)z->stored))) { snprintf(why, wn, "out of memory for %llu bytes", (unsigned long long)z->size); e = ENOMEM; }
    else if (!romfs_image_read(m->fd, src, (size_t)z->stored, (off_t)z->off)) { e = errno ? errno : EIO; snprintf(why, wn, "cannot read the extent (errno %d)", e); }
    else {
        size_t r = ZSTD_decompress(out, (size_t)z->size, src, (size_t)z->stored);
        if (ZSTD_isError(r) || r != z->size) {
            // The decoder's error strings are stripped (dm/third_party/zstd), so name what the extent holds: a package copy that has zeros where a file was (a
            // cut or sparse copy) or other wrong bytes shows in the extent's start, and says the file must be copied again, not that the reader is wrong
            size_t nz4 = z->stored < 4096 ? (size_t)z->stored : 4096, nzero = 0; while (nzero < nz4 && !src[nzero]) nzero++;
            snprintf(why, wn, "zstd: %s (%zu of %llu bytes decoded); the stored extent (%llu bytes at 0x%llx of the .nup) begins %02x %02x %02x %02x%s",
                     ZSTD_isError(r) ? "the frame does not decode" : "short frame", ZSTD_isError(r) ? 0 : r, (unsigned long long)z->size, (unsigned long long)z->stored, (unsigned long long)z->off,
                     src[0], z->stored > 1 ? src[1] : 0, z->stored > 2 ? src[2] : 0, z->stored > 3 ? src[3] : 0,
                     nzero == nz4 ? " and is all zeros there: the package file is damaged or was copied incompletely; copy it again and check it against its hashes" : "");
            e = EIO;
        }
    }
#endif
    free(src);
    pthread_mutex_lock(&a->lock);
    z->loading = 0;
#ifdef DM_NUP_ZSTD
    if (e) { if (!mapped) free(out); out = NULL; }
    else {
        z->buf = out; z->mapped = mapped; z->refs++; z->used = ++a->clock; a->ndec++; if (!mapped) a->held += z->size; nup_z_trim(a);
        if (!(a->ndec & 255)) LOG("fs NUP: %llu decompressions of the %llu compressed files of %s so far (a file the cache gave up is decompressed again at its next open)", (unsigned long long)a->ndec, (unsigned long long)a->nz, a->what);
    }
#else
    if (e) { free(out); out = NULL; }
    else { z->buf = out; z->refs++; z->used = ++a->clock; a->held += z->size; nup_z_trim(a); }
#endif
    pthread_cond_broadcast(&a->cv); pthread_mutex_unlock(&a->lock);
    if (e) errno = e;
    return out;
}
static void nup_z_put(romfs_img *m, uint64_t zi) {
    nup_aux *a = m->aux; pthread_mutex_lock(&a->lock);
    if (a->z[zi].refs) a->z[zi].refs--;
    nup_z_trim(a); pthread_mutex_unlock(&a->lock);
}
#include "nx_image.h"   // NX archives (android/NX.md): nx_image_open_fd, IMG_ENT_NX, nx_read
