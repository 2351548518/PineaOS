// Pinea CAM Bluetooth manager. BlueZ owns adapter state, keys and bonding.
// No remote command execution, input recording, peer database or file sharing.
#include <gio/gio.h>
#include <glib-unix.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <algorithm>
#include <cstring>
#include <sstream>
#include <string>
#include <map>
#include <vector>
#include <memory>
#include <cstdlib>
using namespace std;
static constexpr auto BLUE = "org.bluez", AD = "/org/bluez/hci0", AD1 = "org.bluez.Adapter1",
                      DEV = "org.bluez.Device1", PROP = "org.freedesktop.DBus.Properties",
                      ROOT = "/org/pinea", AGENT = "/org/pinea/agent", GATT = "/org/pinea/gatt",
                      SERVICE = "/org/pinea/gatt/service0", RX = "/org/pinea/gatt/service0/char0",
                      TX = "/org/pinea/gatt/service0/char1", ADV = "/org/pinea/adv",
                      SVC = "org.bluez.GattService1", CHR = "org.bluez.GattCharacteristic1",
                      ADVT = "org.bluez.LEAdvertisement1", OBJ = "org.freedesktop.DBus.ObjectManager";
static const char *UUID[] = {"6e400001-b5a3-f393-e0a9-e50e24dcca9e",
                             "6e400002-b5a3-f393-e0a9-e50e24dcca9e",
                             "6e400003-b5a3-f393-e0a9-e50e24dcca9e"};
static string clean(const char *s, size_t n = 42) {
    string v;
    while (s && *s && n--) {
        auto ch = g_utf8_get_char_validated(s, -1);
        if (ch == (gunichar)-1 || ch == (gunichar)-2)
            break;
        auto p = g_utf8_next_char(s);
        if (g_unichar_iscntrl(ch))
            v += ' ';
        else
            v.append(s, p - s);
        s = p;
    }
    return v;
}
static gint64 now() {
    return g_get_monotonic_time() / 1000;
}
static GDBusConnection *bus;
static string owner, info = "就绪", output, want, connecting;
static gint64 connect_end, deadline, scan_end, last_rx, visible_end, requested, refresh_time;
static bool power, discovering, visible, agent, scanning, notifying, advertising, gatt, bluealsa;
static unsigned counter = 0, received_count = 0;
static string audio_dir = "/run/pinea-bt";
struct Device {
    string addr, path, label, kind;
    bool paired, connected, trust;
    int rssi;
};
static map<string, Device> devices;
static Device *by_path(const string &path) {
    for (auto &p : devices)
        if (p.second.path == path)
            return &p.second;
    return nullptr;
}
struct Prompt {
    string id, device, desc, type;
    GDBusMethodInvocation *reply = nullptr;
    gint64 expires = 0;
} prompt;
static void reject(GDBusMethodInvocation *inv) {
    if (inv)
        g_dbus_method_invocation_return_dbus_error(inv, "org.bluez.Error.Rejected", "Declined");
}
static void ok(GDBusMethodInvocation *inv) {
    if (inv)
        g_dbus_method_invocation_return_value(inv, nullptr);
}
static void cancel_prompt() {
    if (prompt.reply)
        reject(prompt.reply);
    prompt = Prompt{};
}
static string ustr(GVariant *v, const char *field) {
    const char *p = nullptr;
    return g_variant_lookup(v, field, "&s", &p) ? p : "";
}
static bool yes(GVariant *v, const char *field) {
    gboolean b = FALSE;
    return g_variant_lookup(v, field, "b", &b) && b;
}
static bool address(const string &s) {
    if (s.size() != 17)
        return false;
    for (int i = 0; i < 17; i++)
        if ((i % 3 == 2) ? s[i] != ':' : !g_ascii_isxdigit(s[i]))
            return false;
    return true;
}
static GVariant *empty() {
    return g_variant_new_array(G_VARIANT_TYPE("{sv}"), nullptr, 0);
}
static void call(const string &path, const char *iface, const char *method, GVariant *args,
                 string tag = "", int timeout = 8000);
