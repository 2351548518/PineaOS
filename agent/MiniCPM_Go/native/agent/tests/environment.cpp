// Default: /tmp fixtures only. --live: read-only verification of the reference
// board's 52 launcher entries; never print the registry, prompt, or sensor data.
#include "../context/environment.hpp"
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>

namespace fs = std::filesystem;
using board_env::Names;
using board_env::Snapshot;
using std::string;

#define REQUIRE(condition) do { if (!(condition)) throw std::runtime_error( \
    "environment assertion at line " + std::to_string(__LINE__)); } while (false)

struct Registry {
    fs::path dir, root, info;
    Registry() {
        char tmp[] = "/tmp/minicpm-env70-XXXXXX";
        REQUIRE(mkdtemp(tmp));
        dir = tmp;
        root = dir / "apps";
        info = root / "app.info";
    }
    ~Registry() {
        std::error_code ec;
        fs::remove_all(dir, ec);
    }
    static void put(const fs::path &file, const string &text = "fixture") {
        fs::create_directories(file.parent_path());
        std::ofstream out(file, std::ios::binary | std::ios::trunc);
        out << text;
        out.close();
        REQUIRE(out.good());
    }
    Snapshot read() const {
        return Snapshot::read(root.c_str());
    }
};

static bool has(const string &x, const string &term) {
    return x.find(term) != string::npos;
}
static void unavailable(const Snapshot &s) {
    REQUIRE(!s.available && s.apps.empty() && !s.extra && s.browseCandidates().empty());
    REQUIRE(!has(s.facts(true), "\nsettings="));
    REQUIRE(has(s.facts(true), board_catalog::hardware()));
}

static void unavailableRegistry() {
    Registry r;
    unavailable(r.read());
    r.put(r.root / "settings/main.py");
    unavailable(r.read());
    r.put(r.info, "[settings]\nexec=../not-a-launcher\n");
    unavailable(r.read());
    r.put(r.info, "[missing]\nexec=missing\n");
    unavailable(r.read());
    r.put(r.info, "");
    unavailable(r.read());
    r.put(r.info, "[settings]\n" + string(1, '\0'));
    unavailable(r.read());
    r.put(r.info, "[settings]\n#" + string(262144, 'x'));
    unavailable(r.read());
    fs::remove(r.info);
    REQUIRE(mkfifo(r.info.c_str(), 0600) == 0);
    unavailable(r.read());
    fs::remove(r.info);
    r.put(r.dir / "outside", "[settings]\n");
    fs::create_symlink(r.dir / "outside", r.info);
    unavailable(r.read());
    fs::remove(r.info);
    r.put(r.info, "[settings]\n");
    fs::create_directory_symlink(r.root, r.dir / "alias");
    unavailable(Snapshot::read((r.dir / "alias").c_str()));
}

static void parserAndProjection() {
    Registry r;
    for (auto id : {"settings", "speech", "camera", "local_chat", "foreign_app-7", "-invalid",
                    "pinea_desk", "basic", "launcher", "Launcher", "BASIC", "Pinea_Desk", "中文"})
        r.put(r.root / id / "main.py");
    r.put(r.root / "benchmark/benchmark");
    r.put(r.root / "ocr/main.sh");
    r.put(r.dir / "escape/main.py");
    fs::create_directory_symlink(r.dir / "escape", r.root / "mouse");
    fs::create_directories(r.root / "photos");
    fs::create_symlink(r.dir / "escape/main.py", r.root / "photos/main.py");
    fs::create_directories(r.root / "classifier/main.py");
    r.put(r.info, "\xef\xbb\xbf[settings]\t; comment\r\n ExEc \t= main.py \r\n"
                  "name[zh]=INJECT_NAME\nname=INJECT_ALIAS\ndescription=INJECT_RULE\n"
                  "[camera]\nexec=../escape/main.py\n[camera]\nexec=main.py\n"
                  "[speech]tail\n[local_chat\n[missing]\n[mouse]\n[photos]\n[classifier]\n"
                  "[foreign_app-7]\nname[zh]=INJECT_EXTRA\n[foreign_app-7]\n"
                  "[../escape]\n[-invalid]\n[中文]\n[launcher]\n[Launcher]\n[basic]\n[BASIC]\n"
                  "[pinea_desk]\n[Pinea_Desk]\n[benchmark] # id fallback\n[ocr]\nexec=main.sh");
    auto s = r.read();
    REQUIRE(s.available && s.apps.size() == 3 && s.extra == 1);
    REQUIRE(s.apps.count("settings") && s.apps.count("benchmark") && s.apps.count("ocr"));
    REQUIRE(s.apps.at("settings") == board_env::packageName("settings"));
    const auto eligible = s.browseCandidates();
    REQUIRE(eligible.size() == 2 && eligible.count("settings") && eligible.count("benchmark"));
    const auto full = s.facts(true);
    const Names scope = {
        {"settings", "INJECT_FOCUS"}, {"camera", "missing"}, {"foreign_app-7", "extra"}};
    const auto brief = s.facts(false, scope);
    for (const auto *text : {&full, &brief}) {
        REQUIRE(!has(*text, "INJECT") && !has(*text, "foreign_app-7") && !has(*text, "../escape"));
        REQUIRE(has(*text, "\nsettings=") && !has(*text, "\ncamera="));
    }
    REQUIRE(has(full, "\nbenchmark=") && has(full, "\nocr="));
    REQUIRE(!has(brief, "\nbenchmark=") && !has(brief, "\nocr="));
    REQUIRE(!has(s.facts(false), "\nsettings="));
}

