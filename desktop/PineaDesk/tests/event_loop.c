// Compile as plain C. No CPython or board headers for navigation tests.
#include <assert.h>
#include <stdio.h>
#include "../native/event_loop.h"

static Event27 feed(Path27 *p, int x, int y, int flags) {
    static double t;
    t += .02;
    Point27 point = {flags | (p->active ? ARMED27 : 0), x, y, t};
    return step27(p, point);
}
typedef struct {
    int sample_count, draws, reports;
} Test;
static int sample(void *context, Point27 *p) {
    Test *t = context;
    if (t->sample_count++ >= 4096)
        return 0;
    int down = t->sample_count % 2;
    *p = (Point27){down ? DOWN27 : ARMED27, 300, 225, t->sample_count * .1};
    return 1;
}
static int render(void *context, const Event27 *e, int down) {
    Test *t = context;
    ++t->draws;
    assert(e->mask & (down ? BEGIN27 : RELEASE27));
    assert(e->x == 300 && e->y == 225 && !e->dx && !e->dy);
    return 0;
}
static void report(void *ctx, const uint64_t *c) {
    Test *t = ctx;
    t->reports++;
    assert(c[0] == c[1] + c[2] && c[2] == c[4]);
}
int main(void) {
    Test t = {0};
    Driver27 d = {&t, sample, render, report};
    assert(loop27(&d) == 0 && t.draws == 4096 && t.reports == 2049);
    Path27 p = {0};
    assert(feed(&p, 0, 0, 0).mask == IDLE27);
    assert(feed(&p, 345, 156, DOWN27 | WAIT27).mask == LIFT27);
    assert(!p.active);
    for (int x = 0; x < 640; x++) {
        assert(feed(&p, x, 2, DOWN27).mask & PULL_TO27);
        feed(&p, x, 73, DOWN27);
        assert(feed(&p, 0, 0, PULL27).mask == (END27 | SHADE_END27 | COMMIT27));
        assert(feed(&p, x, 471, DOWN27 | SETTINGS27).mask & RAISE27);
        feed(&p, x, 16, DOWN27 | SETTINGS27);
        assert(feed(&p, 0, 0, RISING27).mask == (END27 | RAISE_END27 | COMMIT27));
    }
    for (int y = 24; y < 456; y++) {
        feed(&p, 2, y, DOWN27);
        feed(&p, 20, y, DOWN27);
        assert(feed(&p, 0, 0, FEEDBACK27).mask == (END27 | REPAINT27));
        feed(&p, 638, y, DOWN27);
        feed(&p, 446, y, DOWN27);
        assert(feed(&p, 0, 0, 0).mask == (END27 | RELEASE27));
        feed(&p, 550, y, DOWN27);
        assert(feed(&p, 45, y, DOWN27).mask == DRAG_TO27);
        assert(feed(&p, 0, 0, DRAG27).mask == (END27 | SETTLE27));
    }
    feed(&p, 222, 12, DOWN27);
    feed(&p, 225, 65, DOWN27);
    assert(feed(&p, 0, 0, PULL27).mask == (END27 | SHADE_END27));
    puts("PASS standalone native pump, 4096 events and 2576 edge/page paths");
}
