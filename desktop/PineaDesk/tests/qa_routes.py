"""Check installed app eligibility and exercise each sheet off screen, with no app launch."""

from pathlib import Path
import sys
from types import SimpleNamespace

root = Path(__file__).resolve().parents[1]
board = Path("/maixapp/apps/pinea_desk")
installed = board.is_dir() and sys.platform == "linux"
sys.path[:0] = [
    str(board if installed else root / "app"),
    str(root / "native"),
    str(root / "qa42/tests" if installed else root / "tests"),
]
import main, shade, native_blit, session
from test_sheet import SheetNative, SheetModel
from test_levels import MemorySpeaker


def main_test():
    assert __debug__
    if installed:
        assert Path(shade.__file__).parent == board
        assert hasattr(native_blit._lib, "pinea_window_event")
        desktop = SimpleNamespace(pages={}, pixels={}, openings={})
        main.Host.refresh(desktop)
        apps = desktop.apps
        print(
            "Installed registry, verified launch routes, native window ABI, synthetic input and devices"
        )
    else:
        apps = [dict(id=k, name=k) for k in sorted(session.SDK_PAGES | {"minicpm_go"})]
        print("PC route names only, synthetic window, input and devices")
    assert {a["id"] for a in apps} == session.SDK_PAGES | {"minicpm_go"}
    ui = SheetNative() if installed else SheetModel()
    ui.setUp()
    try:
        sheet = ui.sheet
        ui.host.apps = apps
        for index, item in enumerate(apps):
            name = item["id"]
            system = name in ("settings", "photos")
            if installed:
                assert (
                    session.verified_port(name)
                    if system
                    else item["managed"] and session.verified(name)
                ), name
                assert name == "minicpm_go" or session.sdk_ready(name), name
            ui.events.clear()
            ui.host.screen.changes.clear()
            speaker = sheet.speaker = MemorySpeaker()
            kind = "system" if system else "active"
            sheet.bind(item, kind)
            ui.feed(330, 9)
            ui.feed(330, 67)
            ui.feed(332, 182)
            ui.lift()
            ui.settle()
            assert sheet.notified and sheet.rows == 480
            ui.feed(319, 107)
            ui.feed(448, 107)
            assert ui.host.screen.get_backlight() == 85.0
            ui.lift()
            ui.feed(251, 182)
            ui.feed(386, 182)
            assert speaker.value == 65
            ui.lift()
            for expected in (0, 65):
                ui.feed(54, 182)
                ui.lift()
                assert speaker.value == expected
            latest = ui.publish(index + 1)
            ui.collapse()
            ui.settle()
            assert not sheet.busy and ui.host.screen.last is latest
            assert ui.events == ["shade " + name, kind + " " + name]
            ui.host.home.assert_not_called()
            print("PASS", kind, name)
        print("PASS", len(apps), "routes. App business logic not launched.")
    finally:
        ui.doCleanups()


if __name__ == "__main__":
    main_test()
