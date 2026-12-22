"""Publish the paired control center, frontend and ALSA route with a single rollback."""

import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_pets import base, CHANGES, digest, pair, release, previous

release.TAG = "controls42-"
WORK = release.SRC / "qa42"
HELPERS = Path("/opt/pineacam/minicpm-go/app")
release.STAGE = WORK / "native"
release.service.SRC = WORK
CHANGES[release.FRONT] = release.STAGE / "frontend21"
for name in (
    "main.py",
    "shade.py",
    "quick_panel.py",
    "desktop_ui.py",
    "pacing.py",
    "buddy.py",
    "buddy_io.py",
    "buddy_ui.py",
    "buddy_mind.py",
):
    CHANGES[release.APP / name] = WORK / "app" / name
for name in ("ambient_reply.py", "ambient_persona.py", "ambient_voice.py"):
    CHANGES[HELPERS / name] = WORK / "helpers" / name
CHANGES[release.GO / "ambient_sensor.py"] = WORK / "go/ambient_sensor.py"


CONF = Path("/etc/alsa/conf.d/95-pinea-speaker.conf")
CHANGES[CONF] = release.STAGE / CONF.name
release.EXTRA += (CONF,)


def healthy(previous_token, native, publishing):
    token = base.healthy(previous_token, native, publishing)
    if publishing:
        import subprocess

        subprocess.run(
            [
                sys.executable,
                "-IB",
                "-c",
                f"""
import sys,ctypes as C
sys.path.insert(0,{str(release.APP)!r})
from shade import Speaker
lib=C.CDLL('libasound.so.2')
sink=C.c_void_p()
assert lib.snd_pcm_open(C.byref(sink),b'pinea42_init',0,1)==0
assert lib.snd_pcm_close(sink)==0
speaker=Speaker()
assert speaker.read() is not None
speaker.close()
""",
            ],
            check=True,
            timeout=5,
        )
    return token


def check(install=False):
    assert (
        digest(Path("/usr/share/alsa/alsa.conf"))
        == "ea7c6cedb7da16ba51a0fea3e960416a2240e29c1f5d42e475c1dfcd19eb74ee"
    )
    assert not CONF.is_symlink()
    for folder in (CONF.parent.parent, CONF.parent):
        if folder.exists() or folder.is_symlink():
            release.secure(folder)
    base.prior.board()
    for folder in (WORK, WORK / "app", WORK / "helpers", WORK / "native", HELPERS):
        release.secure(folder)
    pins = json.loads(release.secure(Path(__file__).with_name("pins_controls.json")).read_bytes())
    old, new = pins["old"], pins["new"]
    staged = {release.slot(p): digest(release.secure(s)) for p, s in CHANGES.items()}
    current = {release.slot(p): digest(release.secure(p)) if p.exists() else None for p in CHANGES}
    assert len(staged) == len(CHANGES) and set(old) == set(new)
    assert staged == new, sorted(k for k in staged if staged[k] != new.get(k))
    assert current in ([old] if install else [old, new]), sorted(
        k for k in current if current[k] != new[k]
    )
    assert old["libdisplay24.so"] == new["libdisplay24.so"] == previous.NEW
    assert (
        digest(Path("/opt/lib/libax_vo.so"))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    assert (
        digest(release.LIVE.resolve() / release.RUNTIME)
        == "09a9e32a1b31b60c73b11306ee8bb3c2a2ae3ddc6628011e0be075fc75d8b6b6"
    )
    for name in release.service.FILES:
        p = release.APP / name
        assert digest(release.secure(WORK / "app" / name)) == digest(CHANGES.get(p, p))
    pair.check()
    print("delta", sorted(k for k in new if current[k] != new[k]), flush=True)


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    args = sys.argv[1:]
    if args == ["--check"]:
        check()
    elif args == ["--idle-install"]:
        check(True)
        for folder in (CONF.parent.parent, CONF.parent):
            folder.mkdir(mode=0o755, exist_ok=True)
            release.secure(folder)
        release.healthy = healthy
        release.publish()
    elif len(args) == 2 and args[0] in ("--check-restore", "--idle-restore"):
        base.prior.board()
        assert re.fullmatch(r"controls42-[a-z0-9_]{8}", args[1])
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
