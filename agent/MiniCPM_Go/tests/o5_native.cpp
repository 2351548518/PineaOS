// Offline only. No key, network, voice file, microphone, camera or speaker.
// g++ -std=c++17 -I native/agent tests/o5_native.cpp -lcurl -lcrypto -lcjson -o /tmp/check-o5
#include "../native/agent/models/media/o5.hpp"
#include <cstdio>
#include <thread>
#include <vector>

namespace {
namespace o = goflow::o5_detail;
using std::string;
using o::require;

template <class F> void rejects(F f) {
    try {
        f();
    } catch (const std::runtime_error &) {
        return;
    }
    throw std::runtime_error("invalid input accepted");
}

struct IO {
    string incoming, sent;
    void send(const string &data, o::Time) {
        sent += data;
    }
    bool receive(string &wire, o::Time) {
        if (incoming.empty())
            return false;
        auto n = std::min(incoming.size(), size_t(3));
        wire.append(incoming, 0, n);
        incoming.erase(0, n);
        return true;
    }
};
void check_wire() {
    const string nonce = "dGhlIHNhbXBsZSBub25jZQ==";
    const string reply =
        "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
        "Connection: keep-alive, Upgrade\r\nSec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n\r\n";
    o::verify(reply, nonce);
    rejects([&] { o::verify(reply, "mismatched"); });
    rejects([&] { o::verify("HTTP/1.1 200 OK\r\n\r\n", nonce); });
    rejects([&] {
        o::verify(reply.substr(0, reply.size() - 2) + "Sec-WebSocket-Extensions: x\r\n\r\n", nonce);
    });
    auto end = o::Clock::now() + o::Ms(1000);
    IO io;
    o::Socket<IO> ws(io, end);
    string message;
    io.incoming = "\x01\x02"
                  "ab";
    require(!ws.receive(message, end), "partial");
    io.incoming = "\x89\x01"
                  "!\x80\x02"
                  "cd";
    require(ws.receive(message, end) && message == "abcd", "ping during continuation");
    require(io.sent.size() == 7 && uint8_t(io.sent[0]) == 0x8a && uint8_t(io.sent[1]) == 0x81 &&
                (io.sent[2] ^ io.sent[6]) == '!',
            "pong mask");
    io.incoming = "\x81\x82";
    rejects([&] { ws.receive(message, end); });
    for (size_t n : {0, 125, 126, 65535, 65536, 88000}) {
        const auto data = string(n, 'z');
        const auto frame = o::frame(data);
        const size_t h = n < 126 ? 2 : n <= 65535 ? 4 : 10;
        require(frame.size() == h + 4 + n && uint8_t(frame[0]) == 0x81 && (frame[1] & 0x80),
                "WS framing");
        for (size_t i = 0; i < n; ++i)
            require((frame[h + i % 4] ^ frame[h + 4 + i]) == 'z', "mask");
    }
}

struct ClockedPeer {
    std::vector<string> events{R"({"type":"session.queued"})",
                               R"({"type":"session.queue_done"})",
                               R"({"type":"session.created"})",
                               R"({"type":"response.listen","transcript":"ignore user echo"})",
                               R"({"type":"response.output.delta","kind":"text","text":"蓝"})",
                               R"({"type":"response.done"})",
                               R"({"type":"response.output_audio.delta","audio":"AAAAAA=="})",
                               R"({"type":"response.output.delta","kind":"listen"})",
                               R"({"type":"response.output_text.delta","delta":"色"})",
                               R"({"type":"response.output.delta","kind":"listen"})"};
    size_t cursor = 0;
    int inputs = 0, inits = 0;
    void send(const string &s) {
        if (s == "test init") {
            ++inits;
            return;
        }
        require(inits == 1 && s.find(R"("video_frames":["AA=="])") != string::npos &&
                    s.find(R"("type":"input.append")") != string::npos,
                "video packet");
        ++inputs;
    }
    bool receive(string &out, o::Time deadline) {
        // Delay the second half until another input has arrived.
        if (cursor == events.size() || (cursor == 8 && inputs < 2)) {
            std::this_thread::sleep_until(deadline);
            return false;
        }
        out = events[cursor++];
        return true;
    }
};
} // namespace

int main() {
    try {
        for (auto first : {CURLE_OPERATION_TIMEDOUT, CURLE_SSL_CONNECT_ERROR, CURLE_COULDNT_CONNECT,
                           CURLE_COULDNT_RESOLVE_HOST, CURLE_OK, CURLE_PEER_FAILED_VERIFICATION,
                           CURLE_SSL_CACERT_BADFILE, CURLE_RECV_ERROR}) {
            const bool transient = first == CURLE_OPERATION_TIMEDOUT ||
                                   first == CURLE_SSL_CONNECT_ERROR || first == CURLE_COULDNT_CONNECT ||
                                   first == CURLE_COULDNT_RESOLVE_HOST;
            for (long remaining : {0L, 1499L, 4000L}) {
                int dials = 0;
                auto result = o::connectOnly(
                    [&](long ms) {
                        require(ms == (dials ? remaining : 4500L), "time budget");
                        return ++dials == 1 ? first : CURLE_OK;
                    },
                    [&] { return dials ? remaining : 8500L; });
                bool recovered = transient && remaining >= 1500;
                require(dials == (recovered ? 2 : 1) && result == (recovered ? CURLE_OK : first),
                        "pre-upgrade retry policy");
            }
        }
        int attempts = 0;
        require(o::connectOnly(
                    [&](long) {
                        ++attempts;
                        return CURLE_COULDNT_CONNECT;
                    },
                    [] { return 8000L; }) == CURLE_COULDNT_CONNECT &&
                    attempts == 2,
                "bounded connect attempts");
        check_wire();
        o::validate("test-test", "00", "\xff\xd8\xff\xd9", "test");
        rejects([] { o::validate("test-test\r\nxx", "00", "", "test"); });
        rejects([] { o::validate("test-test", "0", "", "test"); });
        rejects([] { o::validate("test-test", "00", "bad jpeg", "test"); });
        rejects([] { o::Conversation{}.event(R"({"type":"session.created"})"); });
        rejects([] { o::Conversation{}.event(R"({"type":"error"})"); });
        require(o::f32le(string("\x00\x80\x00\x40", 4)) ==
                    string("\x00\x00\x80\xbf\x00\x00\x00\x3f", 8),
                "S16LE normalization");
        require(o::unit("", 0, "") == R"({"type":"input.append","input":{"audio":")" +
                                          o::b64(string(64000, '\0')) + R"("}})",
                "audio-only framing");
        ClockedPeer peer;
        auto got = o::converse(peer, "test init", string(32000, '\0'), string(1, '\0'),
                               o::Clock::now() + o::Ms(7000));
        require(got == "蓝色" && peer.inputs >= 4 && peer.inits == 1, "duplex continuation");
        std::puts(
            "OK O5 offline: upgrade, framing, interleaved ping, sample rate, text/audio/listen, duplex");
        return 0;
    } catch (const std::exception &e) {
        std::fprintf(stderr, "O5 offline check: %s\n", e.what());
        return 1;
    }
}
