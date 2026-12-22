#include "../native/pineadesk.hpp"
#include <charconv>
#include <cstring>

static int descriptor(const char *arg) {
    int value = -1;
    const char *end = arg + std::strlen(arg);
    const auto parsed = std::from_chars(arg, end, value);
    return parsed.ec == std::errc{} && parsed.ptr == end ? value : -1;
}

int main(int argc, char **argv) {
    if (argc != 3)
        return 2;
    const int frame = descriptor(argv[1]), socket = descriptor(argv[2]);
    if (frame < 0 || socket < 0 || frame == socket)
        return 2;
    try {
        pineadesk::Client client(frame, socket);
        for (std::size_t channel = 0; channel < 3; ++channel) {
            auto *rgb = client.pixels();
            std::memset(rgb, 0, pineadesk::Client::rgb_bytes);
            for (std::size_t i = channel; i < pineadesk::Client::rgb_bytes; i += 3)
                rgb[i] = 255;
            client.show_rgb();
            const auto pos = client.touch();
            if (pos.x != 123 || pos.y != 234 || pos.down)
                return 3;
        }
        client.finish();
    } catch (const pineadesk::Stopped &) {
        return 0;
    } catch (const std::exception &) {
        return 4;
    }
    return 0;
}
