#pragma once
#include "../registry.hpp"
#include "../map_network.hpp"
// Ordinary O5 duplex, with the same wire format as ambient_voice.py.
// Inputs are bytes in memory. No camera, sound device, auth file, shell,
// application tools or conversation history are accessed by this adapter.
#include <cjson/cJSON.h>
#include <curl/curl.h>
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <poll.h>
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>

namespace goflow {
namespace o5_detail {
using std::string;
using Clock = std::chrono::steady_clock;
using Time = Clock::time_point;
using Ms = std::chrono::milliseconds;

inline void require(bool ok, const char *why) {
    if (!ok)
        throw std::runtime_error(why); // never relay server payloads
}
inline string b64(const string &s) {
    require(s.size() <= 2 * 1024 * 1024, "O5 media size");
    string out(4 * ((s.size() + 2) / 3) + 1, '\0');
    auto n = EVP_EncodeBlock(reinterpret_cast<unsigned char *>(out.data()),
                             reinterpret_cast<const unsigned char *>(s.data()), int(s.size()));
    require(n >= 0 && size_t(n) + 1 == out.size(), "O5 encoding");
    out.pop_back();
    return out;
}
inline string random_bytes(size_t n) {
    string data(n, '\0');
    require(RAND_bytes(reinterpret_cast<unsigned char *>(data.data()), int(n)) == 1, "O5 entropy");
    return data;
}
inline string quote(const string &value) {
    std::unique_ptr<cJSON, decltype(&cJSON_Delete)> item(cJSON_CreateString(value.c_str()),
                                                         cJSON_Delete);
    require(bool(item), "O5 JSON");
    std::unique_ptr<char, decltype(&cJSON_free)> data(cJSON_PrintUnformatted(item.get()), cJSON_free);
    require(bool(data), "O5 JSON");
    return data.get();
}
inline unsigned le16(const string &s, size_t i) {
    return uint8_t(s[i]) | (uint32_t(uint8_t(s[i + 1])) << 8);
}
inline uint32_t le32(const string &s, size_t i) {
    return le16(s, i) | (uint32_t(le16(s, i + 2)) << 16);
}
inline string f32le(const string &pcm) {
    static_assert(sizeof(float) == 4, "O5 requires float32");
    require(pcm.size() % 2 == 0, "O5 odd sample");
    string out(pcm.size() * 2, '\0');
    for (size_t i = 0; i < pcm.size(); i += 2) {
        int n = int(le16(pcm, i));
        float f = (n >= 32768 ? n - 65536 : n) / 32768.f;
        uint32_t bits;
        std::memcpy(&bits, &f, 4);
        for (int j = 0; j < 4; ++j)
            out[2 * i + j] = char(bits >> (j * 8));
    }
    return out;
}
inline string reference(const string &wav) {
    require(wav.size() >= 44 && wav.compare(0, 4, "RIFF") == 0 && wav.compare(8, 4, "WAVE") == 0,
            "O5 voice WAV");
    bool valid = false;
    for (size_t i = 12; i + 8 <= wav.size();) {
        const size_t n = le32(wav, i + 4);
        require(n <= wav.size() - i - 8, "O5 voice chunk");
        if (!wav.compare(i, 4, "fmt ")) {
            valid = n >= 16 && le16(wav, i + 8) == 1 && le16(wav, i + 10) == 1 &&
                    le32(wav, i + 12) == 16000 && le16(wav, i + 22) == 16;
        } else if (!wav.compare(i, 4, "data")) {
            require(valid && n >= 16000 && n <= 320000, "O5 voice format");
            return b64(f32le(wav.substr(i + 8, n)));
        }
        i += 8 + n + (n & 1);
    }
    throw std::runtime_error("O5 voice missing");
}
inline string init(const string &prompt) {
    std::ifstream f("/maixapp/apps/minicpm_go/voice.wav", std::ios::binary | std::ios::ate);
    const auto size = f.tellg();
    require(size > 0 && size <= 350000, "O5 reference unavailable");
    string wav(size_t(size), '\0');
    f.seekg(0);
    require(bool(f.read(wav.data(), std::streamsize(wav.size()))), "O5 voice read");
    string ref = reference(wav);
    return R"({"type":"session.init","payload":{"system_prompt":)" + quote(prompt) +
           R"(,"use_tts":true,"max_slice_nums":1,"config":{"ls_decision_mode":"binary","speak_threshold":0.5,"sliding_window_mode":"off"},"ref_audio_base64":")" +
           ref + R"(","tts_ref_audio_base64":")" + ref + R"("}})";
}
inline string unit(const string &pcm, size_t offset, const string &image64) {
    string part = offset >= pcm.size() ? string() : pcm.substr(offset, 32000);
    part.resize(32000, '\0');
    string data = R"({"type":"input.append","input":{"audio":")" + b64(f32le(part)) + "\"";
    if (!image64.empty())
        data += R"(,"video_frames":[")" + image64 + R"("])";
    return data + "}}";
}

