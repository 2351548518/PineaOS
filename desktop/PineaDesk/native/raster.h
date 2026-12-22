/* Fixed RGB888 scanout kernels. No runtime, camera handle or persistent
 * frame state. The caller validates input sizes and supplies a fresh output. */
#ifndef PINEA_RASTER29_H
#define PINEA_RASTER29_H
#include <stdint.h>
#include <math.h>
#include <string.h>

enum {
    STRIDE29 = 640 * 3,
    SCREEN29 = 480 * STRIDE29,
    TILE_W29 = 192,
    TILE_H29 = 144,
    MASK29 = TILE_W29 * TILE_H29,
    TILE29 = MASK29 * 3,
    PET_W35 = 140,
    PET35 = PET_W35 * TILE_H29 * 3,
    TEXT_AT36 = 259 * STRIDE29,
    TEXT36 = 101 * STRIDE29
};

/* The mask is generated once with the rest of the static interface. Use its
 * actual coverage (including the antialias fringe), never the previous frame. */
static inline void panel36(uint8_t *dst, const uint8_t *base, const uint8_t *tile, const uint8_t *mask,
                           const uint8_t *pet, const uint8_t *text) {
    size_t pos = 0;
    for (int y = 0; y < TILE_H29; y++, mask += TILE_W29) {
        const size_t row = (91 + y) * STRIDE29 + 35 * 3;
        if (tile) {
            memcpy(dst + pos, base + pos, row - pos);
            pos = row + 3 * TILE_W29;
            int opaque = mask[0] == 255 && mask[TILE_W29 - 1] == 255;
            if (opaque)
                for (int x = 1; x < TILE_W29 - 1; x++)
                    opaque &= mask[x] == 255;
            if (opaque) {
                memcpy(dst + row, tile, TILE_W29 * 3);
            } else {
                for (int x = 0; x < TILE_W29; x++) {
                    unsigned a = mask[x];
                    for (int c = 3 * x; c < 3 * x + 3; c++)
                        dst[row + c] = (tile[c] * a + base[row + c] * (255 - a) + 127) / 255;
                }
            }
            tile += 3 * TILE_W29;
        }
        /* Insert the precomposed pet on the same pass. No full-screen
         * scratch buffer and no lookup into a previous camera frame. */
        if (pet) {
            size_t left = (91 + y) * STRIDE29 + 237 * 3;
            memcpy(dst + pos, base + pos, left - pos);
            memcpy(dst + left, pet, 3 * PET_W35);
            pet += 3 * PET_W35;
            pos = left + 3 * PET_W35;
        }
    }
    if (text) {
        /* Caption rows never overlap either live tile. Skip the underlying
         * placeholder in the baseline copy, and leave the buttons intact. */
        memcpy(dst + pos, base + pos, TEXT_AT36 - pos);
        memcpy(dst + TEXT_AT36, text, TEXT36);
        pos = TEXT_AT36 + TEXT36;
    }
    memcpy(dst + pos, base + pos, SCREEN29 - pos);
}

static inline void panel35(uint8_t *dst, const uint8_t *base, const uint8_t *tile, const uint8_t *mask,
                           const uint8_t *pet) {
    panel36(dst, base, tile, mask, pet, NULL);
}

static inline void panel29(uint8_t *dst, const uint8_t *base, const uint8_t *tile,
                           const uint8_t *mask) {
    panel35(dst, base, tile, mask, NULL);
}

/* Integer half-width of each scanline of a filled odd-diameter circle. */
static inline void widths29(int *half, int r) {
    memset(half, 0, 23 * sizeof(*half));
    int x = r;
    for (int y = 0; y <= r; y++) {
        if (x * x + y * y - x >= r * r)
            x--;
        if (x < y)
            break;
        half[y] = x;
        if (half[x] < y)
            half[x] = y;
    }
}

/* Each output pixel spans 3x3 samples. Count intersections of the three
 * horizontal intervals and round each axis separately as in BOX downsampling.
 * No enlarged sprite, RGB patch, or per-row allocations. */
static inline void dot29(uint8_t *patch, const uint8_t *bg, int index, double pulse) {
    const int from[3] = {188, 220, 214}, to[3] = {8, 118, 102};
    const int x = (21 + 20 * index) * 3, y = (int)nearbyint((22 - 6 * pulse) * 3);
    const int r = (int)nearbyint((4.75 + 2.5 * pulse) * 3); /* 14..22 */
    int half[23], colors[4][3];
    widths29(half, r);
    for (int c = 0; c < 3; c++) {
        int fg = (int)nearbyint(from[c] + (to[c] - from[c]) * pulse);
        for (int n = 0; n <= 3; n++)
            colors[n][c] = (bg[c] * (3 - n) + fg * n + 1) / 3;
    }
    for (int j = (y - r) / 3; j <= (y + r) / 3; j++) {
        int h[3];
        for (int k = 0; k < 3; k++) {
            int dy = 3 * j + k - y;
            if (dy < 0)
                dy = -dy;
            h[k] = dy > r ? -1 : half[dy];
        }
        for (int i = (x - r) / 3; i <= (x + r) / 3; i++) {
            int n[3];
            for (int k = 0; k < 3; k++) {
                int l = x - h[k], u = x + h[k] + 1;
                if (l < 3 * i)
                    l = 3 * i;
                if (u > 3 * i + 3)
                    u = 3 * i + 3;
                n[k] = l < u ? u - l : 0;
            }
            for (int c = 0; c < 3; c++)
                patch[j * STRIDE29 + i * 3 + c] =
                    (colors[n[0]][c] + colors[n[1]][c] + colors[n[2]][c] + 1) / 3;
        }
    }
}

static inline void waiting29(uint8_t *dst, const uint8_t *src, double seconds) {
    memcpy(dst, src, SCREEN29);
    if (!(seconds > 0) || !isfinite(seconds))
        return;
    const uint8_t *bg = src + 390 * STRIDE29 + 320 * 3;
    uint8_t *patch = dst + 389 * STRIDE29 + 278 * 3;
    for (int j = 0; j < 40; j++) {
        uint8_t *row = patch + j * STRIDE29;
        for (int i = 0; i < 84; i++)
            memcpy(row + 3 * i, bg, 3);
    }
    const double pi = 3.14159265358979323846;
    double phase = fmod(seconds, 1.2) * (2 * pi / 1.2);
    for (int i = 0; i < 3; i++)
        dot29(patch, bg, i, pow(.5 + .5 * cos(phase - i * 2 * pi / 3), 1.45));
}
#endif
