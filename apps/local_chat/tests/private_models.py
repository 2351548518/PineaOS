"""Real SDK on a staged/installed board. No microphone, camera, real media, storage writes or cloud."""

from pathlib import Path
import argparse, sys, time, os

NAMES = (
    "local_chat",
    "local_vlm",
    "speech",
    "image_generation",
    "map_ocr_cam2",
    "map_vision_cam2",
    "map_omni_cam2",
    "map_voxcpm_cam2",
)


def test(root, vision):
    sys.path.insert(0, str(root / "sdk"))
    from pinea_runtime import Application

    def tap(page, x, y):
        page.touch(x, y, True)
        page.touch(x, y, False)

    def frame(page):
        assert len(page.frame()) == 640 * 480 * 3 and page.labels and not page.errors

    def wait(page):
        end = time.monotonic() + 26
        while time.monotonic() < end:
            item = page.poll()
            if page.dirty:
                frame(page)
            if item and item[0] in ("error", "text", "image"):
                return item
            time.sleep(0.02)
        raise TimeoutError("job timeout")

    for name in NAMES:
        with Application(name) as page:
            page.poll()
            frame(page)
            assert not page.adapter.proc and page.adapter.cam is None
            tap(page, 543, 48)
            frame(page)
            page.event(4)
            frame(page)
            assert not page.result and not page.adapter.proc and page.adapter.cam is None
            page.event(4)
            assert page.result == "home"
    print("PASS 8 model pages, mode switch and return", flush=True)
    with Application("local_chat") as page:
        page.poll()
        tap(page, 392, 417)
        item = wait(page)
        assert item[0] == "text" and "MiB" in item[1], item[0]
        frame(page)
        page.event(4)
        assert not page.result
    print("PASS offline board telemetry and UI", flush=True)
    with Application("image_generation") as page:
        page.poll()
        tap(page, 392, 417)
        item = wait(page)
        assert item[0] == "image", item[0]
        frame(page)
        assert page.media_count > 0
        tap(page, 90, 419)
        tap(page, 392, 417)
        item = wait(page)
        assert item[0] == "image" and page.adapter.pic.startswith(b"\xff\xd8")
        art = page.adapter.pic
    print("PASS offline illustration, in-memory image-to-image and preview", flush=True)
    if vision:
        for name, mode in (("local_vlm", "detect"), ("map_ocr_cam2", "read")):
            with Application(name) as page:
                page.poll()
                page.adapter.pic = art
                page.event(5, data=b"still\n")
                if mode == "read":
                    tap(page, 550, 43)
                    tap(page, 320, 260)
                tap(page, 420, 414)
                assert page.adapter.job == mode
                item = wait(page)
                assert item[0] == "text" and item[1], (
                    mode,
                    item[0],
                    item[1] if item[0] == "error" else "",
                )
                frame(page)
                print("PASS offline generated image", name, mode, flush=True)
    with Application("map_omni_cam2") as page:
        page.poll()
        tap(page, 422, 414)
        tap(page, 422, 414)
        assert not page.adapter.proc and page.adapter.cam is None
        page.event(4)
        assert not page.result
    print("PASS cloud tap alone cannot submit")


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--root", type=Path, default=Path("/opt/pineacam/apps16"))
    args.add_argument("--vision", action="store_true")
    opt = args.parse_args()
    if not __debug__:
        raise SystemExit(2)
    test(opt.root.resolve(strict=True), opt.vision)
