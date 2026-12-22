"""Update only the renderer and its resources while the system session stays up."""

import os, signal, sys, subprocess
from pathlib import Path
from verify_buddy import maintenance
from activate import idle, wait_home
from migrate_session import LEGACY, UNIT, MANAGER, EXE, digest, place, require, verify, ctl


def refresh():
    require(
        LEGACY.is_symlink() and LEGACY.resolve() == UNIT and digest(MANAGER) == digest(EXE),
        "Unknown session",
    )
    with maintenance():
        prev = idle()
        owner = ctl("show", "pineadesk", "-p", "MainPID", "--value")
        place(False, system=True)
        subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).with_name("verify_artwork.py"))],
            check=True,
            timeout=30,
        )
        require(idle() == prev, "Wait for next normal launch")
        os.kill(prev[0], signal.SIGINT)
        verify(wait_home(prev))
        require(owner == ctl("show", "pineadesk", "-p", "MainPID", "--value"), "Session changed")


if __name__ == "__main__":
    refresh()
