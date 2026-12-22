// Explicit synthetic MAP test, no camera or microphone.
#include "../native/agent/models/media/reason.hpp"
#include "../native/agent/models/media/o5.hpp"
#include <fstream>
#include <iostream>
#include <unistd.h>
#include <csignal>
#include <chrono>
int main(int argc, char **argv) {
    if (!geteuid() || argc != 3)
        return 2;
    std::string op = argv[1], name = argv[2];
    if (name != "red7" && name != "blue2")
        return 2;
    const std::string dir = "/run/minicpm-native48-tests/";
    std::signal(SIGPIPE, SIG_IGN);
    try {
        auto read = [](const std::string &path) {
            std::ifstream f(path, std::ios::binary);
            if (!f)
                throw std::runtime_error("unavailable");
            return std::string(std::istreambuf_iterator<char>(f), {});
        };
        std::string key;
        std::ifstream("map.key") >> key;
        auto jpeg = read(dir + name + ".jpg");
        const auto t = std::chrono::steady_clock::now();
        std::string result;
        if (op == "V")
            result = goflow::vision(key, jpeg, "画面中白色数字是什么？只返回一位阿拉伯数字。");
        else if (op == "O5")
            result = goflow::listen(key, read(dir + "media49/digit.pcm"), jpeg,
                                    "听用户的问题，看给出的图片。用简洁中文回答，只说图中一个数字。");
        else
            return 2;
        std::cout << op << " " << name << " " << result.substr(0, 96) << " "
                  << std::chrono::duration_cast<std::chrono::milliseconds>(
                         std::chrono::steady_clock::now() - t)
                         .count()
                  << "ms\n";
    } catch (const std::exception &e) {
        std::cerr << op << " " << e.what() << "\n";
        return 1;
    }
}
