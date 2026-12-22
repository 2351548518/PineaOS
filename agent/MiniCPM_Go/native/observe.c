/* MaixCAM2 1.1.12. A single lease of the video layer, no output mode changes.
   The caller must hold a short, foreground-bound screen task. Never return
   device pointers to Python. No global or persistent capture buffer. */
#include <stdint.h>
#include <string.h>
#include "ax_vo_api.h"
#define WIDTH 480u
#define HEIGHT 640u
#define N (WIDTH * HEIGHT)
static int active;

int observe_open(void) {
    if (active || AX_SYS_Init())
        return -1;
    if (AX_VO_Init()) {
        AX_SYS_Deinit();
        return -2;
    }
    active = 1;
    return 0;
}

int observe_frame(unsigned char *out, unsigned int length) {
    if (!active || length != N || !out)
        return -1;
    AX_VIDEO_FRAME_T f = {0};
    if (AX_VO_GetLayerFrame(0, &f, 65))
        return -2;
    int result = -3;
    if (f.u32Width == WIDTH && f.u32Height == HEIGHT && f.enImgFormat == AX_FORMAT_YUV420_SEMIPLANAR &&
        f.u32PicStride[0] == WIDTH && f.u64PhyAddr[0] && (!f.u32FrameSize || f.u32FrameSize >= N)) {
        unsigned char *y = AX_SYS_Mmap(f.u64PhyAddr[0], N);
        if (y && y != (void *)-1) {
            memcpy(out, y, N);
            result = AX_SYS_Munmap(y, N) ? -5 : 0;
        } else
            result = -4;
    }
    if (AX_VO_ReleaseLayerFrame(0, &f))
        return -6;
    return result;
}

void observe_close(void) {
    if (active) {
        AX_VO_Deinit();
        AX_SYS_Deinit();
        active = 0;
    }
}
