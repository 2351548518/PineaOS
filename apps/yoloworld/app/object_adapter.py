"""Offline YOLO-World camera. Mic and feature generation require separate actions."""

import os
import re
import signal
import subprocess
import sys
import time
from itertools import islice
from pathlib import Path

# The isolated ASR helper starts with Python -I and no parent sys.path.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdk"))
from pinea_hal import models, device

_ROOT = Path(models.MODEL_ROOT)
_BASE = Path(models.model_path("yolo-world_1_class"))
_PERSON = (
    _ROOT / "yolo-world_1_class_person.bin",
    _ROOT / "yolo-world_1_class_person.txt",
    "person",
)


def _english(text):
    # Only label content. No transcript is used as a command or pathname.
    if not isinstance(text, str):
        return ""
    s = " ".join(text.strip(" .,!?\r\n\t").lower().split())
    if len(s) <= 48 and re.fullmatch("[a-z]+(?:[ -][a-z]+){0,5}", s, re.ASCII):
        return s
    return ""


def _record(fd, audio):
    # The paused detector in the parent already holds the shared NPU slot.
    lease = device.acquire("microphone")
    try:
        recorder = audio.Recorder(sample_rate=16000, channel=1)
        try:
            os.write(fd, b"record\n")
            return recorder.record(3000)
        finally:
            if hasattr(recorder, "close"):
                recorder.close()
            del recorder
    finally:
        device.release(lease)


def _listen(fd, parent):
    """Use an isolated, time-limited process so Back can cancel a blocking read."""
    import ctypes

    if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent:
        return 1
    signal.alarm(50)
    from maix import sensevoice, audio, comm, key

    comm.rm_default_comm_listener()
    key.rm_default_listener()
    asr = sensevoice.Sensevoice(models.model_path("sensevoice"), stream=False)
    asr.start()
    try:
        while not asr.is_ready(block=False):
            time.sleep(0.08)
        pcm = _record(fd, audio)
        os.write(fd, b"transcribe\n")
        label = _english(asr.refer(audio_data=pcm))
        del pcm
        os.write(fd, ("label " + label + "\n").encode("ascii"))
    finally:
        asr.stop()
    return 0


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--listen":
    sys.exit(_listen(int(sys.argv[2]), int(sys.argv[3])))


from pinea_vision import VisionAdapter, _row


