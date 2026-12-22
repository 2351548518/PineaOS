"""OS04D10 companion only. One isolated change per child process.

From the staged MiniCPM_Go directory:
g++ -std=c++17 -Wall -Werror -O2 -fPIC -shared -I../../msp tests/isp_focus24.cpp \
    -o tests/libisp_focus24.so -L/opt/lib -lax_proton -Wl,-z,relro,-z,now -s
python3 -IBu tests/isp_focus24.py --idle-camera base noaf cpu0 cpu1 base

af=1 means AF statistics are enabled. An ISP CPU mask of 3 allows both
cores, 1 only CPU0, 2 only CPU1. No scheduling class/priority/IRQ changes.
"""
from pathlib import Path
import ctypes as ct
import os
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import isp_interval24 as trial

MODES = {"base": None, "noaf": "noaf", "cpu0": 0, "cpu1": 1}


class Focus:
    def __init__(self):
        library = HERE.with_name("libisp_focus24.so")
        for path in (library.parent, library):
            assert path.resolve(strict=True) == path
            assert path.stat().st_uid == 0 and not path.stat().st_mode & 0o022
        self.lib = ct.CDLL(str(library))
        for fn in (self.lib.af24_read, self.lib.af24_disable, self.lib.af24_restore):
            fn.argtypes = []
            fn.restype = ct.c_int
        self.tid = int(trial.isp_thread().name)
        self.allowed = os.sched_getaffinity(self.tid)
        self.original = self.read()
        self.rc = 0
        self.restore_affinity = False
        self.restore_af = False

    def read(self):
        enabled = self.lib.af24_read()
        if enabled not in (0, 1):
            raise RuntimeError("AF parameter unavailable")
        mask = sum(1 << n for n in os.sched_getaffinity(self.tid))
        return f"af{enabled}:mask{mask}"

    def apply(self, requested):
        if requested is None:
            return
        if requested == "noaf":
            if self.original.startswith("af1:"):
                self.restore_af = True
                self.rc = self.lib.af24_disable()
        else:
            assert requested in (0, 1)
            if requested not in self.allowed:
                self.rc = -1
                return
            self.restore_affinity = True
            try:
                os.sched_setaffinity(self.tid, {requested})
            except OSError as err:
                self.rc = -err.errno

    def restore(self):
        assert not (self.restore_af and self.restore_affinity)
        if self.restore_affinity:
            if os.sched_getaffinity(self.tid) != self.allowed:
                os.sched_setaffinity(self.tid, self.allowed)
        if self.restore_af:
            rc = self.lib.af24_restore()
            if rc != 0 and self.rc == 0:
                return False
        return self.read() == self.original


if __name__ == "__main__":
    trial.main(HERE, MODES, Focus, "FOCUS24", "af_mask")
