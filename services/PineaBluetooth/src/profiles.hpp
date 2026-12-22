// Only BlueZ's current bus owner can invoke a pairing or GATT method.
static const char *xml = R"XML(<node>
<interface name="org.bluez.Agent1">
 <method name="Release"/><method name="Cancel"/>
 <method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
 <method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
 <method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
 <method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
 <method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
 <method name="RequestAuthorization"><arg type="o" direction="in"/></method>
 <method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
</interface>
<interface name="org.freedesktop.DBus.ObjectManager"><method name="GetManagedObjects"><arg type="a{oa{sa{sv}}}" direction="out"/></method></interface>
<interface name="org.bluez.GattService1">
 <property name="UUID" type="s" access="read"/><property name="Primary" type="b" access="read"/>
</interface>
<interface name="org.bluez.GattCharacteristic1">
 <property name="UUID" type="s" access="read"/><property name="Service" type="o" access="read"/>
 <property name="Flags" type="as" access="read"/>
 <method name="WriteValue"><arg type="ay" direction="in"/><arg type="a{sv}" direction="in"/></method>
 <method name="StartNotify"/><method name="StopNotify"/>
</interface>
<interface name="org.bluez.LEAdvertisement1">
 <property name="Type" type="s" access="read"/><property name="ServiceUUIDs" type="as" access="read"/>
 <property name="LocalName" type="s" access="read"/><method name="Release"/>
