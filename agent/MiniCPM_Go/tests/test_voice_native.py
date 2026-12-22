"""Audio / tool gate parity without a camera, microphone, API or active task.

On the board: python3 -IBu tests/test_voice_native.py --probe
On Windows: python -B tools/build_voice.py --host, then run via layout.py.
"""

import base64
import itertools
import os
from pathlib import Path
import random
import struct
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path("/maixapp/apps/minicpm_go")
if __name__ == "__main__" and "--probe" in sys.argv:
    sys.path.insert(0, str(APP))
else:
    sys.path[:0] = [
        str(ROOT / "app" / part) for part in ("runtime", "runtime/tools", "voice", "automation", "")
    ]
import harness
import live
import protocol

DLL = (
    ROOT
    / "build"
    / "voice52"
    / ("voice52-host.dll" if os.name == "nt" else "libgo_voice52-host.so")
)


@unittest.skipUnless(DLL.is_file() or harness.voice52() is not None, "build the host library first")
class NativeVoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.native = harness.voice52() or harness._Voice52(DLL)

    def test_compare_pcm_all_s16_samples(self):
        raw = struct.pack("<65536h", *range(-32768, 32768))
        with patch.object(live, "voice52", return_value=None):
            expected = live.encode_pcm(raw)
            actual = live.decode_audio(base64.b64encode(expected))
        self.assertEqual(self.native.pcm(1, raw), expected)
        self.assertEqual(self.native.pcm(2, expected), actual)
        self.assertEqual(self.native.pcm(1, b""), b"")
        self.assertEqual(self.native.pcm(2, b""), b"")

    def test_invalid_and_clipped_audio(self):
        for x in (float("inf"), float("-inf"), float("nan")):
            with self.assertRaises(ValueError):
                self.native.pcm(2, struct.pack("<f", x))
        for mode, raw in ((1, b"x"), (2, b"xxx"), (3, b"xxxx"), (3, b"xxxxxxxy")):
            with self.assertRaises(ValueError):
                self.native.pcm(mode, raw)
        raw = struct.pack("<4f", 2, -2, 0.3, -0.5)
        self.assertEqual(
            struct.unpack("<4h", self.native.pcm(2, raw)), (32767, -32767, 9830, -16383)
        )
        self.assertEqual(self.native.lib.g52_pcm(1, b"xx", 2, None, 4), -1)

    def test_capture_and_meter(self):
        import media_diag
        import numpy as np

        rng = random.Random(52)
        raw = b"".join(
            struct.pack("<hhI", rng.randrange(-32768, 32768), rng.randrange(-32768, 32768), 0)
            for _ in range(1600)
        )
        mono = self.native.pcm(3, raw)
        self.assertEqual(mono, media_diag.decode_capture(raw))
        for buf in [bytes(3200), mono, struct.pack("<h", 31000) * 1600] + [
            struct.pack("<hh", 10000 + n, 10000 - n) * 800 for n in (119, 120, 121)
        ]:
            self.assertEqual(
                self.native.strong(buf), float(np.std(np.frombuffer(buf, "<i2").astype("f4"))) > 120
            )
        with self.assertRaises(ValueError):
            self.native.strong(b"1")

    def test_gate_all_flags(self):
        cases = list(itertools.product((False, True), repeat=6))
        samples = [
            (20.0, 19.0, 19.0, 17.0),
            (20.0, 19.9, 19.9, 13.0),
            (20.0, 19.0, 18.0, 17.0),
            (20.0, 5.0, 5.0, 4.0),
            (20.0, 19.0, 19.0, 19.0),
            (20.0, 21.0, 21.0, 19.0),
            (20.0, float("nan"), 18.0, 17.0),
        ]

        def check(core):
            with patch.object(harness, "voice52", return_value=core):
                return [harness.voice_gate(*f, *sample) for f in cases for sample in samples]

        native = check(self.native)
        self.assertEqual(native, check(None))
        self.assertEqual(set(native), {0, 1, 2, 3, 4})

    def test_admission_all_flags(self):
        queries = [
            "",
            "7",
            "运行代码",
            "帮我写程序",
            "打开设置后读屏",
            "请先问我再执行",
            "取消",
            "授权远程 MCP demo {}",
            "调用 mcp_remote_list",
            "试试 McP",
            "授权",
            "别去打开相机",
            "别帮我写代码",
            "别再点击",
            "别给我保存",
            "拍照",
            "如何计算",
            "请用终端保存到 result.txt",
            "把图转换为 TEST.JPG格式",
            "点击",
            "ab\0x",
            "甲" * 350,
            "a" * 3801,
        ]
        cases = list(itertools.product((False, True), repeat=8))

        def check(core):
            with patch.object(harness, "voice52", return_value=core):
                return [
                    harness._voice_decision(q.encode(), q, *flags)
                    for q in queries
                    for flags in cases
                ]

        native = check(self.native)
        self.assertEqual(native, check(None))
        self.assertEqual(set(native), {-1, -2, -3, -4, -5, 1, 2, 3, 4})

    def test_mcp_requires_review_even_with_asr_and_full_mode(self):
        for engine, asr in itertools.product((self.native, None), (False, True)):
            with (
                patch.object(harness, "voice52", return_value=engine),
                patch.object(harness, "execution_mode", return_value="full"),
                patch.object(
                    harness, "call", side_effect=AssertionError("remote task escaped review")
                ),
            ):
                for text in (
                    "授权远程 MCP demo 写代码",
                    "调用 mcp_remote_list",
                    "使用 Ｍ Ｃ Ｐ 写程序",
                ):
                    agent = harness.VoiceAgent("4")
                    self.assertIsNone(agent.route("go_heard", {}, text, False))
                    route = agent.route("go_agent", {}, text, False)
                    self.assertEqual(route, "go_agent")
                    self.assertEqual(agent.accept("1", route, text, 1, asr)["state"], "review")
                    self.assertEqual(agent.handoff, (text, "full", True, asr))
                    agent = harness.VoiceAgent("4")
                    agent.job = "1"
                    agent.waiting = "?"
                    with self.assertRaises(ValueError):
                        agent.accept("1", "go_reply", text, 1, asr)
                    legacy = harness.Harness("4", foreground=True)
                    self.assertIn("error", legacy.invoke("fc", "go_heard", dict(utterance=text)))

    def test_live_pcm_path_no_numpy(self):
        # Guard imports at the Python boundary, including previously cached modules.
        import builtins

        real_import = builtins.__import__

        def guarded(name, *args, **kw):
            if name.startswith("numpy"):
                raise AssertionError("unexpected numpy dependency")
            return real_import(name, *args, **kw)

        with (
            patch.object(live, "voice52", return_value=self.native),
            patch("builtins.__import__", guarded),
        ):
            device = live.Live()
            raw = struct.pack("<hh", 2400, -2400) * 800
            device.heard(raw)
            device.heard(raw)
            self.assertGreater(device._voice_at, 0)
            self.assertEqual(
                len(live.decode_audio(base64.b64encode(live.encode_pcm(raw)))), len(raw)
            )
            self.assertTrue(protocol.casual_init("")["payload"]["voice"]["ref_audio_base64"])


