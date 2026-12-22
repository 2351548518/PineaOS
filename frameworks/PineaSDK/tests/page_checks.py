"""Offscreen only. Never rasterize live inputs into preview files."""

from pathlib import Path
import sys, time, os

BASE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(BASE / "candidate/sdk"), str(BASE.parent / "desk/app")]
from pinea_runtime import Application

THERMAL = [
    "thermal_camera",
    "thermal160_camera",
    "thermal256_camera",
    "thermal256_night_vision",
    "tof_camera",
]
PAGES = [
    "app_store",
    "desktop_monitor",
    "http_file_browser",
    "image_generation",
    "local_chat",
    "local_vlm",
    "maixhub",
    "map_ocr_cam2",
    "map_omni_cam2",
    "map_vision_cam2",
    "map_voxcpm_cam2",
    "modelbest_update",
    "mouse",
    "picoclaw",
    "rtmp_live",
    "rtsp_stream",
    "speech",
    "thermal_camera",
    "thermal160_camera",
    "thermal256_camera",
    "thermal256_night_vision",
    "tof_camera",
    "webrtc_stream",
]


def check(art=False):
    for name in PAGES:
        started = time.monotonic()
        with Application(name) as p:
            item = p.poll()
            raw = p.frame()
            assert len(raw) == 921600 and p.labels and not p.errors, (name, p.errors)
            assert not getattr(p.adapter, "camera", None) and not getattr(p.adapter, "cam", None)
            assert not getattr(p.adapter, "proc", None)
            if name in ("app_store", "maixhub", "modelbest_update", "picoclaw"):
                assert item is None and len(p.adapter.choice) > 1, (name, "initialization")
            if name in THERMAL:
                p.event(1, 130, 401)
                for _ in range(15):
                    p.poll()
                    if p.dirty:
                        raw = p.frame()
                    if p.media_count:
                        break
                    time.sleep(0.065)
                assert p.media_count > 0 and not p.errors, (name, "demo")
            if art and name in (
                "app_store",
                "maixhub",
                "mouse",
                "local_chat",
                "map_ocr_cam2",
                "rtsp_stream",
                "thermal_camera",
                "tof_camera",
            ):
                from PIL import Image

                folder = BASE / "previews18"
                folder.mkdir(mode=0o700, exist_ok=True)
                Image.frombytes("RGB", (640, 480), raw).save(folder / (name + ".png"))
            for i in range(3):
                p.event(4)
                if p.result:
                    break
            assert p.result == "home", (name, "exit")
            print("UI", name, "OK", round(1000 * (time.monotonic() - started)), flush=True)


if __name__ == "__main__":
    check(sys.argv[1:] == ["--preview"])
