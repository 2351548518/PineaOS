#include "window_manager.h"

namespace {
constexpr int height = 480;

enum class Route : uint8_t {
    Primary,  // Uncovered, or behind a partially transparent hardware plane.
    Covered,  // A hardware plane masks every pixel.
    Composite // The software panel itself occupies the primary plane.
};

struct Manager {
    uint64_t generation = 0;
    uint64_t sent = 0, held = 0, replays = 0, rejected = 0;
    int owner = PINEA_WM_HOME;
    int rows = 0;
    Route route = Route::Primary;
    bool dirty = false;

    bool current(uint64_t token) const {
        return token != 0 && token == generation;
    }

    int reject() {
        ++rejected;
        return PINEA_WM_REJECT;
    }

    uint64_t bind(int kind) {
        if (kind < PINEA_WM_HOME || kind > PINEA_WM_SYSTEM || generation == UINT64_MAX) {
            ++rejected;
            return 0;
        }
        owner = kind;
        rows = 0;
        route = Route::Primary;
        dirty = false;
        return ++generation;
    }

    int frame(uint64_t token) {
        if (!current(token))
            return reject();
        if (route != Route::Primary) {
            // Coalesce any number of hidden frames. The host stores just the
            // most recent immutable frame and keeps ACKing the same client.
            dirty = true;
            ++held;
            return PINEA_WM_HOLD;
        }
        dirty = false;
        ++sent;
        return PINEA_WM_PRESENT;
    }

    int panel(uint64_t token, int visible, int hardware) {
        if (!current(token) || visible < 0 || visible > height || (hardware != 0 && hardware != 1))
            return reject();
        rows = visible;
        if (rows > 0 && !hardware) {
            // A software panel overwrites the primary plane even if the app
            // issued no frames. This also handles loss of the hardware lease.
            route = Route::Composite;
            dirty = true;
        } else if (rows == height) {
            route = Route::Covered;
        } else {
            route = Route::Primary;
            if (dirty) {
                // Do this on the *first* exposed row, not at the end of the
                // slide. A still app might never send another frame.
                dirty = false;
                ++replays;
                return PINEA_WM_PRESENT;
            }
        }
        return PINEA_WM_HOLD;
    }
};

// Only the renderer thread calls this policy. The VO worker owns no window
// state and never needs to acquire a mutex on the blocking scanout path.
Manager wm;
} // namespace

extern "C" uint64_t pinea_wm_bind(int kind) {
    return wm.bind(kind);
}
extern "C" int pinea_wm_panel(uint64_t token, int rows, int plane) {
    return wm.panel(token, rows, plane);
}
extern "C" int pinea_wm_frame(uint64_t token) {
    return wm.frame(token);
}
extern "C" uint64_t pinea_wm_count(int index) {
    switch (index) {
        case PINEA_WM_BINDINGS:
            return wm.generation;
        case PINEA_WM_SENT:
            return wm.sent;
        case PINEA_WM_HELD:
            return wm.held;
        case PINEA_WM_REPLAYS:
            return wm.replays;
        case PINEA_WM_REJECTED:
            return wm.rejected;
        case PINEA_WM_ROWS:
            return static_cast<uint64_t>(wm.rows);
        case PINEA_WM_OWNER:
            return static_cast<uint64_t>(wm.owner);
        default:
            return 0;
    }
}

#ifdef WM26_TEST
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <stdio.h>
int main() {
    assert(pinea_wm_frame(0) == -1);
    assert(pinea_wm_panel(0, 480, 1) == -1);
    uint64_t previous = 0;
    for (int kind = PINEA_WM_HOME; kind <= PINEA_WM_SYSTEM; ++kind) {
        uint64_t t = pinea_wm_bind(kind);
        assert(t && t != previous);
        assert(pinea_wm_count(PINEA_WM_OWNER) == static_cast<uint64_t>(kind));
        assert(pinea_wm_count(PINEA_WM_ROWS) == 0);
        assert(pinea_wm_frame(t) == 1);
        for (int r = 1; r < height; ++r) {
            assert(pinea_wm_panel(t, r, 1) == 0);
            assert(pinea_wm_frame(t) == 1);
        }
        assert(pinea_wm_panel(t, height, 1) == 0);
        // Clean hardware underneath. No duplicate work is needed.
        assert(pinea_wm_panel(t, height - 1, 1) == 0);
        assert(pinea_wm_panel(t, height, 1) == 0);
        for (int i = 0; i < 600; ++i)
            assert(pinea_wm_frame(t) == 0);
        assert(pinea_wm_panel(t, height, 1) == 0);
        assert(pinea_wm_panel(previous, 0, 0) == -1);
        assert(pinea_wm_frame(previous) == -1);
        assert(pinea_wm_panel(t, -1, 1) == -1);
        assert(pinea_wm_panel(t, height + 1, 0) == -1);
        assert(pinea_wm_panel(t, 1, 4) == -1);
        assert(pinea_wm_bind(7) == 0);
        assert(pinea_wm_count(PINEA_WM_ROWS) == height);
        assert(pinea_wm_panel(t, height - 1, 1) == 1);
        assert(pinea_wm_frame(t) == 1);
        assert(pinea_wm_panel(t, height - 2, 1) == 0);
        assert(pinea_wm_panel(t, 0, 0) == 0);

        for (int r = 1; r <= height; ++r) {
            assert(pinea_wm_panel(t, r, 0) == 0);
            assert(pinea_wm_frame(t) == 0);
        }
        assert(pinea_wm_panel(t, 0, 0) == 1);
        assert(pinea_wm_frame(t) == 1);
        assert(pinea_wm_panel(t, 281, 1) == 0);
        assert(pinea_wm_panel(t, 281, 0) == 0); // lease lost
        assert(pinea_wm_panel(t, height, 1) == 0);
        assert(pinea_wm_panel(t, 1, 1) == 1); // previously overwritten
        assert(pinea_wm_frame(t) == 1);
        assert(pinea_wm_panel(t, 1, 0) == 0);
        assert(pinea_wm_frame(t) == 0);
        previous = t;
        t = pinea_wm_bind(kind); // same app, new visit
        assert(t != previous && t != 0);
        assert(pinea_wm_panel(t, 0, 0) == 0); // old pending frame retired
        assert(pinea_wm_frame(previous) == -1);
        assert(pinea_wm_frame(t) == 1);
        previous = t;
    }
    assert(pinea_wm_count(PINEA_WM_BINDINGS) == 6);
    assert(pinea_wm_count(PINEA_WM_SENT) == 3 * (height + 4));
    assert(pinea_wm_count(PINEA_WM_HELD) == 3 * (600 + height + 1));
    assert(pinea_wm_count(PINEA_WM_REPLAYS) == 9);
    assert(pinea_wm_count(PINEA_WM_REJECTED) == 2 + 3 * 7);
    puts(
        "PASS wm26: 3 owner types, all row counts, frame coalescing, reveal, software handoff, stale bindings");
}
#endif
