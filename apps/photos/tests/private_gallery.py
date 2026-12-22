"""Use the live ABI and the real gallery paths in a private Linux mount namespace."""

from pathlib import Path
import os, sys, subprocess, tempfile, time

BASE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(BASE.parent / "desk/tools"), "/opt/pineacam/apps16/sdk"]


def run(root, original):
    assert __debug__ and os.readlink("/proc/self/ns/mnt") != original
    for entry in Path("/proc/self/mountinfo").read_text().splitlines():
        assert "shared:" not in entry.partition(" - ")[0]
    for name in ("picture", "video"):
        virtual = Path("/maixapp/share") / name
        local = root / name
        local.mkdir(mode=0o700)
        assert virtual.resolve(strict=True) == virtual
        subprocess.run(["mount", "--bind", str(local), str(virtual)], check=True)
        assert virtual.samefile(local)
    from pinea_runtime import Application, _driver
    from maix import image

    # Capture an in-memory test color only. No camera or microphone is opened.
    driver = _driver("camera", None)
    driver._read_full = lambda: image.Image(640, 360, bg=image.Color.from_rgb(20, 90, 170))
    try:
        assert driver._photo() == "photo"
    finally:
        driver.close()
    (saved,) = (root / "picture").glob("*/*.jpg")
    assert (saved.parent / ".thumbnail" / saved.name).is_file()
    with Application("photos") as app:

        def draw():
            total = app.media_count
            end = time.monotonic() + 4
            while time.monotonic() < end:
                app.poll()
                if app.dirty:
                    assert len(app.frame()) == 921600
                assert not app.errors
                if app.media_count > total:
                    return
                time.sleep(0.02)
            raise TimeoutError("Missing rendered image")

        draw()
        app.event(1, 105, 196)
        draw()
        app.event(4)
        assert not app.result
        draw()
        app.event(4)
        assert app.result == "home"
        print(
            "PASS installed camera writer, gallery grid, preview and return",
            app.media_count,
            flush=True,
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    if sys.argv[1:] == ["--idle-private"]:
        from verify_buddy import maintenance
        from buddy_io import LIB, trusted

        # The renderer already owns the AX common pools. Use its own verified
        # sensor bridge for this codec process, never reconfigure the live pool.
        import hashlib

        assert (
            trusted(LIB)
            and hashlib.sha256(LIB.read_bytes()).hexdigest()
            == "7e188852774052c70e5da29e16aa23ad825499aaef4aba3e424333b2c3f06313"
        )
        driver = Path("/opt/lib/libax_sys.so")
        assert trusted(driver)
        with maintenance(), tempfile.TemporaryDirectory(dir="/run", prefix="pinea17-") as root:
            subprocess.run(
                [
                    "unshare",
                    "-m",
                    "--propagation",
                    "private",
                    "/usr/bin/env",
                    f"LD_PRELOAD={LIB}:{driver}",
                    sys.executable,
                    "-I",
                    "-B",
                    __file__,
                    "--inner",
                    root,
                    os.readlink("/proc/self/ns/mnt"),
                ],
                check=True,
                timeout=25,
            )
        assert not Path(root).exists()
    elif sys.argv[1:2] == ["--inner"]:
        root = Path(sys.argv[2])
        assert (
            root.parent == Path("/run")
            and root.name.startswith("pinea17-")
            and root.resolve() == root
        )
        assert os.readlink("/proc/1/ns/mnt") == sys.argv[3]
        run(root, sys.argv[3])
    else:
        raise SystemExit(2)