class ObjectAdapter(VisionAdapter):
    def __init__(self):
        super().__init__()
        self._current = _PERSON
        self._job = self._fd = self._pending = None
        self._label = ""
        self._buffer = b""
        self._deadline = 0

    def _open_detector(self, target):
        super().close()
        try:
            self._acquire()
            from maix import nn, camera, image

            feature, labels, _ = target
            self._image = image
            self._method = "world"
            if target == _PERSON and (not feature.is_file() or not labels.is_file()):
                # As on the factory app, permit learning even without a default template.
                self._camera = camera.Camera(640, 480)
                self._current = target
                return "vision", "preview"
            model = nn.YOLOWorld(str(_BASE), str(feature), str(labels), dual_buff=True)
            self._detector = model
            self._labels = tuple(model.labels)
            self._camera = camera.Camera(
                model.input_width(), model.input_height(), model.input_format()
            )
            self._current = target
            self.error = None
            return "vision", "ready"
        except Exception as exc:
            self._diagnose(exc)
            super().close()
            return "vision", "error"

    def _objects(self, img):
        if self._detector is None:
            return
        objects = self._detector.detect(img, conf_th=0.5, iou_th=0.45)
        for o in islice(objects, 48):
            i = int(o.class_id)
            label = self._labels[i] if 0 <= i < len(self._labels) else self._current[2]
            yield _row(o.x, o.y, o.w, o.h, o.score, i, 0, (), label)

    def _launch_listen(self):
        from maix import sys as board

        if board.memory_info().get("hw_total", 0) < 4 * 1024**3:
            return "world_error", "memory"
        reader, writer = os.pipe()
        try:
            os.set_blocking(reader, False)
            self._job = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    os.path.abspath(__file__),
                    "--listen",
                    str(writer),
                    str(os.getpid()),
                ],
                pass_fds=(writer,),
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._fd = reader
        except BaseException:
            os.close(reader)
            raise
        finally:
            os.close(writer)
        self._deadline = time.monotonic() + 48
        return "world_stage", "loading"

    def _launch_feature(self, label):
        import tempfile

        root = _ROOT / "my_yolo_world"
        root.mkdir(mode=0o700, exist_ok=True)
        # Never overwrite any existing template. Store only the confirmed
        # English label and text embedding. No audio or camera files.
        folder = Path(tempfile.mkdtemp(prefix="target-", dir=root))
        feature, labels = folder / "label.bin", folder / "label.txt"
        self._pending = (feature, labels, label)
        labels.write_text(label + "\n", encoding="ascii")
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        self._job = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-m",
                "yolo_world_utils",
                "gen_text_feature",
                "--labels_path",
                str(labels),
                "--out_feature_path",
                str(feature),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )
        self._deadline = time.monotonic() + 90
        return "world_stage", "learning"

    def _finish(self):
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
        self._buffer = b""
        self._job = None
        if self._pending:
            feature, labels, _ = self._pending
            self._pending = None
            for file in (feature, labels):
                try:
                    file.unlink()
                except OSError:
                    pass
            try:
                labels.parent.rmdir()
            except OSError:
                pass

    def _cancel(self):
        self._label = ""
        if self._job is not None and self._job.poll() is None:
            self._job.terminate()
            try:
                self._job.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                self._job.kill()
                try:
                    self._job.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
        self._finish()

    def request(self, key, value):
        if key == "model" and value == "world person":
            self._cancel()
            return self._open_detector(_PERSON)
        if key == "freeze":
            return super().request(key, value)
        if key == "world_cancel":
            self._cancel()
            self._paused = False
            return "world_stage", "cancelled"
        if self._job is not None or not self._paused:
            return None
        try:
            if key == "world_listen" and value == "3":
                self._label = ""
                return self._launch_listen()
            if key == "world_learn" and self._label and value == self._label == _english(value):
                self._label = ""
                return self._launch_feature(value)
            return "world_error", "label"
        except Exception as exc:
            self._diagnose(exc)
            self._cancel()
            return "world_error", "asr" if key == "world_listen" else "learn"

    def _poll(self):
        if time.monotonic() >= self._deadline:
            self._cancel()
            return "world_error", "timeout"
        code = self._job.poll()
        if self._fd is not None:
            try:
                self._buffer += os.read(self._fd, 256)
            except BlockingIOError:
                pass
            while b"\n" in self._buffer:
                line, _, self._buffer = self._buffer.partition(b"\n")
                if line in (b"record", b"transcribe"):
                    return "world_stage", line.decode()
                if line.startswith(b"label "):
                    self._label = _english(line[6:].decode("ascii"))
            if code is None:
                return None
            self._finish()
            if code:
                self._label = ""
                return "world_error", "asr"
            if not self._label:
                return "world_error", "label"
            return "world_label", self._label

        if code is None:
            return None
        target = self._pending
        if code or not target[0].is_file() or target[0].stat().st_size == 0:
            self._finish()
            return "world_error", "learn"
        previous = self._current
        if self._open_detector(target)[1] == "ready":
            self._pending = None
            self._finish()
            return "world_active", target[2]
        self._finish()
        if self._open_detector(previous)[1] == "error":
            return "vision", "error"
        self._paused = True
        return "world_error", "learn"

    def read(self):
        if self._job is None:
            return super().read()
        try:
            return self._poll()
        except Exception as exc:
            self._diagnose(exc)
            self._cancel()
            return "world_error", "failed"

    def close(self):
        self._cancel()
        super().close()