static void prop(const string &path, const char *iface, const char *key, GVariant *v, string tag = "") {
    call(path, PROP, "Set", g_variant_new("(ssv)", iface, key, v), tag);
}
static bool route(const string &addr) {
    const string base = audio_dir + "/route.conf";
    if (addr.empty()) {
        unlink(base.c_str());
        output.clear();
        return true;
    }
    if (!address(addr) || !bluealsa)
        return false;
    // The speaker configuration is untouched. An optional override in /run
    // applies to newly opened playback streams and disappears on disconnect.
    auto temp = base + ".new";
    int fd = open(temp.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0644);
    if (fd < 0)
        return false;
    string config = "route_0_1_-1.slave.!pcm { type bluealsa device \"" + addr +
                    "\" profile \"a2dp\" service \"org.bluealsa\" delay 20000 }\n";
    bool good = write(fd, config.data(), config.size()) == (ssize_t)config.size();
    close(fd);
    if (!good || rename(temp.c_str(), base.c_str())) {
        unlink(temp.c_str());
        return false;
    }
    output = addr;
    return true;
}
static void refresh(GVariant *objects) {
    map<string, Device> next;
    GVariantIter i;
    g_variant_iter_init(&i, objects);
    const char *path;
    GVariant *ifs;
    bool found = false;
    while (g_variant_iter_next(&i, "{&o@a{sa{sv}}}", &path, &ifs)) {
        bool adapter = !strcmp(path, AD);
        GVariant *v = g_variant_lookup_value(ifs, adapter ? AD1 : DEV, G_VARIANT_TYPE("a{sv}"));
        if (v && adapter) {
            power = yes(v, "Powered");
            discovering = yes(v, "Discovering");
            visible = yes(v, "Discoverable");
            found = true;
        } else if (v && g_str_has_prefix(path, "/org/bluez/hci0/dev_")) {
            auto addr = ustr(v, "Address"), icon = ustr(v, "Icon"), name = ustr(v, "Alias");
            guint16 look = 0;
            gint16 strength = 0;
            g_variant_lookup(v, "Appearance", "q", &look);
            g_variant_lookup(v, "RSSI", "n", &strength);
            string kind = "other";
            if (icon == "input-mouse" || look == 962)
                kind = "mouse";
            if (icon == "input-keyboard" || look == 961)
                kind = "keyboard";
            if (icon.find("audio") != string::npos)
                kind = "audio";
            if (icon == "phone")
                kind = "phone";
            if (icon == "computer")
                kind = "computer";
            GVariant *uuids = g_variant_lookup_value(v, "UUIDs", G_VARIANT_TYPE("as"));
            if (uuids) {
                GVariantIter u;
                g_variant_iter_init(&u, uuids);
                const char *s;
                while (g_variant_iter_next(&u, "&s", &s))
                    if (g_str_has_prefix(s, "0000110b-"))
                        kind = "audio";
                g_variant_unref(uuids);
            }
            if (address(addr))
                next[addr] = {addr,
                              path,
                              clean(name.empty() ? addr.c_str() : name.c_str()),
                              kind,
                              yes(v, "Paired"),
                              yes(v, "Connected"),
                              yes(v, "Trusted"),
                              strength};
        }
        if (v)
            g_variant_unref(v);
        g_variant_unref(ifs);
    }
    devices.swap(next);
    if (!found)
        power = visible = discovering = false;
    if (prompt.type == "display" && !want.empty() && devices.count(want) && devices.at(want).paired)
        prompt = Prompt{};
    if (!output.empty() &&
        (!power || !bluealsa || !devices.count(output) || !devices.at(output).connected))
        route("");
}
static void read_objects() {
    if (owner.empty() || now() < refresh_time)
        return;
    refresh_time = now() + 350;
    call("/", OBJ, "GetManagedObjects", nullptr, "objects");
}
static void stop_scan() {
    if (scanning)
        call(AD, AD1, "StopDiscovery", nullptr, "stop");
    scanning = false;
    scan_end = 0;
}
static void hide() {
    if (advertising)
        call(AD, "org.bluez.LEAdvertisingManager1", "UnregisterAdvertisement",
             g_variant_new("(o)", ADV), "off");
    advertising = false;
    if (visible_end) {
        prop(AD, AD1, "Discoverable", g_variant_new_boolean(FALSE));
        prop(AD, AD1, "Pairable", g_variant_new_boolean(FALSE));
    }
    visible_end = 0;
}
static void advertise() {
    if (!visible_end || advertising || !gatt)
        return;
    advertising = true;
    call(AD, "org.bluez.LEAdvertisingManager1", "RegisterAdvertisement",
         g_variant_new("(o@a{sv})", ADV, empty()), "advertise");
}
static void register_gatt() {
    if (!gatt)
        call(AD, "org.bluez.GattManager1", "RegisterApplication",
             g_variant_new("(o@a{sv})", GATT, empty()), "gatt", 16000);
    else
        advertise();
}
// A connect initiated here may require BlueZ AuthorizeService even for
// a bonded peer. Keep the target until Connect completes so the UI can
// show that prompt without making the adapter generally discoverable.
static void clear_connect() {
    connecting.clear();
    connect_end = 0;
}
static bool local_authorization(const Device *d, const string &method) {
    return method == "AuthorizeService" && d && !connecting.empty() && d->addr == connecting &&
           now() < connect_end;
}
static void connect_device(const Device &d) {
    if (!connecting.empty() && now() < connect_end) {
        info = "已有连接进行中，请稍候";
        return;
    }
    connecting = d.addr;
    connect_end = now() + 30000;
    info = "正在连接";
    call(d.path, DEV, "Connect", nullptr, "connect:" + d.addr, 30000);
}
static void finish(GObject *, GAsyncResult *result, gpointer arg) {
    unique_ptr<string> tag((string *)arg);
    GError *e = nullptr;
    auto r = g_dbus_connection_call_finish(bus, result, &e);
    if (tag->rfind("connect:", 0) == 0) {
        if (tag->substr(8) == connecting) {
            clear_connect();
            *tag = "connect";
        } else
            *tag = "cancel";
    }
    if (tag->rfind("pair:", 0) == 0) {
        *tag = (tag->substr(5) == want) ? "pair" : "cancel";
    }
    if (r) {
        if (*tag == "objects") {
            auto obj = g_variant_get_child_value(r, 0);
            refresh(obj);
            g_variant_unref(obj);
        }
        if (*tag == "agent") {
            agent = true;
            call("/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent",
                 g_variant_new("(o)", AGENT), "default");
        }
        // BlueZ enables Pairable when its first default agent registers.
        // Opening Settings alone must not invite incoming pairing requests.
        if ((*tag == "default" || *tag == "power") && !visible_end) {
            prop(AD, AD1, "Pairable", g_variant_new_boolean(FALSE), "restrict");
        }
        if (*tag == "gatt") {
            gatt = true;
            advertise();
        }
        if (*tag == "advertise" && visible_end)
            info = "可发现 · 支持加密短消息";
        if (*tag == "pair") {
            if (prompt.type == "display")
                prompt = Prompt{};
            info = "配对成功";
            auto dev = devices.find(want);
            if (dev != devices.end() && now() - requested < 3800)
                connect_device(dev->second);
            want.clear();
        }
        if (*tag == "connect")
            info = "已连接";
        if (*tag == "disconnect")
            info = "已断开";
        if (*tag == "remove")
            info = "已取消配对";
        if (*tag == "trust")
            info = "已更新信任设置";
        if (*tag == "power")
            info = "蓝牙状态已更新";
        if (*tag == "scan")
            info = "正在搜索附近设备";
        if (*tag != "objects")
            refresh_time = 0;
        g_variant_unref(r);
    } else {
        auto err = e ? g_dbus_error_get_remote_error(e) : nullptr;
        string code = err ? err : "";
        if (*tag == "objects") {
            info = "读取蓝牙状态失败";
            refresh_time = now() + 2000;
        } else if (*tag == "advertise") {
            advertising = false;
            info = "已可发现，低功耗广播不可用";
        } else if (*tag == "gatt")
            info = "本次低功耗消息未开启";
        else if (*tag == "agent" || *tag == "default")
            info = "配对代理不可用";
        else if (*tag == "restrict") {
            if (power)
                info = "请核对蓝牙配对状态";
        } else if (*tag == "scan") {
            scanning = false;
            info = "搜索失败，请检查蓝牙开关";
        } else if (*tag == "connect")
            info = code.find("AlreadyConnected") != string::npos ? "已连接"
                                                                 : "连接未完成，请检查设备和服务";
        else if (*tag == "pair") {
            info = "配对取消或超时";
            want.clear();
            cancel_prompt();
        } else if (*tag != "stop" && *tag != "off" && *tag != "cancel")
            info = "操作失败，请检查设备状态";
        g_free(err);
        if (e)
            g_error_free(e);
    }
}
static void call(const string &path, const char *iface, const char *method, GVariant *args, string tag,
                 int timeout) {
    g_dbus_connection_call(bus, BLUE, path.c_str(), iface, method, args, nullptr,
                           G_DBUS_CALL_FLAGS_NONE, timeout, nullptr, finish, new string(tag));
}
#include "clipboard.hpp"
#include "profiles.hpp"
#include "control.hpp"
