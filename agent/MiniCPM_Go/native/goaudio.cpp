// Duplex 20 ms PCM pump. Only the audio thread touches ALSA and SpeexDSP.
// No files, sockets or cloud state. One capture frame clocks one render frame.
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#ifndef GO_AUDIO_STREAM_TEST
#include <alsa/asoundlib.h>
#include <speex/speex_echo.h>
#include <speex/speex_preprocess.h>
#include <speex/speex_resampler.h>
#include <mutex>
#include <thread>
#endif
namespace {
using sample = int16_t;
constexpr int C = 320, P = 480, A = C * 2;
#ifndef GO_AUDIO_STREAM_TEST
struct Filter {
    SpeexEchoState *e = speex_echo_state_init(C, C * 10);
    SpeexPreprocessState *pre = speex_preprocess_state_init(C, 16000);
    int error = 0;
    SpeexResamplerState *rate = speex_resampler_init(1, 24000, 16000, 4, &error);
    bool ready = false;
    // The on-board speaker is much louder at the mic than quiet PCM at
    // the mixer. Normalize only the reference (not the speaker or user).
    int gain = 32;
    Filter() {
        if (!e || !pre || !rate || error)
            return;
        int hz = 16000, denoise = 1, atten = -36, near = -10, floor = -9;
        ready = speex_echo_ctl(e, SPEEX_ECHO_SET_SAMPLING_RATE, &hz) == 0 &&
                speex_preprocess_ctl(pre, SPEEX_PREPROCESS_SET_ECHO_STATE, e) == 0 &&
                speex_preprocess_ctl(pre, SPEEX_PREPROCESS_SET_DENOISE, &denoise) == 0 &&
                speex_preprocess_ctl(pre, SPEEX_PREPROCESS_SET_NOISE_SUPPRESS, &floor) == 0 &&
                speex_preprocess_ctl(pre, SPEEX_PREPROCESS_SET_ECHO_SUPPRESS, &atten) == 0 &&
                speex_preprocess_ctl(pre, SPEEX_PREPROCESS_SET_ECHO_SUPPRESS_ACTIVE, &near) == 0;
    }
    ~Filter() {
        if (pre)
            speex_preprocess_state_destroy(pre);
        if (e)
            speex_echo_state_destroy(e);
        if (rate)
            speex_resampler_destroy(rate);
    }
    void reset() {
        gain = 32;
        speex_echo_state_reset(e);
        speex_resampler_reset_mem(rate);
    }
    bool step(const sample *mic, const sample *play, sample *out) {
        sample ref[C] = {};
        spx_uint32_t in = P, n = C;
        if (speex_resampler_process_int(rate, 0, play, &in, ref, &n) != 0 || in != P || n != C)
            return false;
        int peak = 0;
        for (auto x : ref)
            peak = std::max(peak, std::abs(int(x)));
        gain = std::min(gain, std::max(1, 30000 / std::max(1, peak)));
        if (gain > 1)
            for (auto &x : ref)
                x = sample(int(x) * gain);
        speex_echo_cancellation(e, mic, ref, out);
        speex_preprocess_run(pre, out);
        return true;
    }
};
#endif
template <size_t N> struct Ring {
    std::array<sample, N> v{};
    size_t pos = 0, len = 0;
    void clear() {
        pos = len = 0;
    }
    void drop(size_t n) {
        pos = (pos + n) % N;
        len -= n;
    }
    bool push(const sample *p, size_t n) {
        if (n > N - len)
            return false;
        size_t a = (pos + len) % N, b = std::min(N - a, n);
        std::copy_n(p, b, v.data() + a);
        std::copy_n(p + b, n - b, v.data());
        len += n;
        return true;
    }
    size_t take(sample *p, size_t n) {
        n = std::min(len, n);
        size_t b = std::min(N - pos, n);
        std::copy_n(v.data() + pos, b, p);
        std::copy_n(v.data(), n - b, p + b);
        drop(n);
        return n;
    }
};

// The O5 server can send an entire second of audio in one message. Starting
// playback just because a packet contains 1 s of PCM leaves no time for the
// *next* message to be late. Hold a small amount of wall-clock time at the
// beginning of a burst. Release early if the next unit is already here.
struct Playout {
    static constexpr int initial = 11, limit = 18, short_gap = 15;
    Ring<24000 * 4> queue;
    int delay = initial, waiting = 0, gap = 0, stable = 0, refills = 0;
    bool playing = false;
    void clear() {
        queue.clear();
        waiting = gap = stable = 0;
        playing = false;
    }
    size_t frame(sample *dst) {
        if (!queue.len) {
            if (playing && ++gap > short_gap) {
                playing = false;
                gap = waiting = stable = 0;
            }
            return 0;
        }
        if (!playing) {
            // A short, final answer must also start without waiting for data
            // that may never come. Never delay more than 'delay' ticks.
            if (queue.len < size_t(24000 + P * delay) && waiting++ < delay)
                return 0;
            playing = true;
            waiting = 0;
        }
        if (gap) {
            // Resume immediately. Apply extra headroom only to future starts,
            // and do not count a naturally finished reply as an underrun.
            delay = std::min(limit, delay + gap + 1);
            ++refills;
            gap = stable = 0;
        }
        if (++stable >= 150) {
            delay = std::max(initial, delay - 1);
            stable = 0;
        }
        return queue.take(dst, P);
    }
};

// ALSA performs the actual attenuation. Only the echo reference and the
// output meter use this copy of the gain. Never attenuate playback twice.
int gain_q15(int level) {
    if (level <= 0)
        return 0;
    if (level >= 100)
        return 32768;
    return int(std::lround(32768. * std::pow(10., (level - 100) * .48 / 20.)));
}
struct Audibility {
    std::array<int, 5> recent{};
    int pos = 0, pending = 0;
    void clear() {
        recent.fill(0);
        pos = pending = 0;
    }
    int update(sample *sent, size_t n, int gain, int delay) {
        pending = std::max(0, pending - P);
        int rms = 0;
        if (n) {
            pending = std::max(0, delay - P + int(n));
            uint64_t sum = 0;
            for (size_t i = 0; i < n; ++i) {
                int x = int(sent[i]) * gain / 32768;
                sent[i] = sample(x);
                sum += x * x;
            }
            rms = std::min(32767, int(std::sqrt(double(sum) / P)));
        }
        recent[pos] = rms;
        pos = (pos + 1) % int(recent.size());
        return *std::max_element(recent.begin(), recent.end());
    }
};
#ifndef GO_AUDIO_STREAM_TEST
struct Mixer {
    snd_ctl_t *ctl = nullptr;
    snd_ctl_elem_value_t *item = nullptr;
    int gain = 32768, level = 100, skip = 0;
    Mixer() {
        if (snd_ctl_open(&ctl, "hw:0", SND_CTL_NONBLOCK) < 0) {
            ctl = nullptr;
            return;
        }
        if (snd_ctl_elem_value_malloc(&item) < 0) {
            item = nullptr;
            return;
        }
        snd_ctl_elem_value_set_interface(item, SND_CTL_ELEM_IFACE_MIXER);
        snd_ctl_elem_value_set_name(item, "Pinea Speaker");
    }
    ~Mixer() {
        if (item)
            snd_ctl_elem_value_free(item);
        if (ctl)
            snd_ctl_close(ctl);
    }
    int read(bool first) {
        // Older installations without the software mixer keep unity gain.
        if (!item || (!first && skip-- > 0))
            return gain;
        skip = 4;
        if (snd_ctl_elem_read(ctl, item) < 0)
            return gain;
        int v = int(snd_ctl_elem_value_get_integer(item, 0));
        if (v != level && v >= 0 && v <= 100) {
            level = v;
            gain = gain_q15(v);
        }
        return gain;
    }
};
bool configure(snd_pcm_t **dev, bool input) {
    if (snd_pcm_open(dev, input ? "hw:0,0" : "plughw:0,1",
                     input ? SND_PCM_STREAM_CAPTURE : SND_PCM_STREAM_PLAYBACK, SND_PCM_NONBLOCK) < 0)
        return false;
    snd_pcm_hw_params_t *hw;
    snd_pcm_hw_params_alloca(&hw);
    unsigned rate = input ? 16000 : 24000;
    snd_pcm_uframes_t period = input ? A : P, buffer = period * (input ? 16 : 10);
    if (snd_pcm_hw_params_any(*dev, hw) < 0 ||
        snd_pcm_hw_params_set_access(*dev, hw, SND_PCM_ACCESS_RW_INTERLEAVED) < 0 ||
        snd_pcm_hw_params_set_format(*dev, hw, SND_PCM_FORMAT_S16_LE) < 0 ||
        snd_pcm_hw_params_set_channels(*dev, hw, input ? 2 : 1) < 0 ||
        snd_pcm_hw_params_set_rate(*dev, hw, rate, 0) < 0 ||
        snd_pcm_hw_params_set_period_size_near(*dev, hw, &period, nullptr) < 0 ||
        snd_pcm_hw_params_set_buffer_size_near(*dev, hw, &buffer) < 0 ||
        snd_pcm_hw_params(*dev, hw) < 0)
        return false;
    if (input)
        return true;
    snd_pcm_sw_params_t *params;
    snd_pcm_sw_params_alloca(&params);
    return snd_pcm_sw_params_current(*dev, params) >= 0 &&
           snd_pcm_sw_params_set_start_threshold(*dev, params, 3 * P) >= 0 &&
           snd_pcm_sw_params(*dev, params) >= 0;
}
struct Duplex {
    Filter dsp;
    Ring<16000 * 2> in;
    Playout out;
    std::mutex lock;
    std::atomic<bool> stop{false}, cut{false};
    std::atomic<int> failed{0}, xruns{0}, drops{0}, frames{0}, rec_xruns{0};
    std::atomic<int> speaker_rms{0};
    int device_pending = 0;
    snd_pcm_t *mic = nullptr, *spk = nullptr;
    std::thread thread;
    // Enabled only by the short acoustic probe. Never export raw samples.
    bool meter = false;
    uint64_t before = 0, after = 0, measured = 0;
    void energy(const sample *raw, const sample *clean) {
        if (!meter)
            return;
        for (int i = 0; i < C; ++i) {
            before += int(raw[i]) * raw[i];
            after += int(clean[i]) * clean[i];
        }
        measured += C;
    }
    ~Duplex() {
        stop = true;
        if (thread.joinable())
            thread.join();
        if (spk) {
            snd_pcm_drop(spk);
            snd_pcm_close(spk);
        }
        if (mic)
            snd_pcm_close(mic);
    }
    void run() {
        int captured = 0, tail = 0;
        bool output = false;
        Audibility audible;
        Mixer mixer;
        sample raw[C], actual[2 * A], clean[C];
        while (!stop) {
            auto got = snd_pcm_readi(mic, actual + captured * 2, A - captured);
            if (got == -EAGAIN || got == 0) {
                snd_pcm_wait(mic, 30);
                continue;
            }
            if (got < 0) {
                if (got != -EPIPE || snd_pcm_prepare(mic) < 0 || snd_pcm_start(mic) < 0) {
                    failed = 1;
                    return;
                }
#ifdef GO_TRACE
                fprintf(stderr, "capture xrun frame=%d\n", frames.load());
#endif
                ++xruns;
                ++rec_xruns;
                captured = 0;
                dsp.reset();
                continue;
            }
            captured += got;
            if (captured < A)
                continue;
            captured = 0;
            // Firmware 1.1.12 exposes two DMA stereo frames per sample
            // instant. The second frame is a zero-filled TDM slot.
            for (int i = 0; i < C; ++i) {
                if (actual[4 * i + 2] || actual[4 * i + 3]) {
                    failed = 4;
                    return;
                }
                raw[i] = sample((int(actual[4 * i]) + actual[4 * i + 1]) / 2);
            }
            sample sent[P] = {};
            size_t n = 0;
            bool flush;
            {
                std::lock_guard<std::mutex> g(lock);
                flush = cut.exchange(false);
                n = out.frame(sent);
            }
            if (flush) {
                // Discard audio already enqueued in ALSA as well. A second
                // interruption during this operation is handled next tick.
                if (output) {
                    snd_pcm_drop(spk);
                    if (snd_pcm_prepare(spk) < 0) {
                        failed = 2;
                        return;
                    }
                }
                output = false;
                tail = 0;
                audible.clear();
                dsp.reset();
            }
            int gain = 32768;
            if (n) {
                gain = mixer.read(!tail);
                if (!tail)
                    dsp.gain = 32;
                output = true;
                tail = 18;
            }
            int delay = 0;
            if (output) {
#ifdef GO_TRACE
                auto t0 = std::chrono::steady_clock::now();
#endif
                int written = 0, tries = 0;
                while (!stop && !cut && written < P && ++tries <= 6) {
                    auto count = snd_pcm_writei(spk, sent + written, P - written);
                    if (count > 0) {
                        written += count;
                        continue;
                    }
                    if (count == -EAGAIN || !count) {
                        snd_pcm_wait(spk, 5);
                        continue;
                    }
                    if (count != -EPIPE || snd_pcm_prepare(spk) < 0) {
                        failed = 2;
                        return;
                    }
                    ++xruns;
                    dsp.reset();
                }
#ifdef GO_TRACE
                auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
                                   std::chrono::steady_clock::now() - t0)
                                   .count();
                if (elapsed > 15 || written < P)
                    fprintf(stderr, "write %ld ms, frame=%d written=%d\n", elapsed, frames.load(),
                            written);
#endif
                if (written < P) {
                    if (!cut && !stop)
                        ++drops;
                    std::fill(sent + written, sent + P, 0);
                    n = std::min(n, size_t(written));
                }
                if (n) {
                    snd_pcm_sframes_t queued = 0;
                    delay = (snd_pcm_delay(spk, &queued) == 0 && queued >= 0 && queued <= P * 10)
                                ? int(queued)
                                : 3 * P;
                }
            }
            int rms = audible.update(sent, n, gain, delay);
            if (tail > 0) {
                if (!dsp.step(raw, sent, clean)) {
                    failed = 3;
                    return;
                }
                --tail;
            } else
                std::copy_n(raw, C, clean);
            {
                std::lock_guard<std::mutex> g(lock);
                if (!cut) {
                    device_pending = audible.pending;
                    speaker_rms = rms;
                }
                energy(raw, clean);
                if (!in.push(clean, C)) {
                    in.drop(C);
                    in.push(clean, C);
                    ++drops;
                }
            }
            ++frames;
        }
    }
};
#endif
} // namespace
#ifndef GO_AUDIO_STREAM_TEST
extern "C" {
int go_audio_version() {
    return 2;
}
void *go_filter() {
    auto *f = new (std::nothrow) Filter;
    if (f && !f->ready) {
        delete f;
        return nullptr;
    }
    return f;
}
int go_step(Filter *f, const sample *m, const sample *p, sample *r) {
    return f->step(m, p, r);
}
void go_free_filter(Filter *f) {
    delete f;
}
void *go_open() {
    auto *d = new (std::nothrow) Duplex;
    if (!d)
        return nullptr;
    if (!d->dsp.ready || !configure(&d->spk, false) || !configure(&d->mic, true) ||
        snd_pcm_start(d->mic) < 0) {
        delete d;
        return nullptr;
    }
    try {
        d->thread = std::thread(&Duplex::run, d);
    } catch (...) {
        delete d;
        return nullptr;
    }
    return d;
}
void go_close(Duplex *d) {
    delete d;
}
void go_meter(Duplex *d, int enabled, uint64_t *stats) {
    std::lock_guard<std::mutex> g(d->lock);
    stats[0] = d->before;
    stats[1] = d->after;
    stats[2] = d->measured;
    d->before = d->after = d->measured = 0;
    d->meter = enabled != 0;
}
int go_push(Duplex *d, const sample *p, int n) {
    if (n < 1 || n > 24000 * 4)
        return -4;
    if (int e = d->failed)
        return -e;
    std::lock_guard<std::mutex> g(d->lock);
    return d->out.queue.push(p, n);
}
int go_pull(Duplex *d, sample *p) {
    if (int e = d->failed)
        return -e;
    std::lock_guard<std::mutex> g(d->lock);
    if (d->in.len < 1600)
        return 0;
    d->in.take(p, 1600);
    return 1;
}
void go_interrupt(Duplex *d) {
    std::lock_guard<std::mutex> g(d->lock);
    d->out.clear();
    d->device_pending = 0;
    d->speaker_rms = 0;
    d->cut = true;
}
int go_stat(Duplex *d, int i) {
    switch (i) {
        case 0:
            return d->frames.load();
        case 1:
            return d->xruns.load();
        case 2:
            return d->drops.load();
        case 3:
            return d->rec_xruns.load();
        case 7:
            return d->speaker_rms.load();
    }
    std::lock_guard<std::mutex> g(d->lock);
    switch (i) {
        case 4:
            return int(d->out.queue.len) + d->device_pending;
        case 5:
            return d->out.refills;
        case 6:
            return d->out.delay * 20;
        default:
            return 0;
    }
}
}
#endif
