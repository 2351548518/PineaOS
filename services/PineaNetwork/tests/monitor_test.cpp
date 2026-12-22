#define PINEA_NETWORK_TEST
#include "../src/monitor.cpp"
#include <cassert>
using namespace net;
int main() {
    istringstream rows("Iface header\nusb0 006433C6 00000000 0001 0 0 0 00FFFFFF\n"
                       "eth0 00000000 0100000A 0003 0 0 25 00000000\n"
                       "wlan0 00000000 010200C0 0003 0 0 0 00000000\n");
    auto r = routes(rows);
    assert(r.dev == "wlan0" && r.gw == "192.0.2.1" && r.state() == "no_wifi");
    r.up = true;
    assert(r.state() == "no_ip");
    r.ip = "169.254.100.100";
    assert(r.state() == "no_ip");
    r.ip = "192.0.2.20";
    assert(r.state().empty());
    auto other = r;
    other.gw.clear();
    assert(other.state() == "no_route" && r != other);
    other = r;
    ++other.changes;
    assert(r != other);
    istringstream blank("192.0.2.1 0x1 0x0 00:00:00:00:00:00 * wlan0\n");
    istringstream good("192.0.2.1 0x1 0x2 01:02:03:04:05:06 * wlan0\n");
    assert(unresolved(blank, r) && !unresolved(good, r));
    Probe p;
    for (long code : {200, 401, 405}) {
        p.http = code;
        p.classify(CURLE_OK, false);
        assert(p.state == "online");
    }
    for (long code : {302, 403, 429, 500, 503}) {
        p.http = code;
        p.classify(CURLE_OK, false);
        assert(p.state == "service");
    }
    p.http = 0;
    p.classify(CURLE_COULDNT_RESOLVE_HOST, true);
    assert(p.state == "gateway");
    p.classify(CURLE_COULDNT_RESOLVE_HOST, false);
    assert(p.state == "dns");
    p.classify(CURLE_OPERATION_TIMEDOUT, false);
    assert(p.state == "dns");
    p.dns = 22;
    p.classify(CURLE_OPERATION_TIMEDOUT, false);
    assert(p.state == "tcp");
    p.tcp = 34;
    p.classify(CURLE_OPERATION_TIMEDOUT, false);
    assert(p.state == "tls");
    p.tls = 45;
    p.classify(CURLE_OPERATION_TIMEDOUT, false);
    assert(p.state == "timeout");
    p.classify(CURLE_PEER_FAILED_VERIFICATION, false);
    assert(p.state == "tls");
    auto raw = record(r, p);
    auto key = raw.find("generation=");
    assert(key != string::npos && stoull(raw.substr(key + 11)) > 0);
    usleep(100);
    auto later = record(r, p);
    assert(stoull(later.substr(later.find("generation=") + 11)) > stoull(raw.substr(key + 11)));
    assert(raw.size() < 1024 && raw.find("gateway=192.0.2.1\n") != string::npos);
    cout << "uplink, routing, ARP, HTTP and failure stages passed\n";
}
