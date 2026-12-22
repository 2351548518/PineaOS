"""ctypes bridge to the co-installed Rust foreground transaction core."""

import ctypes as C
from pathlib import Path

_lib = C.CDLL(str(Path(__file__).resolve().with_name("libgo_harness.so")))
_P, _S, _N, _T, _I = C.c_void_p, C.c_char_p, C.c_size_t, C.c_uint64, C.c_int32
for name, args, result in (
    ("gh_abi", (), C.c_uint32),
    ("gh_new", (_S, _N, _T), _P),
    ("gh_current", (_P, C.c_uint32), _I),
    ("gh_begin", (_P, _T), _I),
    ("gh_ack", (_P, _S, _N, _T), _I),
    ("gh_status", (_P, _T), _I),
    ("gh_cancel", (_P,), None),
    ("gh_free", (_P,), None),
):
    fn = getattr(_lib, name)
    fn.argtypes, fn.restype = args, result
if _lib.gh_abi() != 1:
    raise RuntimeError("Unexpected foreground transaction ABI")


def _ms(value):
    if type(value) is not int or not 0 <= value <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("Expected monotonic milliseconds")
    return value


class Runner:
    """One bounded, single-use plan. Negative return values indicate failure."""

    __slots__ = ("_handle",)

    def __init__(self, steps, start_ms):
        if (
            not isinstance(steps, (list, tuple))
            or not 2 <= len(steps) <= 8
            or any(type(x) is not str or not 1 <= len(x) <= 14 or "," in x for x in steps)
        ):
            raise ValueError("Invalid steps")
        raw = ",".join(steps).encode("ascii")
        self._handle = _lib.gh_new(raw, len(raw), _ms(start_ms))
        if not self._handle:
            raise ValueError("Invalid or unavailable foreground plan")

    def current(self, offset=0):
        if type(offset) is not int or not 0 <= offset < 8:
            return -1
        return _lib.gh_current(self._handle, offset)

    def begin(self, now_ms):
        return _lib.gh_begin(self._handle, _ms(now_ms))

    def ack(self, name, now_ms):
        raw = (
            name.encode("ascii")
            if type(name) is str and name.isascii() and 1 <= len(name) <= 14
            else b""
        )
        return _lib.gh_ack(self._handle, raw, len(raw), _ms(now_ms))

    def status(self, now_ms):
        return _lib.gh_status(self._handle, _ms(now_ms))

    def cancel(self):
        _lib.gh_cancel(self._handle)

    def close(self, _free=_lib.gh_free):
        h = getattr(self, "_handle", None)
        if h is not None:
            self._handle = None
            _free(h)

    __del__ = close