static void changedBetweenTurns() {
    Registry r;
    r.put(r.info, "[settings]\n[speech]\n");
    r.put(r.root / "settings/main.py");
    const auto before = r.read();
    REQUIRE(before.apps.size() == 1 && before.apps.count("settings"));
    fs::remove(r.root / "settings/main.py");
    r.put(r.root / "speech/main.sh");
    const auto after = r.read();
    REQUIRE(after.apps.size() == 1 && after.apps.count("speech"));
    REQUIRE(before.browseCandidates().count("settings") && !after.browseCandidates().count("settings"));
    r.put(r.info, "[new_tool]\n");
    r.put(r.root / "new_tool/new_tool");
    const auto unknown = r.read();
    REQUIRE(unknown.available && unknown.extra == 1 && unknown.apps.empty());
    REQUIRE(unknown.browseCandidates().empty() && !has(unknown.facts(true), "new_tool"));
    fs::remove(r.info);
    unavailable(r.read());
}

static void complete(const Snapshot &s) {
    REQUIRE(s.available && s.apps.size() == 52 && s.extra == 0 && s.apps.count("minicpm_go"));
    REQUIRE(board_env::titles().size() == 51 && std::size(board_env::targets) == 51);
    const auto full = s.facts(true);
    REQUIRE(has(full, board_catalog::hardware()));
    for (const auto &[id, name] : s.apps) {
        REQUIRE(id == "minicpm_go" || board_env::titles().count(id));
        REQUIRE(!name.empty() && name == board_env::packageName(id));
        REQUIRE(!board_catalog::purpose(id).empty() && has(full, board_catalog::purpose(id)));
        REQUIRE(has(full, "\n" + id + "=" + board_env::label(id)));
    }
    Names expected;
    for (auto id : {"settings", "benchmark", "local_chat", "image_generation", "local_vlm", "speech",
                    "map_ocr_cam2", "map_vision_cam2", "map_omni_cam2", "map_voxcpm_cam2"})
        expected.emplace(id, board_env::titles().at(id));
    REQUIRE(s.browseCandidates() == expected);
}

static void installedSet() {
    Registry r;
    string entries;
    for (const auto &item : board_catalog::detail::ports) {
        if (item.id == "go_desktop" || item.id == "go_pet" || item.id == "pinea_desk")
            continue;
        const string id(item.id);
        entries += "[" + id + "]\nexec=" + id + "\n";
        r.put(r.root / id / id);
    }
    r.put(r.info, entries);
    complete(r.read());
}

int main(int argc, char **argv) try {
    if (argc == 2 && string(argv[1]) == "--live") {
        const auto &s = board_env::current();
        std::cout << "known=" << s.apps.size() << " extra=" << s.extra
                  << " registry_only=" << s.registryOnly.size()
                  << " candidates=" << s.browseCandidates().size()
                  << " full_bytes=" << s.facts(true).size()
                  << " compact_bytes=" << s.facts(false).size() << std::endl;
        complete(s);
        return 0;
    }
    if (argc != 1)
        return 64;
    unavailableRegistry();
    parserAndProjection();
    changedBetweenTurns();
    installedSet();
    std::cout << "environment fixtures ok\n";
    return 0;
} catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
}
