"""PineaBench v2. Direct Maix SDK calls, no dependency on factory app code.

Opening the selector, switching tabs or browsing history launches no workload.
CPU/CV/NPU run in disposable processes. Display runs on the managed surface.
"""
import os
import sys
import time
import subprocess
from collections import deque
from pathlib import Path

_TIMEOUT = {"cpu": 12, "cv": 50, "npu": 75, "display": 35, "stress": 24}
_DATA = Path("/root/benchmark/pinea")
_MODELS = Path("/root/models")
_START_C = 70
_STOP_C = 75

# Version 1 QR, fixed payload PINEA-QR-TEST. '1' is a black module.
_QR = (
    "0000000000000000000000000",
    "0000000000000000000000000",
    "0011111110100010111111100",
    "0010000010110100100000100",
    "0010111010111110101110100",
    "0010111010101010101110100",
    "0010111010011110101110100",
    "0010000010101010100000100",
    "0011111110101010111111100",
    "0000000000000000000000000",
    "0011001110000010010111100",
    "0011101000000011110000000",
    "0010011010110010101101000",
    "0000111000101111010101100",
    "0000011111101101100100100",
    "0000000000100110010011100",
    "0011111110011100101111100",
    "0010000010101000100000100",
    "0010111010110011111100100",
    "0010111010011011101001100",
    "0010111010011010001110000",
    "0010000010110110001010100",
    "0011111110101101110001100",
    "0000000000000000000000000",
    "0000000000000000000000000",
)


