// Synchronous view over a MaixCDK capture. No Python byte arrays or saved pixels.
#include <pybind11/pybind11.h>
#include <maix_camera.hpp>
#include <ax_sys_api.h>
#include <memory>
#include <cstring>
namespace py = pybind11;
using maix::camera::Camera;
using maix::image::Image;
using maix::image::Format;
using maix::pipeline::Frame;
namespace {
constexpr int W = 640, H = 480, N = W * H * 3;
struct Mapping {
    uint8_t *data = nullptr;
    ~Mapping() {
        if (data)
            AX_SYS_Munmap(data, N);
    }
};
struct View {
    std::unique_ptr<Frame> frame;
    Mapping region;
    std::unique_ptr<Image> image;
};
py::object read_frame(Camera &cam, bool verify) {
    auto v = std::make_unique<View>();
    v->frame.reset(cam.pop(250));
    if (!v->frame)
        return py::none();
    auto &f = *v->frame;
    const auto addr = f.physical_address(0);
    const auto block = AX_POOL_PhysAddr2Handle(addr);
    if (!addr || !block || AX_POOL_Handle2PhysAddr(block) != addr ||
        AX_POOL_Handle2BlkSize(block) < N || f.width() != W || f.height() != H || f.stride(0) != W)
        throw std::runtime_error("geometry");
    auto *src = static_cast<uint8_t *>(AX_SYS_MmapCache(addr, N));
    if (!src || src == reinterpret_cast<uint8_t *>(-1))
        throw std::runtime_error("mapping");
    v->region.data = src;
    if (AX_SYS_MinvalidateCache(addr, src, N))
        throw std::runtime_error("cache");
    if (verify) {
        std::unique_ptr<Image> ref(f.to_image());
        if (!ref || ref->width() != W || ref->height() != H || ref->format() != Format::FMT_RGB888 ||
            ref->data_size() != N)
            throw std::runtime_error("format");
        if (std::memcmp(ref->data(), src, N) != 0)
            throw std::runtime_error("pixels");
    }
    v->image = std::make_unique<Image>(W, H, Format::FMT_RGB888, src, N, false);
    if (v->image->data() != src)
        throw std::runtime_error("copy");
    auto *image = v->image.get();
    py::capsule parent(v.get(), [](void *p) { delete static_cast<View *>(p); });
    v.release();
    return py::cast(image, py::return_value_policy::reference_internal, parent);
}
} // namespace
PYBIND11_MODULE(_ambient_frame, m) {
    m.def("read", &read_frame);
}
