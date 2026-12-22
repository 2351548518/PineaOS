"""Paired board: installed Rust settings with a virtual display, optional silent WAVs."""

import io, re, subprocess, sys, wave
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = ["/opt/pineacam/apps16/sdk", str(root / "tools"), str(root / "tests")]
from pinea_runtime import Application


class Light:
    value = 50

    def get_backlight(self):
        return self.value

    def set_backlight(self, v):
        raise AssertionError("Unexpected brightness write")


class Adapter:
    def request(self, *args):
        raise AssertionError("No preferences should be read")

    def close(self):
        pass


def display():
    screen = Light()
    with Application("settings", screen, Adapter()) as page:
        page.event(1, 505, 122)
        previous = page.frame()
        assert page._display_level == "50"
        screen.value = 61
        page._resume_display()
        assert page._display_level == "61" and page.dirty
        updated = page.frame()
        # The track must gain a filled segment between the two thumb positions.
        offset = (207 * 640 + 320) * 3
        assert updated[offset : offset + 3] != previous[offset : offset + 3]
        page._resume_display()
        assert not page.dirty
        page.event(4)
        page.frame()
        assert page._display_level is None and not page.errors
        screen.value = 47
        page._resume_display()
        assert not page.dirty
    print("PASS installed Rust display page: 50 -> 61, redraw once. Main ignores brightness.")


def audio():
    from verify_buddy import maintenance
    from activate import idle
    from device import state

    sys.path.insert(0, "/maixapp/apps/pinea_desk")
    from shade import Speaker

    speaker = Speaker()
    before = speaker.read()
    assert before is not None
    pcm = Path("/proc/asound/card0/pcm1p/sub0/status")
    with maintenance():
        pid = idle()[0]
        for rate in (16000, 24000, 48000):
            assert state() == str(pid) + " home" and pcm.read_text().strip() == "closed"
            data = io.BytesIO()
            with wave.open(data, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(bytes(rate // 5 * 2))
            result = subprocess.run(
                [
                    "aplay",
                    "-v",
                    "-D",
                    "plughw:0,1",
                    "--period-time=20000",
                    "--buffer-time=100000",
                    "-t",
                    "wav",
                ],
                input=data.getvalue(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=4,
            )
            desc = result.stdout.decode()
            assert "Control: Pinea Speaker" in desc and "underrun" not in desc.lower()
            frames = int(re.search(r"buffer_size\s*:\s*(\d+)", desc)[1])
            size = int(re.search(r"period_size\s*:\s*(\d+)", desc)[1])
            assert frames <= rate * 0.105 and size <= rate * 0.022
            print(
                "PASS silent WAV",
                rate,
                "Hz",
                frames * 1000 / rate,
                "ms queue",
                size * 1000 / rate,
                "ms period",
            )
    assert speaker.read() == before and pcm.read_text().strip() == "closed"
    speaker.close()
    print("PASS playback path released and level unchanged")


if __name__ == "__main__":
    assert __debug__ and sys.argv[1:] in ([], ["--idle-silence"])
    display()
    if sys.argv[1:]:
        audio()
