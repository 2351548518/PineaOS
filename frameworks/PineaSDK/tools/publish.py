"""Publish a staged release from an idle PineaDesk. Keep the preceding symlink intact on failure."""

from pathlib import Path
import os, sys, signal, tempfile

BASE = Path(__file__).resolve().parents[2]
DESK = BASE.parent / "desk"
sys.path[:0] = [str(DESK / "tools"), str(DESK / "app")]
from verify_buddy import maintenance
from activate import idle, wait_home
from install import APP, SRC, FILES, install, digest
from migrate_session import verify
from assemble import NAMES, sdk_sources, check_model_drivers
from session import SDK_ROOT as LIVE


def switch(path):
    ref = LIVE.with_name(".next-apps16")
    ref.symlink_to(path.name)
    os.replace(ref, LIVE)


def prepare_release():
    assert os.getuid() == 0 and __debug__
    candidate = (BASE / "candidate").resolve(strict=True)
    assert candidate.parent == BASE and candidate.name.startswith("apps-")
    assert {p.name for p in candidate.iterdir()} == {"sdk", *NAMES}
    # Both bridge and library must match this SDK staging tree before the
    # release may take ownership of the desktop.
    staged = sdk_sources(BASE / "PineaSDK/app", staged=True)
    check_model_drivers(BASE / "local_chat/app", candidate / "local_chat")
    sdk = candidate / "sdk"
    assert not sdk.is_symlink() and {p.name for p in sdk.iterdir()} == {p.name for p in staged}
    assert all(
        not (sdk / p.name).is_symlink()
        and (sdk / p.name).is_file()
        and digest(sdk / p.name) == digest(p)
        for p in staged
    )
    assert LIVE.parent.resolve() == LIVE.parent and not LIVE.parent.stat().st_mode & 0o022
    previous = None
    if LIVE.is_symlink():
        previous = LIVE.resolve(strict=True)
        assert previous.parent == LIVE.parent and previous.name.startswith("rust-")
    else:
        assert not LIVE.exists()
    dest = Path(tempfile.mkdtemp(dir=LIVE.parent, prefix="rust-"))
    for folder in candidate.iterdir():
        assert not folder.is_symlink()
        to = dest / folder.name
        to.mkdir()
        for src in folder.iterdir():
            assert src.is_file() and not src.is_symlink() and src.suffix in (".py", ".so")
            install(to / src.name, src.read_bytes())
            assert digest(src) == digest(to / src.name)
        # Keep explicit per-app rollbacks intact across an SDK update.
        if previous and (previous / folder.name / "disabled").is_file():
            install(to / "disabled", b"restored original\n")
    check_model_drivers(BASE / "local_chat/app", dest / "local_chat")
    dest.chmod(0o755)
    return previous, dest


def publish():
    previous, dest = prepare_release()
    shell = [
        "session.py",
        "client.py",
        "main.py",
        "routine.py",
        "exclusive_pet.py",
        "system_pages.py",
    ]
    assert all(name in shell or digest(APP / name) == digest(SRC / "app" / name) for name in FILES)
    for name in shell:
        assert not (APP / name).is_symlink()
        compile((SRC / "app" / name).read_bytes(), name, "exec")
    old = {k: (APP / k).read_bytes() for k in shell}
    with maintenance():
        before = idle()
        try:
            switch(dest)
            for name in shell:
                install(APP / name, (SRC / "app" / name).read_bytes())
            assert before == idle()
            os.kill(before[0], signal.SIGINT)
            verify(wait_home(before))
        except BaseException:
            for name, data in old.items():
                install(APP / name, data)
            if previous:
                switch(previous)
            elif LIVE.is_symlink() and LIVE.resolve() == dest:
                LIVE.unlink()
            raise
    print("Published", dest.name, "previous", previous and previous.name)


if __name__ == "__main__":
    if sys.argv[1:] != ["--idle-reload"] or not __debug__:
        raise SystemExit("use --idle-reload")
    publish()
