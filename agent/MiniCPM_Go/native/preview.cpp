// Shared preview slot. 2x2 box filter, optional horizontal reflection for a mirror.
#include <cstdint>
#include <cstddef>
#if defined(__ARM_NEON)
#include <arm_neon.h>
#endif

extern "C" int go_preview(const uint8_t *src, size_t size, uint8_t *dst, size_t capacity, int mirror) {
    constexpr size_t row = 640 * 3;
    if (!src || !dst || size != 480 * row || capacity != 240 * row / 2)
        return -1;
    for (int y = 0; y < 240; y++, src += 2 * row, dst += row / 2) {
#if defined(__ARM_NEON)
        for (int x = 0; x < 320; x += 8) {
            auto a = vld3q_u8(src + 6 * x), b = vld3q_u8(src + row + 6 * x);
            uint8x8x3_t out;
            for (int k = 0; k < 3; k++) {
                auto sum = vpadalq_u8(vpaddlq_u8(a.val[k]), b.val[k]);
                auto px = vrshrn_n_u16(sum, 2);
                out.val[k] = mirror ? vrev64_u8(px) : px;
            }
            vst3_u8(dst + 3 * (mirror ? 312 - x : x), out);
        }
#else
        for (int x = 0; x < 320; x++)
            for (int k = 0; k < 3; k++) {
                auto p = src + x * 6 + k;
                dst[3 * (mirror ? 319 - x : x) + k] = (p[0] + p[3] + p[row] + p[row + 3] + 2) / 4;
            }
#endif
    }
    return 0;
}
