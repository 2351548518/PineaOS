// Offline playout and echo-reference checks. No PCM open, microphone or network.
// g++ -O2 -std=c++17 tests/goaudio_stream.cpp -o /tmp/goaudio_stream44
#define GO_AUDIO_STREAM_TEST
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../native/goaudio.cpp"
#include <cassert>
#include <cstdio>

namespace {
void enqueue(Playout &p, int frames, int16_t marker) {
    std::array<sample, P> packet;
    packet.fill(marker);
    for (int i = 0; i < frames; ++i)
        assert(p.queue.push(packet.data(), P));
}
void jitter() {
    // A 1 s packet arrives up to 120 ms late. Validate every marker, including
    // inter-packet boundaries and the final frame, not just the output count.
    Playout p;
    const int arrival[] = {0, 56, 101, 156, 203, 252};
    size_t next = 0;
    for (int t = 0; t < 340; ++t) {
        if (next < 6 && t == arrival[next]) {
            enqueue(p, 50, int16_t(next + 1));
            ++next;
        }
        sample dst[P]{};
        auto count = p.frame(dst);
        bool voice = t >= Playout::initial && t < 300 + Playout::initial;
        assert(count == size_t(voice ? P : 0));
        for (auto x : dst)
            assert(x == (voice ? 1 + (t - Playout::initial) / 50 : 0));
    }
    assert(!p.playing && !p.queue.len && !p.refills);
    std::puts("PASS 300 consecutive 20 ms frames, 1 s packets, 120 ms late arrivals");
}
void chunks() {
    Playout p;
    // Irregular 1..N sample boundaries may straddle a 20 ms output frame.
    for (int t = 0; t < 80 + Playout::initial; ++t) {
        sample dst[P]{};
        if (t < 80) {
            std::array<sample, P> packet;
            packet.fill(sample(t + 1));
            int half = 31 + t;
            assert(p.queue.push(packet.data(), half));
            assert(p.queue.push(packet.data() + half, P - half));
        }
        auto count = p.frame(dst);
        if (t < Playout::initial) {
            assert(!count);
            continue;
        }
        assert(count == P);
        for (auto x : dst)
            assert(x == t + 1 - Playout::initial);
    }
    p.clear();
    sample tiny[] = {50, 100, 150}, dst[P]{};
    assert(p.queue.push(tiny, 3));
    for (int i = 0; i < Playout::initial; ++i)
        assert(p.frame(dst) == 0);
    assert(p.frame(dst) == 3 && dst[0] == 50 && dst[2] == 150);
    assert(!p.queue.len);
    std::puts("PASS arbitrary sample boundaries, short final answer and bounded startup");
}
void measured() {
    // Preserve just the real packet timings and durations, never the audio.
    const int first[] = {0, 1020, 2150, 2870, 4000, 4920};
    const int second[] = {0, 820, 1740, 2880, 3690, 4830, 5530};
    for (int turn = 0; turn < 2; ++turn) {
        const int *times = turn ? second : first;
        int n = turn ? 7 : 6, last = turn ? 26 : 54;
        int length = (n - 1) * 50 + last;
        for (int phase = 0; phase < 20; ++phase) {
            Playout p;
            int next = 0, heard = 0, legacy = 0, legacyGap = 0;
            for (int tick = 0; tick < length + 32; ++tick) {
                if (next < n && times[next] <= tick * 20 + phase) {
                    const int frames = next + 1 == n ? last : 50;
                    enqueue(p, frames, sample(next + 1));
                    legacy += frames;
                    ++next;
                }
                // The old pump consumes one frame every tick, even at start.
                if (legacy)
                    --legacy;
                else if (next < n)
                    ++legacyGap;
                sample dst[P]{};
                auto count = p.frame(dst);
                if (tick < Playout::initial || tick >= length + Playout::initial) {
                    assert(!count);
                    continue;
                }
                assert(count == P && dst[0] == std::min(heard / 50 + 1, n));
                ++heard;
            }
            assert(turn ? legacyGap == 0 : (legacyGap == 7 || legacyGap == 8));
            assert(heard == length && !p.refills);
        }
    }
    std::puts("PASS measured O5 timings, 20 phases, inserted silence 140-160 -> 0 ms and 0 -> 0 ms");
}
void interruptions() {
    Playout p;
    sample dst[P]{};
    // Two whole message units already available. Start immediately.
    enqueue(p, 100, 19);
    assert(p.frame(dst) == P && dst[0] == 19);
    p.clear();
    for (int i = 0; i < 20; ++i)
        assert(!p.frame(dst));
    assert(!p.playing && !p.queue.len && !p.refills);
    enqueue(p, 200, 20);
    assert(!p.queue.push(dst, 1)); // A full queue applies backpressure.
    for (int i = 0; i < 115; ++i)
        assert(p.frame(dst) == P && dst[P - 1] == 20);
    enqueue(p, 115, 21); // wrap across the end of the ring
    for (int i = 0; i < 200; ++i)
        assert(p.frame(dst) == P && dst[0] == (i < 85 ? 20 : 21));
    for (int i = 0; i < 4; ++i)
        assert(!p.frame(dst));
    enqueue(p, 1, 22);
    assert(p.frame(dst) == P && dst[0] == 22);
    assert(p.refills == 1 && p.delay == Playout::initial + 5);
    for (int i = 0; i < 10; ++i)
        assert(!p.frame(dst));
    enqueue(p, 1, 23);
    assert(p.frame(dst) == P && p.refills == 2 && p.delay == Playout::limit);
    for (int i = 0; i < 30; ++i)
        assert(!p.frame(dst));
    assert(!p.playing && p.refills == 2);
    enqueue(p, 1, 24);
    for (int i = 0; i < Playout::limit; ++i)
        assert(!p.frame(dst));
    assert(p.frame(dst) == P && dst[0] == 24);
    std::puts("PASS cut, bounded queue, wrap, refill, normal turn end and adaptive delay");
}
void reference() {
    Audibility meter;
    std::array<sample, P> v;
    v.fill(16000);
    assert(meter.update(v.data(), P, gain_q15(100), P * 3) == 16000);
    assert(meter.pending == P * 3 && v.front() == 16000);
    v.fill(0);
    for (int i = 0; i < 4; ++i)
        assert(meter.update(v.data(), 0, 0, 0) == 16000);
    assert(!meter.pending && !meter.update(v.data(), 0, 0, 0));
    v.fill(16000);
    int ref = meter.update(v.data(), P, gain_q15(50), P * 3);
    assert(ref > 990 && ref < 1020 && v[0] == ref);
    meter.clear();
    v.fill(-32768);
    assert(!meter.update(v.data(), P, gain_q15(0), P));
    for (auto x : v)
        assert(!x);
    v.fill(-32768);
    assert(meter.update(v.data(), P, gain_q15(100), P) == 32767);
    std::puts("PASS speaker RMS, pending count, software mute and echo reference at -24 dB");
}
} // namespace
int main() {
    jitter();
    measured();
    chunks();
    interruptions();
    reference();
}
