"""Validate the installed MiniCPM Go API bridge without credentials, network or sensors."""

import base64, io, json, os, sys
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec
from unittest.mock import patch

ROOT = Path("/opt/pineacam/apps16").resolve(strict=True)


def restrict(op, args):
    if op == "open" and isinstance(args[0], (bytes, str)):
        path = os.fsdecode(args[0])
        if path.endswith((".key", ".db", ".yml")) or path.startswith(
            ("/dev/snd/", "/dev/video", "/dev/ax_")
        ):
            raise RuntimeError("No data access")
    if op in {"socket.connect", "socket.bind", "subprocess.Popen", "os.system"}:
        raise RuntimeError("Offline test")


sys.addaudithook(restrict)


def check():
    spec = spec_from_file_location("transport", ROOT / "local_chat/worker_adapter.py")
    api = module_from_spec(spec)
    spec.loader.exec_module(api)
    sys.path.insert(0, str(api.GO))
    import live, protocol, media_diag

    assert all(Path(o.__file__).resolve().parent == api.GO for o in (live, protocol, media_diag))
    packet = protocol.audio_packet(0, bytes(64000))
    assert packet["type"] == "input.append" and packet["input"]["sample_rate"] == 16000
    assert all(hasattr(live.DeviceMedia, n) for n in ("open", "close", "play", "sample", "silence"))
    print("PASS installed audio and realtime imports, silent 1s unit", flush=True)
    api.say = lambda _: None
    worker = api.map_worker()
    calls = []

    def fake(endpoint, data):
        assert endpoint.startswith("https://api.modelbest.cn/v1/")
        m = data["model"]
        calls.append(m)
        if m == "VoxCPM2":
            assert endpoint.endswith("/audio/speech")
            return io.BytesIO(
                b'data: '
                + json.dumps(
                    dict(
                        type="speech.audio.delta", audio=base64.b64encode(b"RIFF0000WAVE").decode()
                    )
                ).encode()
                + b'\ndata: {"type":"speech.audio.done"}\n'
            )
        assert endpoint.endswith("/document-parse" if "image" in data else "/chat/completions")
        result = "offline"
        if m == "MiniCPM-OCR-Jev":
            result = json.dumps(dict(results=[dict(verdict="scored", prob_yes=0.980)]))
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=result))])).encode())

    with patch.object(worker, "send", side_effect=fake):
        for mode in ("cpm", "small", "large", "ocr", "score"):
            text = api.cloud(mode, "hi", b"fake")
            assert "offline" in text
            if mode == "score":
                assert "98.0%" in text
        assert api.vox("hi", None) == b"RIFF0000WAVE"
    assert len(calls) == 7
    print(
        "PASS installed text, visual, OCR, Jev, speech adapters with synthetic replies", flush=True
    )


if __name__ == "__main__":
    if sys.argv[1:] != ["--offline"] or not __debug__:
        raise SystemExit(2)
    check()