def probe(which):
    # This process never opens a session. Time the full active speech hot path,
    # including the exact ctypes boundary and PCM copies in the installed app.
    import resource

    if not __debug__ or Path(harness.__file__).resolve().parent != APP:
        raise RuntimeError("unexpected runtime")
    selected = harness.voice52()
    assert selected is not None and selected.lib.g52_version() == 5202
    if which == "prior":
        selected = None
    frame = struct.pack("<hh", 2000, -1900) * 800
    clip = frame * 10
    playback = base64.b64encode(struct.pack("<ff", 0.25, -0.2) * 12000)

    def memory():
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    before = memory()
    live.voice52 = harness.voice52 = lambda: selected
    user = live.Live()

    def simulate_second():
        for _ in range(10):
            user.heard(frame)
        assert len(live.encode_pcm(clip)) == 64000
        assert len(live.decode_audio(playback)) == 48000

    start = time.monotonic()
    simulate_second()
    first = (time.monotonic() - start) * 1000
    begin = time.process_time()
    for _ in range(96):
        simulate_second()
    ms = (time.process_time() - begin) * 1000 / 96
    print(
        which,
        "first_ms",
        round(first, 3),
        "cpu_ms/s",
        round(ms, 3),
        "peak_KiB",
        memory(),
        "increase_KiB",
        memory() - before,
        "numpy",
        "numpy" in sys.modules,
        flush=True,
    )


if __name__ == "__main__":
    if "--probe" in sys.argv:
        if len(sys.argv) == 3 and sys.argv[2] in ("native", "prior"):
            probe(sys.argv[2])
        else:
            import subprocess

            for which in ("native", "prior"):
                subprocess.run(
                    [sys.executable, "-IBu", __file__, "--probe", which], check=True, timeout=15
                )
            assert harness.voice52() is not None
            unittest.main(argv=[sys.argv[0], "-v"])
    else:
        unittest.main()
