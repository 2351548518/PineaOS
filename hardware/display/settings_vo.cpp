// A foreground-only MaixCAM2 VO backend for selected UI-only applications.
// Implements just the public display subset used by the verified SDK build.
// No sensor devices, ioctl, physical buffers, or file-backed frame storage.
#include "pineadesk.hpp"
#include "ax_ivps_api.h"
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <stdexcept>
#include <vector>
#ifdef PINEA_SURFACE_TRACE
#include <cstdio>
#endif

namespace {
int env_fd(const char *key) {
    char *end = nullptr;
    const char *value = std::getenv(key);
    if (!value || !*value)
        throw std::runtime_error("missing channel");
    long n = std::strtol(value, &end, 10);
    if (*end || n < 3 || n > 65535)
        throw std::runtime_error("invalid channel");
    return static_cast<int>(n);
}
pineadesk::Client &screen() {
    static pineadesk::Client client(env_fd("PINEA_RGB_FD"), env_fd("PINEA_LINK_FD"));
    return client;
}
constexpr int width = 640, height = 480;
int bytes(AX_IMG_FORMAT_E fmt) {
    switch (fmt) {
        case AX_FORMAT_BGR888:
        case AX_FORMAT_RGB888:
            return 3;
        case AX_FORMAT_ABGR8888:
        case AX_FORMAT_ARGB8888:
            return 4;
        default:
            return 0;
    }
}
int length(int w, int h, AX_IMG_FORMAT_E fmt) {
    if (w == width && h == height &&
        (fmt == AX_FORMAT_YUV420_SEMIPLANAR_VU || fmt == AX_FORMAT_YUV420_SEMIPLANAR))
        return w * h * 3 / 2;
    return (w == width && h == height) ? w * h * bytes(fmt) : 0;
}
// Limited-range BT.601. Chroma is shared between each 2x2 pixel block.
inline std::uint8_t normalized(int n) {
    n = (n + 128) >> 8;
    return n > 255 ? 255 : (n < 0 ? 0 : n);
}
void yuv420(const std::uint8_t *y, std::uint8_t *rgb, bool vu) {
    auto *chroma = y + width * height;
    for (int row = 0; row < height; row += 2) {
        for (int col = 0; col < width; col += 2, chroma += 2) {
            const int u = chroma[vu] - 128, v = chroma[!vu] - 128;
            const int red = 409 * v, green = -100 * u - 208 * v, blue = 516 * u;
            const int pos = row * width + col;
            for (int i : {pos, pos + 1, pos + width, pos + width + 1}) {
                const int luma = 298 * (int(y[i]) - 16);
                rgb[3 * i] = normalized(luma + red);
                rgb[3 * i + 1] = normalized(luma + green);
                rgb[3 * i + 2] = normalized(luma + blue);
            }
        }
    }
}
std::mutex output;
static char owned;
// Photos creates a separate BGRA UI layer. Retain both planes only after
// the first overlay arrives. One-layer clients write into the memfd directly.
std::vector<std::uint8_t> background, overlay;
void compose(std::uint8_t *rgb) {
    const auto *src = overlay.data();
    const auto *base = background.data();
    for (int i = 0; i < width * height; i++, src += 4, base += 3, rgb += 3) {
        unsigned alpha = src[3];
        if (!alpha)
            std::memcpy(rgb, base, 3);
        else if (alpha == 255) {
            rgb[0] = src[2];
            rgb[1] = src[1];
            rgb[2] = src[0];
        } else
            for (int c = 0; c < 3; c++)
                rgb[c] = (src[2 - c] * alpha + base[c] * (255 - alpha) + 127) / 255;
    }
}
} // namespace