// Only used by CONNECT_ONLY, before any WebSocket headers or media.
// Keep a single time budget for both attempts and reserve time for input.
template <class Dial, class Left> inline CURLcode connectOnly(Dial dial, Left left) {
    long budget = left();
    if (budget <= 0)
        return CURLE_OPERATION_TIMEDOUT;
    auto rc = dial(std::min(4500L, budget));
    if (rc != CURLE_COULDNT_RESOLVE_HOST && rc != CURLE_COULDNT_CONNECT &&
        rc != CURLE_OPERATION_TIMEDOUT && rc != CURLE_SSL_CONNECT_ERROR)
        return rc;
    budget = left();
    return budget >= 1500 ? dial(budget) : rc;
}

// libcurl handles DNS, TLS, certificate and SNI verification only. Using
// HTTPS CONNECT_ONLY also works with older builds that lack curl_ws_recv.
class Transport {
    std::unique_ptr<CURL, decltype(&curl_easy_cleanup)> conn{curl_easy_init(), curl_easy_cleanup};
    curl_socket_t fd = CURL_SOCKET_BAD;
    bool ready(short events, Time end) {
        while (Clock::now() < end) {
            auto left = std::chrono::duration_cast<Ms>(end - Clock::now()).count();
            pollfd p{fd, events, 0};
            int n = ::poll(&p, 1, std::max(1, int(left)));
            if (n < 0 && errno == EINTR)
                continue;
            require(n >= 0 && !(p.revents & POLLNVAL), "O5 socket");
            if (n > 0)
                return true;
        }
        return false;
    }

  public:
    explicit Transport(Time end) {
        auto h = conn.get();
        require(h && (curl_version_info(CURLVERSION_NOW)->features & CURL_VERSION_ASYNCHDNS),
                "O5 async DNS required");
        auto set = [&](CURLoption o, auto x) {
            require(curl_easy_setopt(h, o, x) == CURLE_OK, "O5 TLS option");
        };
        auto ms = std::chrono::duration_cast<Ms>(end - Clock::now()).count();
        require(ms > 0, "O5 deadline");
        set(CURLOPT_URL, "https://api.modelbest.cn/");
        set(CURLOPT_HTTP_VERSION, long(CURL_HTTP_VERSION_1_1));
        set(CURLOPT_PROXY, "");
        set(CURLOPT_FOLLOWLOCATION, 0L);
        set(CURLOPT_NOSIGNAL, 1L);
        set(CURLOPT_SSL_VERIFYPEER, 1L);
        set(CURLOPT_SSL_VERIFYHOST, 2L);
        set(CURLOPT_CONNECT_ONLY, 1L);
        std::ifstream routes("/proc/net/ipv6_route");
        set(CURLOPT_IPRESOLVE,
            map_network::routed6(routes) ? long(CURL_IPRESOLVE_WHATEVER) : long(CURL_IPRESOLVE_V4));
        const auto until = std::min(end, Clock::now() + Ms(8500));
        auto code = connectOnly(
            [&](long timeout) {
                set(CURLOPT_CONNECTTIMEOUT_MS, timeout);
                set(CURLOPT_TIMEOUT_MS, timeout);
                return curl_easy_perform(h);
            },
            [&] { return long(std::chrono::duration_cast<Ms>(until - Clock::now()).count()); });
        require(code == CURLE_OK && curl_easy_getinfo(h, CURLINFO_ACTIVESOCKET, &fd) == CURLE_OK &&
                    fd != CURL_SOCKET_BAD,
                "O5 HTTPS connection");
    }
    void send(const string &wire, Time end) {
        size_t offset = 0;
        while (offset < wire.size()) {
            require(Clock::now() < end, "O5 write timeout");
            size_t count = 0;
            auto rc = curl_easy_send(conn.get(), wire.data() + offset, wire.size() - offset, &count);
            if (rc == CURLE_AGAIN) {
                require(ready(POLLOUT, end), "O5 write timeout");
                continue;
            }
            require(rc == CURLE_OK && count > 0, "O5 write");
            offset += count;
        }
    }
    bool receive(string &wire, Time end) {
        char buffer[16384];
        while (Clock::now() < end) {
            size_t count = 0;
            auto rc = curl_easy_recv(conn.get(), buffer, sizeof buffer, &count);
            if (rc == CURLE_AGAIN) {
                if (!ready(POLLIN, end))
                    return false;
                continue;
            }
            require(rc == CURLE_OK && count > 0, "O5 peer disconnected");
            wire.append(buffer, count);
            return true;
        }
        return false;
    }
};

