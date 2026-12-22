/* Standalone test adapter. Not linked into the desktop executable. */
#include "../native/raster.h"
#if defined(_WIN32)
#define EXPORT29 __declspec(dllexport)
#else
#define EXPORT29 __attribute__((visibility("default")))
#endif

EXPORT29 void test_panel29(uint8_t *dst, const uint8_t *base, const uint8_t *tile,
                           const uint8_t *mask) {
    panel29(dst, base, tile, mask);
}
EXPORT29 void test_waiting29(uint8_t *dst, const uint8_t *src, double seconds) {
    waiting29(dst, src, seconds);
}
EXPORT29 void test_panel35(uint8_t *dst, const uint8_t *base, const uint8_t *tile, const uint8_t *mask,
                           const uint8_t *pet) {
    panel35(dst, base, tile, mask, pet);
}
EXPORT29 void test_panel36(uint8_t *dst, const uint8_t *base, const uint8_t *tile, const uint8_t *mask,
                           const uint8_t *pet, const uint8_t *text) {
    panel36(dst, base, tile, mask, pet, text);
}