// The application calls the platform pool API before constructing its
// display. Its video Frames now use process-local memory exclusively.
extern "C" {
AX_S32 AX_SYS_Init() {
    return 0;
}
AX_S32 AX_SYS_Deinit() {
    return 0;
}
AX_S32 AX_SYS_MinvalidateCache(AX_U64, AX_VOID *, AX_U32) {
    return 0;
}
AX_S32 AX_POOL_Init() {
    return 0;
}
AX_S32 AX_POOL_Exit() {
    return 0;
}
AX_S32 AX_POOL_SetConfig(const AX_POOL_FLOORPLAN_T *) {
    return 0;
}
AX_S32 AX_POOL_GetConfig(AX_POOL_FLOORPLAN_T *) {
    return 0;
}
AX_POOL AX_POOL_CreatePool(AX_POOL_CONFIG_T *) {
    return 1;
}
AX_S32 AX_POOL_DestroyPool(AX_POOL) {
    return 0;
}
AX_S32 AX_IVPS_CropResizeTdp(const AX_VIDEO_FRAME_T *src, AX_VIDEO_FRAME_T *dst,
                             const AX_IVPS_CROP_RESIZE_ATTR_T *) {
    // Settings only presents a full-frame UI. Do not approximate other sizes.
    if (!src || !dst || src->enImgFormat != dst->enImgFormat || !src->u64VirAddr[0] ||
        !dst->u64VirAddr[0])
        return -1;
    const int n = length(src->u32Width, src->u32Height, src->enImgFormat);
    if (n <= 0 || n != length(dst->u32Width, dst->u32Height, dst->enImgFormat) ||
        src->u32FrameSize != static_cast<unsigned>(n) || dst->u32FrameSize != static_cast<unsigned>(n))
        return -1;
    std::memmove(reinterpret_cast<void *>(dst->u64VirAddr[0]),
                 reinterpret_cast<void *>(src->u64VirAddr[0]), n);
    return 0;
}
}

namespace maix::middleware::maixcam2 {
struct ax_vo_param_t;
struct ax_vo_channel_param_t;
// ax_middleware.hpp, Frame public ABI on aarch64. The input Image remains
// valid throughout push. A zero-length destination gets a private allocation.
class Frame {
  public:
    void *data;
    std::uint64_t phy;
    int len, w, h;
    AX_IMG_FORMAT_E fmt;
    void *frame, *owner;
    Frame(int, int, int, void *, int, AX_IMG_FORMAT_E);
    Frame(int, int, void *, int, AX_IMG_FORMAT_E);
    ~Frame();
    int get_video_frame(AX_VIDEO_FRAME_T *);
    int set_video_frame(AX_VIDEO_FRAME_T *);
};
static_assert(sizeof(Frame) == 48);
Frame::Frame(int, int x, int y, void *in, int n, AX_IMG_FORMAT_E type)
    : data(in), phy(0), len(length(x, y, type)), w(x), h(y), fmt(type), frame(nullptr), owner(nullptr) {
#ifdef PINEA_SURFACE_TRACE
    static int traces = 0;
    if (++traces < 10)
        std::fprintf(stderr, "Display format %d size %dx%d len %d expected %d\n", type, x, y, n, len);
#endif
    if (len <= 0 || (in && n != len))
        throw std::runtime_error("unsupported Settings framebuffer");
    if (!in) {
        data = std::calloc(len, 1);
        if (!data)
            throw std::bad_alloc();
        owner = &owned;
    }
}
Frame::Frame(int x, int y, void *in, int n, AX_IMG_FORMAT_E type) : Frame(0, x, y, in, n, type) {}
Frame::~Frame() {
    if (owner == &owned)
        std::free(data);
}
int Frame::get_video_frame(AX_VIDEO_FRAME_T *out) {
    if (!out || !data || len <= 0)
        return -1;
    *out = {};
    out->u32Width = w;
    out->u32Height = h;
    out->enImgFormat = fmt;
    out->u32PicStride[0] = w;
    out->u32FrameSize = len;
    out->u64VirAddr[0] = reinterpret_cast<std::uintptr_t>(data);
    return 0;
}
int Frame::set_video_frame(AX_VIDEO_FRAME_T *) {
    return -1;
}

class VO {
    int layer, channel;
    bool active;

