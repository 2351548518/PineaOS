/* The navigation reducer and event pump have no device or interpreter ABI.
   The host borrows frames for one draw and keeps all device handles. */
#ifndef PINEA_LOOP27_H
#define PINEA_LOOP27_H
#include <stdint.h>
#include <stdlib.h>
enum Flag27 {
    DOWN27 = 1,
    WAIT27 = 2,
    SETTINGS27 = 4,
    DRAG27 = 8,
    PULL27 = 16,
    RISING27 = 32,
    FEEDBACK27 = 64,
    CONTACT27 = 128,
    ARMED27 = 256
};
enum Action27 {
    IDLE27 = 1,
    LIFT27 = 2,
    BEGIN27 = 4,
    DRAG_TO27 = 8,
    PULL_TO27 = 16,
    RAISE27 = 32,
    HIGHLIGHT27 = 64,
    END27 = 128,
    SHADE_END27 = 256,
    RAISE_END27 = 512,
    COMMIT27 = 1024,
    SETTLE27 = 2048,
    REPAINT27 = 4096,
    RELEASE27 = 8192
};
typedef struct {
    int active, x, y, u, v, travel;
    double start;
} Path27;
typedef struct {
    int flags, x, y;
    double now;
} Point27;
typedef struct {
    int mask, x, y, dx, dy;
    double now, elapsed;
} Event27;
static int border27(int x, int y) {
    return x < 22 || x >= 618 || y < 24 || y >= 456;
}
static int nav27(int x, int y, int dx, int dy) {
    if (abs(dy) * 4 >= abs(dx) * 5) {
        if (y >= 456 && dy <= -58)
            return 2;
        if (y < 24 && dy >= 58)
            return 3;
    }
    return abs(dx) * 4 >= abs(dy) * 5 && ((x < 22 && dx >= 60) || (x >= 618 && dx <= -60));
}
static int bounded27(int v) {
    return v < -4096 ? -4096 : (v > 4096 ? 4096 : v);
}
static Event27 step27(Path27 *p, Point27 s) {
    Event27 e = {.now = s.now};
    const int flags = s.flags;
    if (!(flags & ARMED27))
        p->active = 0;
    if (flags & WAIT27) {
        p->active = 0;
        e.mask = LIFT27;
        return e;
    }
    if (flags & DOWN27) {
        const int x = bounded27(s.x), y = bounded27(s.y);
        const int edge = p->active ? border27(p->x, p->y) : (border27(x, y) && !(flags & CONTACT27));
        if (!p->active) {
            *p = (Path27){.active = 1, .x = x, .y = y, .start = s.now};
            e.mask = BEGIN27;
        }
        p->u = x;
        p->v = y;
        if (!edge)
            e.mask |= DRAG_TO27;
        else if (p->y < 24)
            e.mask |= PULL_TO27;
        else if (p->y >= 456 && (flags & SETTINGS27))
            e.mask |= RAISE27;
    } else if (!p->active) {
        e.mask = IDLE27;
        return e;
    }
    e.x = p->x;
    e.y = p->y;
    e.dx = p->u - p->x;
    e.dy = p->v - p->y;
    e.elapsed = s.now > p->start ? s.now - p->start : 0;
    int span = abs(e.dx) + abs(e.dy);
    if (flags & DOWN27) {
        if (span > p->travel)
            p->travel = span;
        if (span < 15)
            e.mask |= HIGHLIGHT27;
        return e;
    }
    int nav = nav27(e.x, e.y, e.dx, e.dy);
    e.mask = END27;
    if (flags & PULL27)
        e.mask |= SHADE_END27 | (nav == 3 ? COMMIT27 : 0);
    else if (flags & RISING27)
        e.mask |= RAISE_END27 | (nav == 2 ? COMMIT27 : 0);
    else if (border27(e.x, e.y) && p->travel >= 16 && !nav) {
        if (flags & FEEDBACK27)
            e.mask |= REPAINT27;
    } else if (flags & DRAG27)
        e.mask |= SETTLE27;
    else if (p->travel >= 38 && span < 38)
        e.mask |= REPAINT27;
    else {
        if ((flags & FEEDBACK27) && span >= 38)
            e.mask |= REPAINT27;
        e.mask |= RELEASE27;
    }
    *p = (Path27){0};
    return e;
}
typedef struct {
    void *context;
    int (*sample)(void *, Point27 *);
    int (*render)(void *, const Event27 *, int);
    void (*report)(void *, const uint64_t *);
} Driver27;
static int loop27(Driver27 *d) {
    Path27 track = {0};
    uint64_t counters[5] = {0};
    d->report(d->context, counters);
    for (;;) {
        Point27 point = {0};
        int status = d->sample(d->context, &point);
        if (status < 0)
            return -1;
        if (!status)
            return 0;
        if (status == 2)
            continue; /* sheet, pet or app consumed the event */
        Event27 event = step27(&track, point);
        counters[0]++;
        counters[1] += !!(event.mask & BEGIN27);
        counters[2] += !!(event.mask & END27);
        counters[3] += !!(event.mask & SETTLE27);
        counters[4] += !!(event.mask & RELEASE27);
        if ((event.mask & END27) || !(counters[0] & 31))
            d->report(d->context, counters);
        if (d->render(d->context, &event, point.flags & DOWN27) < 0)
            return -1;
    }
}
#endif