def _pixels(qr=False):
    """Deterministic RGB888 input. No file, gallery or camera fallback."""
    width, height = 640, 480
    if qr:
        scale = 14  # even for 320x240, with a >4-module quiet zone
        pad = b"\xff" * ((width - len(_QR)*scale)//2 * 3)
        top = b"\xff" * ((height - len(_QR)*scale)//2 * width * 3)
        colors = {"0": b"\xff"*(3*scale), "1": b"\x00"*(3*scale)}
        body = b"".join((pad + b"".join(colors[c] for c in row) + pad)*scale for row in _QR)
        return top + body + top
    # Three scales of high-contrast edges, a ramp and red LAB targets.
    ramp = b"".join(bytes((v, v, v)) for v in range(16, 176) for _ in range(4))
    data = bytearray(ramp * height)
    for y, size in ((24, 8), (168, 16), (320, 32)):
        for row in range(128):
            offset = ((y + row)*width + 32)*3
            a, b = (b"\x12", b"\xfa") if row//size % 2 else (b"\xfa", b"\x12")
            data[offset:offset+320*3] = (a*(size*3)+b*(size*3))*(160//size)
            offset += 384*3
            data[offset:offset+128*3] = b"\xe8\x24\x14"*128
    return bytes(data)


def _synthetic(image, qr=False):
    return image.from_bytes(640, 480, image.Format.FMT_RGB888, _pixels(qr), copy=True)


class _Finished(BaseException):
    pass


class _Fault(Exception):
    pass


def _temperature(initial=False):
    import math
    try:
        from maix import sys as board
        temp = float(board.cpu_temp()["cpu"])
        if not math.isfinite(temp) or not -10 <= temp <= 160:
            raise ValueError
    except Exception:
        raise _Fault("sensor")
    if temp >= (_START_C if initial else _STOP_C):
        raise _Fault("hot" if initial else "thermal")
    return temp


def _measure(fn, repeats, prepare=None, cancel=None):
    """Two warmups in normal mode. Each measured call excludes preparation."""
    total_ns = 0
    for i in range(-1 if repeats <= 2 else -2, repeats):
        if cancel is not None and cancel.is_set():
            raise _Finished
        _temperature()
        source = prepare() if prepare else None
        start = time.perf_counter_ns()
        result = fn(source) if prepare else fn()
        elapsed = time.perf_counter_ns() - start
        if i >= 0:
            total_ns += elapsed
        del source, result
    return max(1, total_ns) / repeats / 1_000_000


def _metric(emit, label, fn, repeats, prepare=None, cancel=None):
    ms = _measure(fn, repeats, prepare, cancel)
    emit("bench_row", f"{label}\t{ms:.3f} ms   {1000/ms:.1f}/s")


def _cpu(emit, short):
    import zlib
    n = 2 if short else 12
    # Fixed bytes, no filesystem or network traffic in timed samples.
    data = bytes(range(256))*1024
    packed = zlib.compress(data, 1)
    emit("bench_meta", f"256 KiB · {n} 次均值")
    emit("bench_stage", "单线程内存缓冲区")
    for label, fn in (("CRC32", lambda: zlib.crc32(data)),
                      ("Deflate L1", lambda: zlib.compress(data, 1)),
                      ("Inflate", lambda: zlib.decompress(packed))):
        ms = _measure(fn, n)
        emit("bench_row", f"{label}\t{ms:.3f} ms   {250/ms:.1f} MiB/s")


def _cv(emit, short):
    from maix import image
    import cv2
    n = 2 if short else 10
    emit("bench_meta", f"合成图 v1 · {n} 次均值")
    cube = _synthetic(image)
    thresholds = [[0, 80, 40, 80, 0, 80]]
    for w, h in (((320, 240),) if short else ((320, 240), (640, 480))):
        emit("bench_stage", f"Maix Image · {w} × {h}")
        rgb = cube.resize(w,h,image.Fit.FIT_CONTAIN)
        gray = rgb.to_format(image.Format.FMT_GRAYSCALE)
        def measure(name, operation, prepare=None):
            _metric(emit, f"{name} {w}×{h}", operation, n, prepare)
        measure("Maix 灰度二值", lambda a: a.binary([[0,150,0,0,0,0]]), gray.copy)
        measure("Maix 直方图", gray.get_histogram)
        if not short:
            measure("Maix 彩色二值", lambda a: a.binary(thresholds), rgb.copy)
            limit = 100 if w == 320 else 800
            measure("Maix 色块", lambda: rgb.find_blobs(thresholds,area_threshold=limit,pixels_threshold=limit))
        emit("bench_stage", f"OpenCV · {w} × {h}")
        mat = image.image2cv(gray, copy=False)
        def adaptive():
            return cv2.adaptiveThreshold(mat,255,cv2.ADAPTIVE_THRESH_MEAN_C,cv2.THRESH_BINARY,11,2)
        measure("CV 二值化", lambda: cv2.threshold(mat,150,255,cv2.THRESH_BINARY))
        measure("CV 自适应", adaptive)
        measure("CV 直方图", lambda: cv2.calcHist([mat],[0],None,[256],[0,256]))
        binary = adaptive()
        measure("CV 轮廓", lambda a: cv2.findContours(a,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE), binary.copy)
    if short:
        return
    emit("bench_stage", "二维码识别")
    qr = _synthetic(image, qr=True)
    _metric(emit, "二维码 CPU 640×480", qr.find_qrcodes, n)
    detector = image.QRCodeDetector()
    for w,h in ((320,240),(640,480)):
        sample = qr.resize(w,h,image.Fit.FIT_CONTAIN)
        _metric(emit, f"二维码 NPU {w}×{h}", lambda: detector.detect(sample), n)


def _raw_forward(path, image_source, emit, n):
    """Measure single-buffer NN.forward on one already prepared image tensor."""
    from maix import nn, tensor, image
    model = nn.NN(str(path), dual_buff=False)
    layer = model.inputs_info()[0]
    chw = layer.shape[1] <= 3
    h,w = layer.shape[2:4] if chw else layer.shape[1:3]
    pic = image_source.resize(w,h,image.Fit.FIT_COVER)
    if layer.dtype == tensor.DType.FLOAT32:
        import numpy as np
        info = model.extra_info()
        mean = np.fromstring(info.get("mean","0"), dtype="float32", sep=",")
        scale = np.fromstring(info.get("scale","1"), dtype="float32", sep=",")
        array = (image.image2cv(pic,copy=False).astype("float32") - mean)*scale
        if chw:
            array = np.ascontiguousarray(array.transpose(2,0,1))
        value = tensor.tensor_from_numpy_float32(array,copy=False)
    else:
        value = pic.to_tensor(chw=chw,copy=False)
    value.expand_dims(0)
    inputs = tensor.Tensors()
    inputs.add_tensor(layer.name,value,copy=False,auto_delete=False)
    _metric(emit, f"{path.stem} 前向 {w}×{h}", lambda: model.forward(inputs,copy_result=False), n)


def _npu(emit, short):
    from maix import nn, image
    import gc
    n = 2 if short else 10
    emit("bench_meta", f"合成图 v1 · 检测及前向 · {n} 次均值")
    source = _synthetic(image)
    names = ("yolo11n",) if short else ("yolo11n","yolo11s","yolov5s","yolo11n_640","yolo11s_640","yolo11l_640","mobilenetv2")
    measured = 0
    for name in names:
        path = _MODELS / (name+".mud")
        if not path.is_file():
            continue
        _temperature()
        emit("bench_stage", name)
        if name != "mobilenetv2":
            detector = nn.YOLOv5 if name == "yolov5s" else nn.YOLO11
            for dual in ([False] if short else [False,True]):
                net = detector(model=str(path), dual_buff=dual)
                pic = source.resize(net.input_width(),net.input_height(),image.Fit.FIT_COVER)
                code = "双缓冲" if dual else "单缓冲"
                _metric(emit,f"{name} {code}",lambda: net.detect(pic,conf_th=.5,iou_th=.45),n)
                if dual:
                    time.sleep(.08)
                del net, pic
                gc.collect()
        _raw_forward(path, source, emit, n)
        gc.collect()
        measured += 1
    if not measured:
        raise _Fault("assets")


def _telemetry():
    """Optional system readings in percent and MHz. Missing is never zero."""
    from maix import sys as board

    def read(fn, key, scale=1, upper=100):
        try:
            raw = getattr(board, fn)()[key]
            if isinstance(raw, bool):
                return None
            value = float(raw)/scale
            if 0 <= value <= upper and (scale == 1 or value > 0):
                return value
        except Exception:
            pass
        return None

    return (read("cpu_usage", "cpu"), read("npu_usage", "npu"),
            read("cpu_freq", "cpu0", 1e6, 10000), read("npu_freq", "npu0", 1e6, 10000))


def _steady_results(emit, windows):
    # Send the overview first. History and CSV retain every window as well.
    def number(x, digits=1, unit=""):
        return "缺测" if x is None else f"{x:.{digits}f}{unit}"

    def row(label, value):
        emit("bench_row", f"{label}\t{value}")

    times = sorted(t for _, values, _, _ in windows for t in values)
    elapsed = sum(span for span, *_ in windows)
    peak = max(w[2] for w in windows)
    p95 = times[(95*len(times)-1)//100]
    row("汇总 · 平均 / P95 耗时", f"{sum(times)/len(times):.2f} / {p95:.2f} ms")
    row(f"汇总 · {len(times)} 次 / 最高温", f"{len(times)/elapsed:.1f}/s  {peak:.1f} °C")
    for j, name in enumerate(("CPU", "NPU")):
        values = [s[j] for _, _, _, s in windows if s[j] is not None]
        row(f"汇总 · {name} 均值 / 峰值 ({len(values)}/{len(windows)})",
            f"{sum(values)/len(values):.1f}% / {max(values):.1f}%" if values else "缺测")
    row("汇总 · 采样时长", f"{elapsed:.2f} s")
    for i, (span, values, peak, (cpu, npu, mhz, n_mhz)) in enumerate(windows, 1):
        row(f"第 {i} 窗 · {len(values)} 次 / {span:.2f} s",
            f"{sum(values)/len(values):.2f} ms  {peak:.1f} °C")
        row(f"第 {i} 窗 · CPU / NPU 占用", f"{number(cpu,1,'%')} / {number(npu,1,'%')}")
        row(f"第 {i} 窗 · CPU / NPU MHz", f"{number(mhz,0)} / {number(n_mhz,0)}")


def _steady(emit, short):
    # Fixed-rate sampling, never an unlimited resource saturation loop.
    from maix import nn, image
    net = nn.YOLO11(model=str(_MODELS / "yolo11n.mud"), dual_buff=False)
    sample = _synthetic(image).resize(
        net.input_width(),net.input_height(),image.Fit.FIT_COVER)
    intervals = 1 if short else 8
    rate = 3 if short else 10
    emit("bench_meta", f"合成图 v1 · YOLO11n · ≤ {rate}/s")
    _telemetry()  # Prime SDK counters before the first measured interval.
    windows = []
    for i in range(intervals):
        emit("bench_stage", f"CPU / NPU · 第 {i+1} / {intervals} 窗")
        begin = time.monotonic()
        deadline = begin + 1.0
        times = []
        temp = _temperature()
        for _ in range(rate):
            tick = time.monotonic()
            if tick >= deadline and times:
                break
            temp = max(temp, _temperature())
            start = time.perf_counter_ns()
            net.detect(sample,conf_th=.5,iou_th=.45)
            times.append((time.perf_counter_ns()-start)/1_000_000)
            time.sleep(max(0,tick + 1/rate - time.monotonic()))
        temp = max(temp, _temperature())
        span = max(1e-6, time.monotonic() - begin)
        windows.append((span, times, temp, _telemetry()))
    _steady_results(emit, windows)


def _worker(mode, out_fd, parent, short):
    import ctypes
    import signal
    if mode not in ("cpu","cv","npu","stress"):
        return 2
    if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent:
        return 3
    signal.alarm((18 if short else _TIMEOUT[mode])+2)

    def emit(key,text):
        os.write(out_fd,(key+"\t"+text.replace("\n"," ")+"\n").encode("utf-8"))

    try:
        from maix import comm, key
        comm.rm_default_comm_listener()
        key.rm_default_listener()
        _temperature(initial=True)
        {"cpu":_cpu,"cv":_cv,"npu":_npu,"stress":_steady}[mode](emit,short)
        _temperature()
    except _Fault as exc:
        emit("bench_error",str(exc))
        return 1
    except Exception as exc:
        # Useful in smoke mode without exposing exception text or paths.
        if short:
            tb=exc.__traceback__
            while tb and tb.tb_next:
                tb=tb.tb_next
            emit("bench_stage",f"{type(exc).__name__} line {tb.tb_lineno if tb else 0}")
        emit("bench_error","assets" if isinstance(exc,(FileNotFoundError,ImportError)) else "failed")
        return 1
    return 0


def _show_benchmark(screen,cancel,emit):
    from maix import image
    _temperature(initial=True)
    emit("bench_meta","12 帧均值 · 含桌面限帧")
    sizes = tuple(dict.fromkeys(((screen.width(),screen.height()),(320,240),(320,320),
                                (640,480),(640,640),(1280,720),(1920,1080))))
    for i,(w,h) in enumerate(sizes,1):
        if cancel.is_set():
            raise _Finished
        emit("bench_stage",f"显示提交 {i} / {len(sizes)}")
        picture = image.Image(w,h,bg=image.Color.from_rgb(16,52,66))
        picture.draw_string(8,8,f"< BACK   {i}/{len(sizes)}",image.COLOR_WHITE,
                            scale=max(1,h//240),thickness=max(1,h//480))
        picture.draw_string(w//5,h//2,f"SHOW {w}x{h}",image.COLOR_WHITE,
                            scale=max(1,h//240),thickness=max(1,h//480))
        _metric(emit,f"show {w}×{h}",lambda:screen.show(picture),12,cancel=cancel)
        del picture

def _records():
    import json
    path = _DATA / "history-v2.json"
    if not path.exists():
        return []
    with path.open("rb") as f:
        entries = json.loads(f.read(1_048_576))
    if not isinstance(entries,list) or len(entries)>16:
        raise ValueError
    return entries


def _atomic(target, write):
    import tempfile
    _DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w",encoding="utf-8",newline="",dir=_DATA,delete=False) as f:
            tmp = Path(f.name)
            write(f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,target)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _save(mode,meta,rows,milliseconds):
    import json
    record = {"id":str(time.time_ns()),"date":time.strftime("%Y-%m-%d %H:%M:%S"),
              "mode":mode,"meta":meta,"rows":rows,"ms":milliseconds}
    records = [record]+_records()[:15]
    _atomic(_DATA / "history-v2.json",lambda f:json.dump(records,f,ensure_ascii=False))
    return record["id"]


def _history(key,value):
    try:
        records = _records()
        if key=="benchmark_history":
            return "bench_history","\n".join(
                f"{r['id']}\t{r['mode']}\t{r['date']}\t{len(r['rows'])}\t{r['ms']}" for r in records)
        if not value.isascii() or not value.isdigit() or not 1<=len(value)<=22:
            raise ValueError
        r = next(r for r in records if r["id"]==value)
        if key=="benchmark_record":
            return "bench_record",f"{r['id']}\t{r['mode']}\t{r['ms']}\t{r['meta']}\n"+"\n".join(r["rows"])
        if key=="benchmark_export":
            import csv
            def safe(s):
                s=str(s)
                return "'"+s if s.lstrip().startswith(("=","+","-","@")) else s
            def write(f):
                f.write("\ufeff")
                out=csv.writer(f)
                out.writerow(["series","local_time","mode","elapsed_ms","method","item","measurement"])
                for row in r["rows"]:
                    label,measurement=row.split("\t",1)
                    out.writerow(list(map(safe,["PineaBench v2",r["date"],r["mode"],r["ms"],r["meta"],label,measurement])))
            path = _DATA / (value+".csv")
            _atomic(path,write)
            return "bench_export",str(path)
        raise ValueError
    except Exception:
        return "bench_history_error","storage"


class BenchmarkAdapter:
    def __init__(self, display=None, *, short=False):
        self._short = short
        self._rows = []
        self._meta = self._mode = ""
        self._begin = 0
        self.display = display
        self._proc = self._thread = self._cancel = self._fd = None
        self._pending = deque()
        self._tail = b""
        self._deadline = None
        self._stopping = None
        self._error = None
        self._closed = False

    def _start_process(self, mode):
        reader, writer = os.pipe()
        try:
            os.set_blocking(reader, False)
            self._proc = subprocess.Popen(
                [sys.executable, "-I", "-B", os.path.abspath(__file__), "--worker",
                 mode, str(writer), str(os.getpid()), "short" if self._short else "normal"],
                pass_fds=(writer,), start_new_session=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._fd = reader
        except BaseException:
            os.close(reader)
            raise
        finally:
            os.close(writer)

    def _start_display(self):
        import threading
        self._cancel = threading.Event()

        def run():
            try:
                _show_benchmark(self.display, self._cancel,
                                lambda k, v: self._pending.append((k, v)))
            except _Finished:
                pass
            except _Fault as exc:
                self._pending.append(("bench_error", str(exc)))
            except BaseException:
                self._pending.append(("bench_error", "surface"))

        self._thread = threading.Thread(target=run, daemon=True, name="benchmark-display")
        self._thread.start()

    def request(self, key, value):
        if self._closed:
            return "bench_error", "closed"
        if key == "benchmark_stop":
            if self._deadline is None:
                return "bench_stopped", ""
            self._stop()
            return "bench_stopping", ""
        if key in ("benchmark_history","benchmark_record","benchmark_export") and self._deadline is None:
            return _history(key,value)
        if key != "benchmark_run" or value not in _TIMEOUT:
            return "bench_error", "invalid"
        if self._deadline is not None:
            return "bench_error", "busy"
        if value == "display" and self.display is None:
            return "bench_error", "surface"
        self._mode = value
        self._meta = ""
        self._rows = []
        self._begin = time.monotonic()
        self._deadline = self._begin + (18 if self._short else _TIMEOUT[value])
        try:
            if value == "display":
                self._start_display()
            else:
                self._start_process(value)
        except Exception:
            self._reset()
            return "bench_error", "failed"
        return "bench_started", value

    def _stop(self):
        if self._stopping is not None:
            return
        self._stopping = time.monotonic()
        if self._cancel is not None:
            self._cancel.set()
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()

    def _read_pipe(self):
        try:
            chunk = os.read(self._fd, 8192)
        except BlockingIOError:
            return
        if not chunk:
            return
        lines = (self._tail + chunk).split(b"\n")
        self._tail = lines.pop()
        for line in lines:
            key, sep, value = line.partition(b"\t")
            if sep:
                self._pending.append((key.decode("ascii"), value.decode("utf-8", "replace")))

    def _reset(self):
        if self._fd is not None:
            os.close(self._fd)
        self._proc = self._thread = self._cancel = self._fd = None
        self._deadline = self._stopping = self._error = None
        self._pending.clear()
        self._tail = b""

    def read(self):
        if self._deadline is None:
            return None
        now = time.monotonic()
        if self._stopping is None and now >= self._deadline:
            self._error = "timeout"
            self._stop()
        if self._proc is not None:
            code = self._proc.poll()
            done = code is not None
            if not done and self._stopping is not None and now - self._stopping > .35:
                self._proc.kill()
            self._read_pipe()
        else:
            done = not self._thread.is_alive()
            code = 0
        if self._stopping is None and self._pending:
            key, value = self._pending.popleft()
            if key == "bench_row" and "\t" in value and len(self._rows)<128:
                self._rows.append(value[:110])
            if key == "bench_meta":
                self._meta = value[:80]
            if key != "bench_error":
                return key, value
            self._error = value
        if not done:
            return None
        if self._error:
            event = "bench_error", self._error
        elif self._stopping is not None:
            event = "bench_stopped", ""
        elif code or self._tail:
            event = "bench_error", "failed"
        else:
            if not self._rows:
                event = "bench_error","empty"
            elif self._short:
                event = "bench_done",""
            else:
                try:
                    duration = round((time.monotonic()-self._begin)*1000)
                    record = _save(self._mode,self._meta,self._rows,duration)
                except Exception:
                    record = "unsaved"
                event = "bench_done",record
        self._reset()
        return event

    def close(self):
        self._closed = True
        if self._deadline is None:
            return
        self._stop()
        if self._proc is not None:
            try:
                self._proc.wait(timeout=.35)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                try:
                    self._proc.wait(timeout=.35)
                except subprocess.TimeoutExpired:
                    pass
        if self._thread is not None:
            self._thread.join(timeout=.35)
        self._reset()


if __name__ == "__main__" and len(sys.argv) == 6 and sys.argv[1] == "--worker":
    sys.exit(_worker(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]=="short"))