  public:
    VO();
    ~VO();
    int init(ax_vo_param_t *);
    void deinit();
    int get_unused_channel(int);
    int add_channel(int, int, ax_vo_channel_param_t *);
    int del_channel(int, int);
    int push(int, int, Frame *);
};
VO::VO() : layer(0), channel(0), active(false) {}
VO::~VO() {
    deinit();
}
int VO::init(ax_vo_param_t *) {
    try {
        screen();
        active = true;
        return 0;
    } catch (...) {
        return -1;
    }
}
void VO::deinit() {
    active = false;
}
int VO::get_unused_channel(int l) {
    return active && (l == 0 || l == 1) ? 0 : -1;
}
int VO::add_channel(int l, int c, ax_vo_channel_param_t *) {
    layer = l;
    channel = c;
    return active && (l == 0 || l == 1) && c == 0 ? 0 : -1;
}
int VO::del_channel(int l, int c) {
    if (l == 1 && c == 0) {
        std::lock_guard<std::mutex> lock(output);
        overlay.clear();
        background.clear();
    }
    return 0;
}
int VO::push(int l, int c, Frame *f) {
#ifdef PINEA_SURFACE_TRACE
    static int pushed = 0;
    if (++pushed < 6)
        std::fprintf(stderr, "Display submit %d %d\n", l, c);
#endif
    if (!active || !f || !f->data || l != layer || c != channel || (l != 0 && l != 1) || c ||
        f->len <= 0 || f->len != length(f->w, f->h, f->fmt))
        return -1;
    try {
        std::lock_guard<std::mutex> lock(output);
        auto &ui = screen();
        auto *pixels = ui.pixels();
        auto *dst = overlay.empty() ? pixels : background.data();
        const auto *src = static_cast<const std::uint8_t *>(f->data);
        if (l == 1) {
            if (f->fmt != AX_FORMAT_ARGB8888)
                return -1;
            if (overlay.empty())
                background.assign(pixels, pixels + width * height * 3);
            overlay.assign(src, src + f->len);
        }
        // Maix's get_ax_fmt_from_maix maps RGB888 to AX_FORMAT_BGR888.
        else if (f->fmt == AX_FORMAT_BGR888)
            std::memcpy(dst, src, width * height * 3);
        else if (f->fmt == AX_FORMAT_YUV420_SEMIPLANAR_VU || f->fmt == AX_FORMAT_YUV420_SEMIPLANAR)
            yuv420(src, dst, f->fmt == AX_FORMAT_YUV420_SEMIPLANAR_VU);
        else {
            const int step = bytes(f->fmt);
            const int red = f->fmt == AX_FORMAT_ABGR8888 ? 0 : 2;
            for (int i = 0; i < width * height; i++, src += step, dst += 3) {
                dst[0] = src[red];
                dst[1] = src[1];
                dst[2] = src[2 - red];
            }
        }
        if (!overlay.empty())
            compose(pixels);
        ui.show_rgb();
        return 0;
    } catch (...) {
        return -1;
    }
}
} // namespace maix::middleware::maixcam2

#ifdef PINEA_SURFACE_TEST
int main() {
    using namespace maix::middleware::maixcam2;
    VO display;
    if (display.init(nullptr) || display.add_channel(0, 0, nullptr))
        return 1;
    for (auto fmt : {AX_FORMAT_BGR888, AX_FORMAT_RGB888, AX_FORMAT_ABGR8888, AX_FORMAT_ARGB8888}) {
        Frame src(1, 640, 480, nullptr, 0, fmt), dst(1, 640, 480, nullptr, 0, fmt);
        auto *a = static_cast<unsigned char *>(src.data);
        for (int i = 0; i < src.len; i += bytes(fmt)) {
            a[i] = 1;
            a[i + 1] = 2;
            a[i + 2] = 3;
        }
        AX_VIDEO_FRAME_T x{}, y{};
        if (src.get_video_frame(&x) || dst.get_video_frame(&y) ||
            AX_IVPS_CropResizeTdp(&x, &y, nullptr) || display.push(0, 0, &dst))
            return 2;
    }
    // Both chroma orders must produce the same red with BT.601 coefficients.
    for (auto fmt : {AX_FORMAT_YUV420_SEMIPLANAR, AX_FORMAT_YUV420_SEMIPLANAR_VU}) {
        Frame src(1, 640, 480, nullptr, 0, fmt);
        auto *y = static_cast<unsigned char *>(src.data);
        std::memset(y, 82, width * height);
        const int vu = fmt == AX_FORMAT_YUV420_SEMIPLANAR_VU;
        for (int i = width * height; i < src.len; i += 2) {
            y[i + vu] = 90;
            y[i + 1 - vu] = 240;
        }
        if (display.push(0, 0, &src))
            return 3;
    }
    VO osd;
    if (osd.init(nullptr) || osd.add_channel(1, 0, nullptr))
        return 4;
    Frame labels(640, 480, nullptr, 0, AX_FORMAT_ARGB8888);
    auto *layer = static_cast<unsigned char *>(labels.data);
    for (int alpha : {255, 128, 0}) {
        for (int i = 0; i < labels.len; i += 4) {
            layer[i] = 255;
            layer[i + 3] = alpha;
        }
        if (osd.push(1, 0, &labels))
            return 5;
    }
    screen().finish();
    return 0;
}
#endif