inline string lower(string s) {
    for (auto &c : s)
        if (c >= 'A' && c <= 'Z')
            c = char(c + 'a' - 'A');
    return s;
}
inline string trim(const string &s) {
    const size_t i = s.find_first_not_of(" \t");
    return i == string::npos ? string() : s.substr(i, s.find_last_not_of(" \t") - i + 1);
}
inline string accept_key(const string &nonce) {
    // RFC 6455 section 4.2.2, distinct from peer authentication by TLS.
    auto input = nonce + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
    unsigned char hash[EVP_MAX_MD_SIZE];
    unsigned size = 0;
    require(EVP_Digest(input.data(), input.size(), hash, &size, EVP_sha1(), nullptr) == 1 && size == 20,
            "O5 upgrade");
    return b64(string(reinterpret_cast<char *>(hash), size));
}
inline void verify(const string &reply, const string &nonce) {
    size_t i = reply.find("\r\n");
    require(i != string::npos && i >= 12 && reply.compare(0, 12, "HTTP/1.1 101") == 0 &&
                (i == 12 || reply[12] == ' '),
            "O5 upgrade refused");
    i += 2;
    bool connection = false, upgrade = false, accepted = false;
    for (;;) {
        size_t end = reply.find("\r\n", i);
        require(end != string::npos, "O5 headers");
        if (end == i)
            break;
        size_t sep = reply.find(':', i);
        require(sep < end, "O5 invalid header");
        string name = lower(reply.substr(i, sep - i));
        string val = trim(reply.substr(sep + 1, end - sep - 1));
        if (name == "connection") {
            for (size_t at = 0; at < val.size();) {
                auto comma = val.find(',', at);
                if (lower(trim(val.substr(at, comma - at))) == "upgrade")
                    connection = true;
                if (comma == string::npos)
                    break;
                at = comma + 1;
            }
        } else if (name == "upgrade")
            upgrade = lower(val) == "websocket";
        else if (name == "sec-websocket-accept") {
            require(!accepted && val == accept_key(nonce), "O5 upgrade token");
            accepted = true;
        } else
            require(name != "sec-websocket-extensions" && name != "sec-websocket-protocol",
                    "O5 unexpected extension");
        i = end + 2;
    }
    require(accepted && connection && upgrade, "O5 missing upgrade");
}
inline string frame(const string &payload, int opcode = 1) {
    size_t n = payload.size();
    require(n <= 2 * 1024 * 1024 && (opcode < 8 || n <= 125), "O5 frame too large");
    string wire;
    wire.reserve(n + 14);
    wire += char(0x80 | opcode);
    if (n < 126)
        wire += char(0x80 | n);
    else {
        wire += char(n <= 65535 ? 0xfe : 0xff);
        for (int shift = n <= 65535 ? 8 : 56; shift >= 0; shift -= 8)
            wire += char(uint64_t(n) >> shift);
    }
    const auto mask = random_bytes(4);
    wire += mask;
    for (size_t j = 0; j < n; ++j)
        wire += char(payload[j] ^ mask[j & 3]);
    return wire;
}

