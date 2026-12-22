// Read-only display inventory. The client never changes modes or touches pixels.
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <fcntl.h>
#include <linux/fb.h>
#include <xf86drm.h>
#include <xf86drmMode.h>
#include <time.h>
int main(void) {
    int fd = open("/dev/fb0", O_RDONLY | O_CLOEXEC);
    struct fb_var_screeninfo v;
    struct fb_fix_screeninfo f;
    if (fd >= 0 && !ioctl(fd, FBIOGET_VSCREENINFO, &v) && !ioctl(fd, FBIOGET_FSCREENINFO, &f))
        printf(
            "FB %.16s %ux%u virtual %ux%u pan %u,%u step %u,%u len %u pitch %u bpp %u RGBA %u:%u %u:%u %u:%u %u:%u\n",
            f.id, v.xres, v.yres, v.xres_virtual, v.yres_virtual, v.xoffset, v.yoffset, f.xpanstep,
            f.ypanstep, f.smem_len, f.line_length, v.bits_per_pixel, v.red.offset, v.red.length,
            v.green.offset, v.green.length, v.blue.offset, v.blue.length, v.transp.offset,
            v.transp.length);
    if (fd >= 0)
        close(fd);
    fd = open("/dev/dri/card0", O_RDONLY | O_CLOEXEC);
    if (fd < 0 || drmSetClientCap(fd, DRM_CLIENT_CAP_ATOMIC, 1))
        return 1;
    drmModePlaneRes *ps = drmModeGetPlaneResources(fd);
    if (!ps)
        return 2;
    for (unsigned i = 0; i < ps->count_planes; i++) {
        drmModePlane *p = drmModeGetPlane(fd, ps->planes[i]);
        if (!p)
            return 3;
        printf("plane %d crtc %d fmts:", p->plane_id, p->crtc_id);
        for (unsigned j = 0; j < p->count_formats; j++)
            printf(" %.4s", (char *)&p->formats[j]);
        puts("");
        drmModeObjectProperties *props =
            drmModeObjectGetProperties(fd, p->plane_id, DRM_MODE_OBJECT_PLANE);
        if (!props)
            return 4;
        for (unsigned k = 0; k < props->count_props; k++) {
            drmModePropertyRes *q = drmModeGetProperty(fd, props->props[k]);
            if (q) {
                printf(" %u=%s(%llu)", q->prop_id, q->name, (unsigned long long)props->prop_values[k]);
                drmModeFreeProperty(q);
            }
        }
        puts("");
        drmModeFreeObjectProperties(props);
        drmModeFreePlane(p);
    }
    drmModeFreePlaneResources(ps);
    for (int i = 0; i < 4; i++) {
        drmVBlank blank = {0};
        blank.request.type = DRM_VBLANK_RELATIVE;
        blank.request.sequence = 1;
        if (drmWaitVBlank(fd, &blank)) {
            perror("wait");
            break;
        }
        printf("Vblank %u %ld.%06ld\n", blank.reply.sequence, blank.reply.tval_sec,
               blank.reply.tval_usec);
    }
    close(fd);
}
