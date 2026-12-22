#ifndef PINEA_WM26_H
#define PINEA_WM26_H

#include <stdint.h>

#if defined(_WIN32)
#define PINEA_WM_API __declspec(dllexport)
#else
#define PINEA_WM_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

/*
 * The renderer owns one display and serializes these calls on its UI thread.
 * Tokens belong to a binding, never to an app id. The host owns all buffers.
 * This API does not issue any display operation or keep any image pointers.
 */
enum pinea_wm_owner { PINEA_WM_HOME = 0, PINEA_WM_CLIENT = 1, PINEA_WM_SYSTEM = 2 };
enum pinea_wm_action {
    PINEA_WM_REJECT = -1, /* Stale or invalid. Do not touch the live buffer. */
    PINEA_WM_HOLD = 0,    /* Frame: cache latest and ACK. Panel: no repaint. */
    PINEA_WM_PRESENT = 1  /* Send latest base frame to the primary plane. */
};

/* A successful bind retires the previous token and its entire pending state.
 * Returns zero for an invalid kind. Release the previous overlay before bind. */
PINEA_WM_API uint64_t pinea_wm_bind(int kind);

/* Set the intended overlay state BEFORE exposing any newly visible pixels.
 * Rows are in logical screen coordinates [0,480]. Plane is 1 for hardware,
 * 0 for software. On PRESENT replay the cached base through the normal frame
 * path before unveiling the bottom layer. If hardware fails, set plane=0
 * for this token and draw the software composite, without rebinding.
 */
PINEA_WM_API int pinea_wm_panel(uint64_t token, int rows, int plane);

/* Called on ordinary primary frames, never on software-composited panel
 * submissions. HOLD still requires an ACK to keep the producer unblocked. */
PINEA_WM_API int pinea_wm_frame(uint64_t token);

enum pinea_wm_counter {
    PINEA_WM_BINDINGS = 0,
    PINEA_WM_SENT,
    PINEA_WM_HELD,
    PINEA_WM_REPLAYS,
    PINEA_WM_REJECTED,
    PINEA_WM_ROWS,
    PINEA_WM_OWNER
};
/* Observes decisions only. Unsupported indices return zero. */
PINEA_WM_API uint64_t pinea_wm_count(int index);

#ifdef __cplusplus
}
#endif

#endif
