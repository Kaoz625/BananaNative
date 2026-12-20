// Android save commit helpers. Compare actual bytes even when size and timestamps match.
#pragma once

static int xattrs_same(const char *x, const char *y) {
    char nx[1024], ny[1024]; ssize_t a = llistxattr(x, nx, sizeof nx), b = llistxattr(y, ny, sizeof ny);
    if (a < 0 || b < 0) return 0;
    if (a != b || memcmp(nx, ny, (size_t)a)) return 0;
    for (ssize_t o = 0; o < a; o += (ssize_t)strlen(nx + o) + 1) {
        char vx[1024], vy[1024]; ssize_t k = lgetxattr(x, nx + o, vx, sizeof vx), l = lgetxattr(y, nx + o, vy, sizeof vy);
        if (k < 0 || k != l || (k > 0 && memcmp(vx, vy, (size_t)k))) return 0;
    }
    return 1;
}
static int content_same(const char *x, const char *y) {
    enum { N = 65536 };
    int fx = open(x, O_RDONLY | O_CLOEXEC | O_NOFOLLOW), fy = open(y, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    uint8_t *bx = malloc(N), *by = malloc(N);
    int same = fx >= 0 && fy >= 0 && bx && by;
    while (same) {
        ssize_t k = read(fx, bx, N), l = read(fy, by, N);
        if (k < 0 || l < 0 || k != l || memcmp(bx, by, (size_t)k)) same = 0;
        else if (!k) break;
    }
    if (fx >= 0) close(fx);
    if (fy >= 0) close(fy);
    free(bx); free(by);
    return same;
}
static int save_same(const char *x, const struct stat *sx, const char *y, const struct stat *sy) {
    return sx->st_size == sy->st_size && (sx->st_mode & 07777) == (sy->st_mode & 07777)
        && xattrs_same(x, y) && content_same(x, y);
}
