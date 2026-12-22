// Build separately for a fresh, private tmpfs in a mount namespace.
// No D-Bus connection or radio hardware is used.
#define main bt_production_entry
#include "bt.cpp"
#undef main
#include <cassert>
int main() {
    if (access("/run/pinea-bt/fixture-only", F_OK) || !access("/run/pinea-bt/control", F_OK))
        return 2;
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    assert(fd >= 0);
    sockaddr_un sa{};
    sa.sun_family = AF_UNIX;
    strcpy(sa.sun_path, "/run/pinea-bt/control");
    assert(!bind(fd, (sockaddr *)&sa, sizeof sa) && !listen(fd, 8));
    requested = now();
    visible_end = now() + 120000;
    power = true;
    visible = true;
    owner = ":1.100";
    auto &d = devices["00:00:00:00:00:01"];
    d.addr = "00:00:00:00:00:01";
    d.path = "/test";
    d.kind = "phone";
    d.label = "演示手机";
    d.paired = d.connected = true;
    GVariantBuilder options;
    g_variant_builder_init(&options, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add(&options, "{sv}", "device", g_variant_new_object_path(d.path.c_str()));
    auto args = g_variant_ref_sink(
        g_variant_new("(@ay@a{sv})", g_variant_new_fixed_array(G_VARIANT_TYPE_BYTE, "我", 3, 1),
                      g_variant_builder_end(&options)));
    invoke(nullptr, owner.c_str(), RX, CHR, "WriteValue", args, nullptr, nullptr);
    g_variant_unref(args);
    assert(prompt.type == "message" && prompt.desc == "我" && clip_id.empty());
    // Simulate the Settings panel selecting copy. The actual tap also has a Rust test.
    command("accept " + prompt.id + " copy");
    assert(received_count == 1 && !clip_id.empty());
    g_unix_fd_add(fd, G_IO_IN, serve, nullptr);
    g_main_loop_run(g_main_loop_new(nullptr, FALSE));
    return 0;
}