template <class IO> class Socket {
    IO &io;
    const Time deadline;
    string bytes, partial;
    bool more = false;

  public:
    Socket(IO &stream, Time until) : io(stream), deadline(until) {}
    void upgrade(const string &key, bool video) {
        const auto nonce = b64(random_bytes(16));
        const string path = string("/v1/realtime?model=") + pinea_models::realtime +
                            "&mode=" + (video ? "video" : "audio");
        io.send("GET " + path +
                    " HTTP/1.1\r\nHost: api.modelbest.cn\r\nUpgrade: websocket\r\n"
                    "Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " +
                    nonce + "\r\nAuthorization: Bearer " + key + "\r\n\r\n",
                deadline);
        size_t end;
        while ((end = bytes.find("\r\n\r\n")) == string::npos) {
            require(bytes.size() <= 16384 && io.receive(bytes, deadline), "O5 upgrade timeout");
        }
        require(end <= 16384, "O5 long headers");
        verify(bytes.substr(0, end + 4), nonce);
        bytes.erase(0, end + 4);
    }
    void send(const string &data) {
        io.send(frame(data), std::min(deadline, Clock::now() + Ms(3000)));
    }
    // Retain a partially received frame across periodic input deadlines.
    bool receive(string &message, Time wake) {
        while (Clock::now() < wake) {
            if (bytes.size() < 2) {
                if (!io.receive(bytes, wake))
                    return false;
                continue;
            }
            const bool last = bytes[0] & 0x80;
            int op = bytes[0] & 15;
            require(!(bytes[0] & 0x70) && !(bytes[1] & 0x80), "O5 flags");
            const int code = bytes[1] & 127;
            const size_t header = code < 126 ? 2 : code == 126 ? 4 : 10;
            if (bytes.size() < header) {
                if (!io.receive(bytes, wake))
                    return false;
                continue;
            }
            uint64_t n = header == 2 ? code : 0;
            for (size_t k = 2; k < header; ++k)
                n = n * 256 + uint8_t(bytes[k]);
            require((code != 126 || n >= 126) && (code != 127 || n >= 65536) && n <= 2 * 1024 * 1024 &&
                        (op < 8 || (last && n <= 125)),
                    "O5 frame length");
            if (bytes.size() < header + n) {
                if (!io.receive(bytes, wake))
                    return false;
                continue;
            }
            auto data = bytes.substr(header, size_t(n));
            bytes.erase(0, header + size_t(n));
            if (op == 9) {
                io.send(frame(data, 10), deadline);
                continue;
            }
            if (op == 10)
                continue;
            require(op != 8, "O5 socket closed");
            require((!more && (op == 1 || op == 2)) || (more && op == 0), "O5 frame type");
            require(partial.size() + data.size() <= 2 * 1024 * 1024, "O5 message size");
            partial += data;
            more = !last;
            if (last) {
                message = std::move(partial);
                partial.clear();
                return true;
            }
        }
        return false;
    }
    void close() noexcept {
        try {
            Time until = std::min(deadline, Clock::now() + Ms(160));
            io.send(frame(R"({"type":"session.close"})") + frame("\x03\xe8", 8), until);
        } catch (...) {
        }
    }
};

// A "done" event ends one inference unit, not necessarily the sentence.
// Listen events may also occur between text deltas. Keep feeding silence
// while waiting for the model to finish speaking; never use the ASR echo.
struct Conversation {
    bool sent_init = false, live = false, listening = false;
    size_t audio_events = 0;
    string answer;
    Time last_text{};
    bool event(const string &json) {
        std::unique_ptr<cJSON, decltype(&cJSON_Delete)> msg(
            cJSON_ParseWithOpts(json.c_str(), nullptr, 1), cJSON_Delete);
        require(cJSON_IsObject(msg.get()), "O5 event");
        auto value = [&](const char *name) -> const char * {
            const auto *v = cJSON_GetObjectItemCaseSensitive(msg.get(), name);
            return cJSON_IsString(v) && v->valuestring ? v->valuestring : "";
        };
        const string type = value("type");
        require(!type.empty() && type != "error" && type != "session.closed" &&
                    type != "response.tool_call.done" && type != "response.error",
                "O5 service error");
        if (type == "session.queue_done" && !sent_init) {
            sent_init = true;
            return true;
        }
        if (type == "session.created") {
            require(sent_init && !live, "O5 handshake order");
            live = true;
            return false;
        }
        if (type.compare(0, 9, "response.") != 0)
            return false;
        require(live, "O5 unexpected response");
        const string kind = value("kind");
        if (type == "response.listen" || (type == "response.output.delta" && kind == "listen")) {
            listening = true;
        } else if (type == "response.output_audio.delta" ||
                   (type == "response.output.delta" && kind == "audio")) {
            ++audio_events; // silent sink, no device playback or recording
        } else if ((type == "response.output_text.delta" && (kind.empty() || kind == "text")) ||
                   (type == "response.output.delta" && kind == "text")) {
            for (auto field : {"text", "delta", "data"}) {
                const char *piece = value(field);
                if (*piece) {
                    require(std::strlen(piece) + answer.size() <= 8192, "O5 answer limit");
                    answer += piece;
                    last_text = Clock::now();
                    listening = false;
                    break;
                }
            }
        }
        return false;
    }
    bool complete(Time now) const {
        return !answer.empty() && now - last_text >= Ms(listening ? 2300 : 3800);
    }
};

