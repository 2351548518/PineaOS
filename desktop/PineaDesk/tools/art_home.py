"""Build and hot-swap the shell's static artwork after a UI/registry change."""

import os, signal, subprocess, sys, tempfile, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_compositor import (
    APP,
    FILES,
    BACKUP,
    SRC,
    secure,
    install,
    digest,
    maintenance,
    idle,
    verify,
    ctl,
    wait_home,
)

HERE = APP / "tiles"
UI = ("main.py", "desktop_ui.py")


def bake():
    from tiles import generate

    tmp = Path(tempfile.mkdtemp(dir=SRC, prefix="art-"))
    generate(tmp, install)
    print(tmp.name, flush=True)
    return tmp


def activate(source, rollback):
    secure(BACKUP)
    secure(APP)
    secure(HERE)
    for n in UI:
        secure(APP / n)
    if rollback:
        assert source.parent == BACKUP and source.name.startswith("shell20-")
        old = secure(source / "tiles")
        manifest = json.loads(secure(source / "release.json").read_text())
        assert all(
            digest(APP / k) == manifest["new"][k]
            and digest(secure(source / k)) == manifest["old"][k]
            for k in UI
        )
        folder = source
    else:
        assert source.parent == SRC and source.name.startswith("art-")
        old = secure(source)
        assert all(k in UI or digest(APP / k) == digest(SRC / "app" / k) for k in FILES)
        assert all(p.suffix == ".rgbz" and secure(p).is_file() for p in old.iterdir())
        old.chmod(0o755)
        folder = SRC / "app"
    assert old.stat().st_dev == HERE.stat().st_dev == BACKUP.stat().st_dev
    for n in UI:
        compile(secure(folder / n).read_bytes(), n, "exec")
    with maintenance():
        token = idle()
        save = Path(tempfile.mkdtemp(dir=BACKUP, prefix="shell20-"))
        for n in UI:
            install(save / n, (APP / n).read_bytes(), 0o600)
            assert digest(save / n) == digest(APP / n)
        info = {
            "old": {n: digest(save / n) for n in UI},
            "new": {n: digest(folder / n) for n in UI},
        }
        install(save / "release.json", json.dumps(info).encode(), 0o600)
        print("Shell backup", save, flush=True)
        restarted = False
        try:
            HERE.rename(save / "tiles")
            old.rename(HERE)
            for n in UI:
                install(APP / n, (folder / n).read_bytes())
                assert digest(APP / n) == info["new"][n]
            if not rollback:
                subprocess.run(
                    [sys.executable, "-IB", str(SRC / "tools/verify_artwork.py")],
                    timeout=28,
                    check=True,
                )
            assert token == idle()
            os.kill(token[0], signal.SIGINT)
            restarted = True
            after = wait_home(token)
            if not rollback:
                verify(after)
        except BaseException:
            if (save / "tiles").exists():
                if HERE.exists():
                    HERE.rename(old)
                (save / "tiles").rename(HERE)
            for n in UI:
                install(APP / n, (save / n).read_bytes())
            if restarted:
                ctl("restart", "pineadesk")
                wait_home(token)
            raise


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    if sys.argv[1:] == ["--bake"]:
        bake()
    elif len(sys.argv) == 3 and sys.argv[1] == "--idle-install":
        activate(SRC / sys.argv[2], False)
    elif len(sys.argv) == 3 and sys.argv[1] == "--idle-rollback":
        activate(BACKUP / sys.argv[2], True)
    else:
        raise SystemExit("use --bake or --idle-install art-<id> or --idle-rollback shell20-<id>")
