static bool toggle(const string &val) {
    return val == "1" || val == "0";
}
static void respond(bool accept, const string &id, const string &pin) {
    if (id.empty() || id != prompt.id || now() >= prompt.expires)
        return;
    if (prompt.type == "message") {
        bool copied = accept && pin == "copy" && share(prompt.desc);
        ack(accept);
        if (accept)
            ++received_count;
        info = accept ? "已接收短消息" : "已拒绝消息";
        if (accept && pin == "copy")
            info = copied ? "已放入键盘 · 两分钟内可粘贴" : "已接收，但未能放入键盘";
    } else if (!accept) {
        reject(prompt.reply);
        if (prompt.type == "display" && devices.count(want))
            call(devices.at(want).path, DEV, "CancelPairing", nullptr, "cancel");
    } else if (prompt.type == "pin" || prompt.type == "passkey") {
        if (pin.empty() || pin.size() > 6 || pin.find_first_not_of("0123456789") != string::npos)
            return;
        auto v = prompt.type == "pin" ? g_variant_new("(s)", pin.c_str())
                                      : g_variant_new("(u)", (guint32)stoul(pin));
        g_dbus_method_invocation_return_value(prompt.reply, v);
    } else
        ok(prompt.reply);
    prompt = Prompt{};
}
static void command(const string &line) {
    istringstream s(line);
    string cmd, arg, value, rest;
    s >> cmd >> arg >> value >> rest;
    if (!rest.empty())
        return;
    requested = now();
    if (cmd == "status")
        return;
    if (cmd == "accept" || cmd == "reject") {
        respond(cmd == "accept", arg, value);
        return;
    }
    if (cmd == "audio" && arg == "0") {
        route("");
        info = "已切换到板载扬声器";
        return;
    }
    if (owner.empty()) {
        info = "蓝牙系统服务未运行";
        return;
    }
    if (cmd == "power" && toggle(arg)) {
        if (arg == "0") {
            hide();
            stop_scan();
            cancel_prompt();
            route("");
            want.clear();
            clear_connect();
            clear_clip();
        }
        prop(AD, AD1, "Powered", g_variant_new_boolean(arg == "1"), "power");
        info = "正在切换蓝牙";
        return;
    }
    if (!power) {
        info = "请先开启蓝牙";
        return;
    }
    if (cmd == "scan" && toggle(arg)) {
        if (arg == "1" && !scanning) {
            scanning = true;
            scan_end = now() + 25000;
            call(AD, AD1, "StartDiscovery", nullptr, "scan");
            info = "开始搜索";
        }
        if (arg == "0") {
            stop_scan();
            info = "已停止搜索";
        }
        return;
    }
    if (cmd == "visible" && toggle(arg)) {
        if (arg == "0") {
            hide();
            info = "已停止广播";
            return;
        }
        if (!agent) {
            info = "正在准备配对服务";
            return;
        }
        visible_end = now() + 120000;
        prop(AD, AD1, "DiscoverableTimeout", g_variant_new_uint32(120));
        prop(AD, AD1, "PairableTimeout", g_variant_new_uint32(120));
        prop(AD, AD1, "Pairable", g_variant_new_boolean(TRUE));
        prop(AD, AD1, "Discoverable", g_variant_new_boolean(TRUE));
        info = "两分钟内允许发现";
        register_gatt();
        return;
    }
    if (!address(arg) || !devices.count(arg)) {
        info = "设备已离开，请重新搜索";
        return;
    }
    auto &d = devices.at(arg);
    if (cmd == "audio") {
        if (d.connected && d.kind == "audio" && d.paired && route(arg))
            info = "耳机输出 · 重新开始播放生效";
        else
            info = "请先配对并连接音频设备";
    } else if (cmd == "pair" && !d.paired) {
        if (!agent || !want.empty() || !connecting.empty()) {
            info = "配对服务忙，请稍候";
            return;
        }
        stop_scan();
        want = arg;
        deadline = now() + 56000;
        info = "请核对设备的配对提示";
        call(d.path, DEV, "Pair", nullptr, "pair:" + arg, 55000);
    } else if (cmd == "connect" && d.paired) {
        if (!want.empty()) {
            info = "配对中，请稍候";
            return;
        }
        stop_scan();
        connect_device(d);
    } else if (cmd == "disconnect") {
        if (connecting == arg)
            clear_connect();
        if (output == arg)
            route("");
        call(d.path, DEV, "Disconnect", nullptr, "disconnect");
    } else if (cmd == "remove") {
        if (connecting == arg)
            clear_connect();
        if (output == arg)
            route("");
        call(AD, AD1, "RemoveDevice", g_variant_new("(o)", d.path.c_str()), "remove");
    } else if (cmd == "trust" && d.paired && toggle(value)) {
        prop(d.path, DEV, "Trusted", g_variant_new_boolean(value == "1"), "trust");
    } else
        info = "请先配对";
}
static string reply() {
    ostringstream s;
    s << "S\t" << power << '\t' << (discovering && scanning) << '\t' << (visible && visible_end > 0)
      << '\t' << info << '\t' << bluealsa << '\t' << received_count << '\n';
    if (!prompt.id.empty())
        s << "P\t" << prompt.id << '\t' << prompt.device << '\t' << prompt.desc << '\t' << prompt.type
          << '\n';
    for (bool known : {true, false})
        for (auto &row : devices) {
            const auto &d = row.second;
            if (known != (d.paired || d.connected))
                continue;
            if (s.tellp() > 61000)
                break;
            s << "D\t" << d.addr << '\t' << d.label << '\t' << d.kind << '\t' << d.paired << '\t'
              << d.connected << '\t' << d.trust << '\t' << d.rssi << '\t' << (output == d.addr) << '\n';
        }
    return s.str();
}
static gboolean serve(int fd, GIOCondition, gpointer) {
    int peer = accept4(fd, nullptr, nullptr, SOCK_CLOEXEC);
    if (peer < 0)
        return G_SOURCE_CONTINUE;
    ucred cred{};
    socklen_t n = sizeof cred;
    if (!getsockopt(peer, SOL_SOCKET, SO_PEERCRED, &cred, &n) && cred.uid == 0) {
        timeval tv{0, 80000};
        setsockopt(peer, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        setsockopt(peer, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
        string line;
        char b[150];
        while (line.size() <= 120 && line.find('\n') == string::npos) {
            ssize_t k = read(peer, b, sizeof b);
            if (k <= 0)
                break;
            line.append(b, k);
        }
        if (line.size() <= 120 && line.find('\n') == line.size() - 1 && !line.empty()) {
            string result;
            if (line.rfind("paste ", 0) == 0)
                result = get_clip(line);
            else {
                command(line);
                read_objects();
                result = reply();
            }
            send(peer, result.data(), result.size(), MSG_NOSIGNAL);
        }
    }
    close(peer);
    return G_SOURCE_CONTINUE;
}
static gboolean tick(gpointer) {
    auto t = now();
    if (clip_end && t >= clip_end)
        clear_clip();
    if (!connecting.empty() && (t >= connect_end || t - requested > 4500))
        clear_connect();
    if (scanning && (t >= scan_end || t - requested > 4600)) {
        stop_scan();
        info = "搜索结束";
    }
    if (visible_end && (t >= visible_end || t - requested > 4600)) {
        hide();
        info = "已停止广播";
    }
    if (!prompt.id.empty() && (t >= prompt.expires || t - requested > 4400))
        cancel_prompt();
    if (!want.empty() && (t >= deadline || t - requested > 4500)) {
        if (devices.count(want))
            call(devices.at(want).path, DEV, "CancelPairing", nullptr, "cancel");
        want.clear();
    }
    if (t - requested < 3300 || !output.empty())
        read_objects();
    if (!clip_end && t - requested > 33000 && !visible_end && !scanning && output.empty() &&
        want.empty())
        exit(0);
    return G_SOURCE_CONTINUE;
}
static void up(GDBusConnection *, const char *name, const char *unique, gpointer) {
    if (!strcmp(name, BLUE)) {
        owner = unique;
        refresh_time = 0;
        read_objects();
        call("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent",
             g_variant_new("(os)", AGENT, "KeyboardDisplay"), "agent");
    } else
        bluealsa = true;
}
static void down(GDBusConnection *, const char *name, gpointer) {
    if (!strcmp(name, BLUE)) {
        owner.clear();
        cancel_prompt();
        devices.clear();
        want.clear();
        clear_connect();
        power = visible = discovering = scanning = agent = gatt = notifying = advertising = false;
        visible_end = 0;
        info = "蓝牙服务未启动";
    } else
        bluealsa = false;
    route("");
}
static int selftest() {
    auto obj = g_variant_ref_sink(tree());
    if (!g_variant_is_of_type(obj, G_VARIANT_TYPE("(a{oa{sa{sv}}})")))
        return 2;
    g_variant_unref(obj);
    if (!address("AB:CD:EF:01:23:45") || address("DD:00:00:00:00:0Z") || clean("a\tb\n") != "a b ")
        return 3;
    prompt = {"13", "test", "synthetic", "message", nullptr, now() + 5000};
    command("accept 12");
    if (received_count)
        return 4;
    command("accept 13");
    command("accept 13");
    if (received_count != 1 || !prompt.id.empty())
        return 5;
    Device chosen{}, other{};
    chosen.addr = "AA:00:00:00:00:01";
    other.addr = "AA:00:00:00:00:02";
    connecting = chosen.addr;
    connect_end = now() + 20000;
    if (!local_authorization(&chosen, "AuthorizeService") ||
        local_authorization(&other, "AuthorizeService") ||
        local_authorization(nullptr, "AuthorizeService") ||
        local_authorization(&chosen, "RequestConfirmation"))
        return 6;
    connect_end = now() - 1;
    if (local_authorization(&chosen, "AuthorizeService"))
        return 7;
    clear_connect();
    if (local_authorization(&chosen, "AuthorizeService"))
        return 8;
    char dir[] = "/tmp/pinea-clip-test-XXXXXX";
    if (!mkdtemp(dir))
        return 9;
    audio_dir = dir;
    prompt = {"14", "fake", "测试", "message", nullptr, now() + 5000};
    command("reject 14 copy");
    if (!clip_id.empty())
        return 10;
    prompt = {"15", "fake", "测试", "message", nullptr, now() + 5000};
    command("accept 15 copy");
    auto req = "paste " + clip_id + "\n";
    if (get_clip(req) != "测试" || !get_clip("paste 0\n").empty())
        return 11;
    clip_end = now() - 1;
    if (!get_clip(req).empty())
        return 12;
    clear_clip();
    if (rmdir(dir))
        return 13;
    puts("PASS BlueZ, message confirmation, peer authorization and expiring keyboard transfer");
    return 0;
}
int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--test"))
        return selftest();
    if (geteuid() != 0 || !getenv("LISTEN_FDS") || string(getenv("LISTEN_FDS")) != "1")
        return 2;
    bus = g_bus_get_sync(G_BUS_TYPE_SYSTEM, nullptr, nullptr);
    if (!bus || !profiles())
        return 3;
    requested = now();
    for (auto key : {BLUE, "org.bluealsa"})
        g_bus_watch_name_on_connection(bus, key, G_BUS_NAME_WATCHER_FLAGS_NONE, up, down, nullptr,
                                       nullptr);
    g_unix_fd_add(3, G_IO_IN, serve, nullptr);
    g_timeout_add(450, tick, nullptr);
    g_main_loop_run(g_main_loop_new(nullptr, FALSE));
    return 0;
}