template <class WebSocket>
inline string converse(WebSocket &ws, const string &initial, const string &pcm, const string &jpeg,
                       Time deadline) {
    Conversation state;
    string event;
    while (!state.live) {
        require(ws.receive(event, deadline), "O5 initialization timeout");
        if (state.event(event))
            ws.send(initial);
    }
    const auto image = b64(jpeg);
    size_t offset = 0;
    auto next = Clock::now();
    // Precede the synthetic utterance with 200 ms of silence, then pace
    // exact 16,000-sample units and one optional image per second.
    string input(6400, '\0');
    input += pcm;
    while (Clock::now() < deadline) {
        const auto now = Clock::now();
        if (offset >= input.size() && state.complete(now)) {
            const auto a = state.answer.find_first_not_of(" \r\n\t");
            require(a != string::npos, "O5 empty text");
            return state.answer.substr(a, state.answer.find_last_not_of(" \r\n\t") - a + 1);
        }
        if (now >= next) {
            ws.send(unit(input, offset, image));
            offset += 32000;
            next = std::max(next + Ms(1000), Clock::now() + Ms(100));
        }
        auto wake = std::min(next, deadline);
        if (!state.answer.empty() && offset >= input.size())
            wake = std::min(wake, state.last_text + Ms(state.listening ? 2300 : 3800));
        if (ws.receive(event, wake))
            state.event(event);
    }
    // A truncated answer must not be forwarded as an instruction.
    throw std::runtime_error("O5 no complete text before deadline");
}

inline void validate(const string &key, const string &pcm, const string &jpeg, const string &prompt) {
    require(key.size() >= 8 && key.size() < 2048 &&
                std::all_of(key.begin(), key.end(), [](unsigned char c) { return c > 32 && c < 127; }),
            "O5 key format");
    require(!pcm.empty() && pcm.size() % 2 == 0 && pcm.size() <= 32000 * 12, "O5 PCM16 mono 16 kHz");
    require(jpeg.empty() ||
                (jpeg.size() >= 4 && jpeg.size() <= 128 * 1024 && jpeg.compare(0, 2, "\xff\xd8") == 0 &&
                 jpeg.compare(jpeg.size() - 2, 2, "\xff\xd9") == 0),
            "O5 JPEG format");
    require(!prompt.empty() && prompt.size() <= 8192 && prompt.find('\0') == string::npos, "O5 prompt");
}
} // namespace o5_detail

// Returns only O5's own reply text. Caller supplies the personal MAP key,
// raw S16_LE mono 16 kHz audio and optionally one synthetic JPEG (no URI).
inline std::string listen(const std::string &key, const std::string &pcm16khz, const std::string &jpeg,
                          const std::string &prompt) {
    namespace o = o5_detail;
    const auto deadline = o::Clock::now() + o::Ms(24700);
    o::validate(key, pcm16khz, jpeg, prompt);
    auto initial = o::init(prompt);
    o::Transport io(deadline);
    o::Socket<o::Transport> ws(io, deadline);
    ws.upgrade(key, !jpeg.empty());
    try {
        auto answer = o::converse(ws, initial, pcm16khz, jpeg, deadline);
        ws.close();
        return answer;
    } catch (...) {
        ws.close();
        throw;
    }
}
} // namespace goflow