</interface>
</node>)XML";
static GVariant *property(GDBusConnection *, const gchar *, const gchar *path, const gchar *,
                          const gchar *key, GError **, gpointer) {
    string k = key;
    int idx = !strcmp(path, SERVICE) ? 0 : !strcmp(path, RX) ? 1 : 2;
    if (k == "UUID")
        return g_variant_new_string(UUID[idx]);
    if (k == "Service")
        return g_variant_new_object_path(SERVICE);
    if (k == "Primary")
        return g_variant_new_boolean(TRUE);
    if (k == "Flags") {
        const char *input[] = {"write", "encrypt-write", nullptr}, *output[] = {"notify", nullptr};
        return g_variant_new_strv(idx == 1 ? input : output, -1);
    }
    if (k == "Type")
        return g_variant_new_string("peripheral");
    if (k == "LocalName")
        return g_variant_new_string("PineaCAM");
    if (k == "ServiceUUIDs")
        return g_variant_new_strv(UUID, 1);
    return nullptr;
}
static GVariant *tree() {
    GVariantBuilder b;
    g_variant_builder_init(&b, G_VARIANT_TYPE("a{oa{sa{sv}}}"));
    for (auto path : {SERVICE, RX, TX}) {
        bool svc = path == SERVICE;
        GVariantBuilder props, iface;
        g_variant_builder_init(&iface, G_VARIANT_TYPE("a{sa{sv}}"));
        g_variant_builder_init(&props, G_VARIANT_TYPE_VARDICT);
        for (auto key : {"UUID", "Primary", "Service", "Flags"}) {
            if (strcmp(key, "UUID") && svc != (!strcmp(key, "Primary")))
                continue;
            g_variant_builder_add(&props, "{sv}", key,
                                  property(nullptr, nullptr, path, nullptr, key, nullptr, nullptr));
        }
        g_variant_builder_add(&iface, "{s@a{sv}}", svc ? SVC : CHR, g_variant_builder_end(&props));
        g_variant_builder_add(&b, "{o@a{sa{sv}}}", path, g_variant_builder_end(&iface));
    }
    return g_variant_new("(@a{oa{sa{sv}}})", g_variant_builder_end(&b));
}
static void ack(bool accepted) {
    if (!notifying)
        return;
    string reply = accepted ? "OK" : "DECLINED";
    GVariantBuilder b;
    g_variant_builder_init(&b, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add(
        &b, "{sv}", "Value",
        g_variant_new_fixed_array(G_VARIANT_TYPE_BYTE, reply.data(), reply.size(), 1));
    g_dbus_connection_emit_signal(
        bus, nullptr, TX, PROP, "PropertiesChanged",
        g_variant_new("(s@a{sv}@as)", CHR, g_variant_builder_end(&b), g_variant_new_strv(nullptr, 0)),
        nullptr);
}
static void invoke(GDBusConnection *, const gchar *sender, const gchar *path, const gchar *,
                   const gchar *member, GVariant *args, GDBusMethodInvocation *inv, gpointer) {
    if (!sender || sender != owner) {
        reject(inv);
        return;
    }
    string m = member, p = path;
    if (p == GATT) {
        g_dbus_method_invocation_return_value(inv, tree());
        return;
    }
    if (p == ADV) {
        advertising = false;
        ok(inv);
        return;
    }
    if (p == TX && m == "StopNotify") {
        notifying = false;
        ok(inv);
        return;
    }
    if (p == TX && m == "StartNotify" && visible_end > now()) {
        notifying = true;
        ok(inv);
        return;
    }
    if (p == RX && m == "WriteValue") {
        GVariant *options = g_variant_get_child_value(args, 1),
                 *bytes = g_variant_get_child_value(args, 0);
        const char *device = "";
        g_variant_lookup(options, "device", "&o", &device);
        auto dev = by_path(device);
        guint16 offset = 0;
        g_variant_lookup(options, "offset", "q", &offset);
        gsize n = 0;
        auto data = (const char *)g_variant_get_fixed_array(bytes, &n, 1);
        bool allow = visible_end > now() && now() - requested < 3300 && dev && dev->paired &&
                     dev->connected && prompt.id.empty() && now() - last_rx > 1500 && !offset &&
                     n > 0 && n <= 120 && g_utf8_validate(data, n, nullptr);
        if (allow) {
            auto body = string(data, n);
            allow = g_utf8_strlen(body.c_str(), -1) <= 36;
            if (allow) {
                last_rx = now();
                prompt = {to_string(++counter), dev->label, clean(body.c_str(), 36), "message", nullptr,
                          now() + 25000};
            }
        }
        g_variant_unref(options);
        g_variant_unref(bytes);
        if (allow)
            ok(inv);
        else
            g_dbus_method_invocation_return_dbus_error(inv, "org.bluez.Error.NotPermitted",
                                                       "Not ready or unpaired");
        return;
    }
    if (p != AGENT) {
        reject(inv);
        return;
    }
    if (m == "Cancel" || m == "Release") {
        if (m == "Release")
            agent = false;
        if (prompt.type != "message")
            cancel_prompt();
        ok(inv);
        return;
    }
    const char *device = "";
    g_variant_get_child(args, 0, "&o", &device);
    auto d = by_path(device);
    if (m == "AuthorizeService" && d && d->paired && d->trust) {
        ok(inv);
        return;
    }
    // Incoming peers must be explicitly admitted while Settings is present.
    if (now() - requested > 3800 ||
        ((visible_end <= now()) && (!d || d->addr != want) && !local_authorization(d, m)) ||
        (!prompt.id.empty() && prompt.type != "display")) {
        reject(inv);
        return;
    }
    string name = d ? d->label : "新蓝牙设备", kind = "confirm", body = "允许配对？";
    if (m == "RequestPinCode") {
        kind = "pin";
        body = "输入设备的配对码";
    } else if (m == "RequestPasskey") {
        kind = "passkey";
        body = "输入设备显示的数字";
    } else if (m == "DisplayPinCode") {
        const char *pin = "";
        g_variant_get_child(args, 1, "&s", &pin);
        kind = "display";
        body = clean(pin);
    } else if (m == "RequestConfirmation" || m == "DisplayPasskey") {
        guint32 code = 0;
        g_variant_get_child(args, 1, "u", &code);
        char key[16];
        snprintf(key, sizeof key, "%06u", code);
        body = key;
        if (m == "DisplayPasskey")
            kind = "display";
    } else if (m == "AuthorizeService") {
        const char *uuid = "";
        g_variant_get_child(args, 1, "&s", &uuid);
        kind = "service";
        body = "服务 " + clean(uuid, 8);
    } else if (m != "RequestAuthorization") {
        reject(inv);
        return;
    }
    if (kind == "display")
        ok(inv);
    prompt = {to_string(++counter), name, body, kind, kind == "display" ? nullptr : inv, now() + 30000};
}
static bool profiles() {
    static GDBusInterfaceVTable callbacks = {invoke, property, nullptr, {nullptr}};
    auto node = g_dbus_node_info_new_for_xml(xml, nullptr);
    if (!node)
        return false;
    const char *paths[] = {AGENT, GATT, SERVICE, RX, TX, ADV};
    int indices[] = {0, 1, 2, 3, 3, 4};
    for (size_t i = 0; i < 6; ++i)
        if (!g_dbus_connection_register_object(bus, paths[i], node->interfaces[indices[i]], &callbacks,
                                               nullptr, nullptr, nullptr))
            return false;
    g_dbus_node_info_unref(node);
    return true;
}
