"""A single edge contract for the 640x480 logical surface. Never retain coordinates after lift."""

native_edge = None
_ACTIONS = (None, "back", "home", "settings")


def reserved(x, y):
    return x < 22 or x >= 618 or y < 24 or y >= 456


def edge(x, y, dx, dy):
    if native_edge is not None:
        return _ACTIONS[native_edge(x, y, dx, dy)]
    if abs(dy) * 4 >= abs(dx) * 5:
        if y >= 456 and dy <= -58:
            return "home"
        if y < 24 and dy >= 58:
            return "settings"
    if abs(dx) * 4 >= abs(dy) * 5 and ((x < 22 and dx >= 60) or (x >= 618 and dx <= -60)):
        return "back"
    return None


def curtain(home, sheet, rows):
    """Composite just two contiguous RGB slices. No alpha loop or per-row Python."""
    if rows <= 0:
        return home
    if rows >= 480:
        return sheet
    at = rows * 640 * 3
    return b"".join((memoryview(sheet)[-at:], memoryview(home)[at:]))


class EdgeFilter:
    """Defer edge taps until lift so a system gesture cannot also press a button."""

    def __init__(self, navigate, forward=None):
        self.navigate = navigate
        self.forward = forward
        self.start = None
        self.end = None
        self.inside = False
        self.travel = 0

    def __call__(self, x, y, down):
        if down:
            if self.start is None and not self.inside:
                if reserved(x, y):
                    self.start = (x, y)
                else:
                    self.inside = True
            if self.start is not None:
                self.end = (x, y)
                self.travel = max(self.travel, abs(x - self.start[0]) + abs(y - self.start[1]))
                return 0, 0, 0
        else:
            self.inside = False
            if self.start is not None:
                a, b = self.start
                dx, dy = self.end[0] - a, self.end[1] - b
                self.start = self.end = None
                action = edge(a, b, dx, dy)
                travel, self.travel = self.travel, 0
                if action:
                    self.navigate(action)
                elif travel < 16:
                    # Next physical sample is the corresponding lift.
                    x, y, down = a, b, True
                if not down:
                    return 0, 0, 0
        return self.forward(x, y, down) if self.forward else (x, y, down)
