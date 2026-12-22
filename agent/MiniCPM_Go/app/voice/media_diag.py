"""Explicit short local media probes. No files, logs, cloud traffic or mixer changes."""

import time


def signal():
    import numpy as np

    # Prime the output path with silence so its first samples do not cut
    # into the sweep. Include the prefix in the timing reference.
    t = np.arange(10800, dtype=np.float64) / 24000
    chirp = np.sin(2 * np.pi * (560 * t + 2020 * t * t)) * np.hanning(len(t))
    return bytes(4800 * 2) + (chirp * 1000).astype("<i2").tobytes()


def report(pcm, tone, delay):
    import numpy as np

    samples = np.frombuffer(pcm, "<i2").astype(float)
    if len(samples) < 16000:
        raise ValueError("音频采样不足")
    reference = np.frombuffer(tone, "<i2").astype(float)
    pulse = np.interp(np.arange(0, len(reference), 1.5), np.arange(len(reference)), reference)
    size = 1 << (len(samples) + len(pulse) - 1).bit_length()
    frequencies = np.fft.rfftfreq(size, 1 / 16000)
    mask = (frequencies > 490) & (frequencies < 2480)
    spectrum = np.fft.rfft(samples, size) * mask
    band = np.fft.irfft(spectrum, size)
    score = np.fft.irfft(spectrum * np.conj(np.fft.rfft(pulse, size)), size)
    start = max(0, int((delay - 0.04) * 16000))
    end = min(len(samples) - len(pulse) + 1, int((delay + 0.85) * 16000))
    if start >= end:
        raise ValueError("回声测量窗口过短")
    best = start + int(np.argmax(np.abs(score[start:end])))
    corr = min(
        1.0,
        float(
            abs(score[best])
            / (max(1.0, np.linalg.norm(band[best : best + len(pulse)]) * np.linalg.norm(pulse)))
        ),
    )
    db = 20 * np.log10(max(1.0, np.sqrt(np.mean(samples**2))) / 32768)
    clip = 100 * float(np.mean(np.abs(samples) >= 32760))
    ms = round(1000 * (best / 16000 - delay))
    ratio = abs(score[best]) / max(1.0, float(np.median(np.abs(score[start:end]))))
    desc = (
        f"收发路径约 {ms} ms" if corr > 0.19 and ms >= 0 and ratio > 9 else "未检测到可信的回声峰"
    )
    return f"录音 {len(samples) / 16000:.1f} 秒 · 电平 {db:.1f} dBFS\n削波 {clip:.2f}% · 相关系数 {corr:.2f}\n{desc}\n仅为本地估算，包含音频缓冲延迟。"


def decode_capture(pcm):
    import numpy as np

    if len(pcm) % 8:
        raise ValueError("采样槽长度无效")
    data = np.frombuffer(pcm, "<i2").reshape((-1, 4))
    if np.any(data[:, 2:]):
        raise ValueError("采样槽与当前固件不匹配")
    return data[:, :2].mean(axis=1).astype("<i2").tobytes()


def check_audio():
    import subprocess

    tone = signal()
    args = [
        "arecord",
        "-q",
        "-D",
        "hw:0,0",
        "-f",
        "S16_LE",
        "-c",
        "2",
        "-r",
        "16000",
        "-t",
        "raw",
        "--period-size=640",
        "--buffer-size=10240",
        "-d",
        "4",
    ]
    mic = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        import threading

        chunks = []
        ready = threading.Event()

        def collect():
            chunks.append(mic.stdout.read(51200))
            ready.set()
            chunks.append(mic.stdout.read(204800))

        reader = threading.Thread(target=collect, daemon=True)
        reader.start()
        if not ready.wait(2) or len(chunks[0]) != 51200 or mic.poll() is not None:
            raise ValueError("录音设备不可用")
        play = subprocess.Popen(
            [
                "aplay",
                "-q",
                "-D",
                "plughw:0,1",
                "-f",
                "S16_LE",
                "-c",
                "1",
                "-r",
                "24000",
                "-t",
                "raw",
                "--period-size=1200",
                "--buffer-size=4800",
            ],
            stdin=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            play.communicate(tone, timeout=3)
            if play.returncode:
                raise ValueError("播放设备不可用")
        finally:
            if play.poll() is None:
                play.kill()
                play.wait()
        mic.wait(timeout=5)
        reader.join(1)
        if mic.returncode or len(chunks) != 2 or len(chunks[-1]) != 204800:
            raise ValueError("录音未完成")
        return report(decode_capture(b"".join(chunks)), tone, 0.40)
    finally:
        if mic.poll() is None:
            mic.kill()
            mic.wait()


def check_camera():
    from maix import camera

    cam = camera.Camera(640, 480)
    try:
        t = time.monotonic()
        count = 0
        while time.monotonic() - t < 2:
            img = cam.read()
            if img is None:
                continue
            if not count:
                first = round((time.monotonic() - t) * 1000)
            count += 1
        if not count:
            raise ValueError("没有收到图像")
        elapsed = time.monotonic() - t
        jpeg = img.to_jpeg(80)
        return (
            f"相机 {img.width()} × {img.height()} · {count} 帧\n"
            f"首帧 {first} ms · 平均 {count / elapsed:.1f} 帧每秒\n"
            f"内存 JPEG 编码 {len(jpeg.to_bytes()) // 1024} KiB\n图像未写入文件，未上传。"
        )
    finally:
        cam.close()


def measure(mode):
    from live import resources

    with resources():
        if mode == "camera":
            return check_camera()
        if mode == "audio":
            return check_audio()
        raise ValueError("未知检测方式")
