"""Private, in-memory MaixCAM2 display surfaces. No edits to system libraries."""

from functools import lru_cache
from pathlib import Path
import os, stat, sys

HERE = Path(__file__).resolve().parent
from native_return import supported, NEXT, STATE
from exclusive_pet import APPS, SETTINGS_SHA256, _key

# app ID -> (installed version, exact factory executable, caution for the launch card)
PROFILES = {
    "settings": ("1.1.4", SETTINGS_SHA256, "调节亮度或硬件功能，请打开完整设置。"),
    "app_store": (
        "1.1.1",
        "1ae79487d465f8f526265d599dfab56bf03dfea46513a25b8dcd4a9c82c98808",
        "商店会联网。安装或更新请长按图标进入原版。",
    ),
    "photos": (
        "1.0.1",
        "b957f30fed65d6ec806f60988688bf8a49df2ac0a207af9dab47ae6067dd94f2",
        "退出请点左上返回。视频播放请进入原版相册。",
    ),
}
ENABLED = frozenset({"settings", "app_store", "photos"})

SDK = Path("/usr/lib/libmaixcam_lib.so")
SDK_SHA = "2876080212943be74da849129ee4d1ab1a3446b982f76a8c5ddcdb00cc99b379"
LOADER = "/lib/ld-linux-aarch64.so.1"
PWM = Path("/sys/class/pwm")
LIB = HERE / "libsettings_vo.so"
STAGED = (
    HERE.name == "app"
    and HERE.parent.parent.parent == Path("/root")
    and HERE.parent.name == "desk"
    and HERE.parent.parent.name.startswith("pinea-")
)
if STAGED:
    LIB = HERE.parent / "native" / "libsettings_vo.so"
PREPARE = LIB.parent / "settings_prepare"
UNSHARE = Path("/usr/bin/unshare")


def trusted(path):
    try:
        s = path.stat()
        d = path.parent.stat()
        return (
            not s.st_uid
            and not d.st_uid
            and not (s.st_mode | d.st_mode) & 0o6022
            and path.resolve() == path
            and stat.S_ISREG(s.st_mode)
            and s.st_nlink == 1
        )
    except OSError:
        return False


def adapter(app):
    if app in PROFILES:
        return sys.modules[__name__], PROFILES[app][2]
    if app in (
        "camera",
        "classifier",
        "detector",
        "find_blobs",
        "line_tracking",
        "thermal_camera",
        "tof_camera",
    ):
        import camera_surface

        if app in ("thermal_camera", "tof_camera"):
            return camera_surface, "需要专用传感器。当前仅验证了首页显示。"
        if app in ("find_blobs", "line_tracking"):
            return camera_surface, "相机预览。串口输出请长按图标兼容打开。"
        if app in ("classifier", "detector"):
            return camera_surface, "相机本地识别。串口输出请长按图标兼容打开。"
        return camera_surface, "会使用相机。拍照录像请长按图标进入原版。"
    return None, None


def has_badge(app):
    # Artwork generation must never initialize the device SDK or launch an
    # application. Full file identity, memory and input checks run on tap.
    module, _ = adapter(app)
    if module is None or app not in module.ENABLED:
        return False
    disabled = "disable-settings-surface" if app in PROFILES else "disable-camera-surface"
    return (
        not (STATE / disabled).exists()
        and trusted(module.PREPARE)
        and trusted(module.LIB)
        and os.access(module.PREPARE, os.X_OK)
    )


@lru_cache(maxsize=16)
def _factory(path, key, expected):
    import hashlib

    with path.open("rb") as f:
        if _key(os.fstat(f.fileno())) != key:
            return False
        digest = hashlib.sha256()
        for block in iter(lambda: f.read(65536), b""):
            digest.update(block)
        return _key(os.fstat(f.fileno())) == key and digest.hexdigest() == expected


def pinned(app):
    if app not in PROFILES:
        return False
    if app == "settings":
        return supported()
    entry = APPS / app / app
    info = entry.stat()
    parent = entry.parent.stat()
    return (
        entry.resolve() == entry
        and not parent.st_uid
        and not parent.st_mode & 0o022
        and not info.st_uid
        and not info.st_gid
        and stat.S_ISREG(info.st_mode)
        and stat.S_IMODE(info.st_mode) in (0o755, 0o775)
        and info.st_nlink == 1
        and 0 < info.st_size <= 8 * 1024 * 1024
        and _factory(entry, _key(info), PROFILES[app][1])
    )


def compatible(app="settings"):
    import hashlib

    try:
        return (
            sys.platform.startswith("linux")
            and os.uname().machine == "aarch64"
            and pinned(app)
            and trusted(LIB)
            and trusted(PREPARE)
            and os.access(PREPARE, os.X_OK)
            and os.access(UNSHARE, os.X_OK)
            and Path(LOADER).exists()
            and hashlib.sha256(SDK.read_bytes()).hexdigest() == SDK_SHA
        )
    except (OSError, ValueError):
        return False


def available(app="settings"):
    from native_return import eligible

    return (
        app in ENABLED
        and not (STATE / "disable-settings-surface").exists()
        and eligible()
        and compatible(app)
    )


def launch(mode, fd, link, diagnostics=False, app="settings", input_fd=None):
    import subprocess

    if mode not in ("smoke", "offline", "live") or (mode != "live" and not STAGED):
        raise ValueError("unsupported operation")
    if not compatible(app) or (mode == "live" and app not in ENABLED):
        raise RuntimeError("unsupported platform")
    return subprocess.Popen(
        [
            str(UNSHARE),
            "--mount",
            "--propagation",
            "private",
            "--",
            str(PREPARE),
            mode,
            str(fd),
            str(link),
            app,
            PROFILES[app][1],
        ]
        + ([] if input_fd is None else [str(input_fd)]),
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
        pass_fds=(fd, link) if input_fd is None else (fd, link, input_fd),
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=None if diagnostics else subprocess.DEVNULL,
    )


def pump(
    mode,
    display,
    diagnostics=False,
    stop_after=None,
    waiting=None,
    app="settings",
    launcher=None,
    touch=None,
):
    from contextlib import nullcontext
    from native_input import Stream
    import fcntl, mmap, socket, signal, subprocess, time
    from session import CAPACITY

    start = time.monotonic()
    frames = 0
    ready = False
    timing = {}
    fd = os.memfd_create("pinea-native", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    try:
        os.ftruncate(fd, CAPACITY)
        fcntl.fcntl(
            fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
        )
        channel, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with (
            channel,
            peer,
            mmap.mmap(fd, CAPACITY, access=mmap.ACCESS_READ) as buf,
            Stream(touch) if touch is not None else nullcontext() as stream,
        ):
            kwargs = {"input_fd": stream.fd} if stream else {}
            proc = (
                launch(mode, fd, peer.fileno(), diagnostics, app, **kwargs)
                if launcher is None
                else launcher(mode, fd, peer.fileno(), diagnostics, **kwargs)
            )
            peer.close()
            try:
                channel.settimeout(0.012 if stream else 0.05)
                sent = None
                forced = None
                at_exit = 0
                lift_due = retry_at = None

                def feedback(now):
                    if (
                        sent is None
                        or not timing.get("navigation")
                        or not hasattr(display, "closing")
                        or now - sent < 0.14
                        or now < timing.get("_feedback", 0)
                    ):
                        return
                    display.closing(now - sent, timing["navigation"])
                    timing["_feedback"] = now + 0.070
                    if "feedback_ms" not in timing:
                        timing["feedback_ms"] = round((time.monotonic() - sent) * 1000)

                while True:
                    now = time.monotonic()
                    if lift_due and now >= lift_due:
                        if proc.poll() is None:
                            stream.write(25, 25, 0)
                        lift_due = None
                    if retry_at and now >= retry_at:
                        # Only if the preview is still presenting new frames.
                        if frames > at_exit + 6 and proc.poll() is None:
                            proc.send_signal(signal.SIGINT)
                            timing["exit_retry"] = True
                        retry_at = None
                    if stream and sent is None:
                        nav = stream.tick(now, frames > 0)
                        if nav and proc.poll() is None:
                            timing.update(navigation=nav, delivered=stream.count)
                            # On known LVGL landing screens use their own Exit
                            # action. Keep ACKing VO until the click is consumed.
                            # Never tap a different tool or a user-opened dialog.
                            if (
                                app in ("find_blobs", "line_tracking", "camera")
                                and stream.count == 0
                            ):
                                stream.write(25, 25, 1)
                                lift_due = now + 0.125
                                at_exit = frames
                                retry_at = now + 0.9
                            else:
                                proc.send_signal(signal.SIGINT)
                            sent = now
                    feedback(now)
                    if waiting and not frames and now >= timing.get("_redraw", 0):
                        waiting(now - start)
                        timing["_redraw"] = now + 0.045
                    if not frames and now - start > 8:
                        raise TimeoutError("no frame: " + app)
                    if (
                        frames
                        and stop_after
                        and sent is None
                        and now - start > stop_after
                        and proc.poll() is None
                    ):
                        proc.send_signal(signal.SIGINT)
                        sent = now
                    if (
                        sent
                        and now - sent > 1.5
                        and forced is None
                        and mode == "offline"
                        and app == "photos"
                        and STAGED
                        and proc.poll() is None
                    ):
                        # The Photos input loop ignores SIGINT on an isolated empty
                        # album. Only this off-screen test may stop it with SIGTERM.
                        proc.terminate()
                        forced = now
                        timing["forced_stop"] = True
                    if sent and now - sent > (5.5 if app == "camera" else 4):
                        if stream and timing.get("navigation"):
                            # An app can decline a request during a save. Do
                            # not terminate it on a navigation timeout.
                            stream.contacts.action = None
                            stream.contacts.blocked = True
                            timing.pop("navigation")
                            if hasattr(display, "restore"):
                                display.restore(buf[: 640 * 480 * 3])
                            sent = None
                        else:
                            raise TimeoutError("no return: " + app)
                    try:
                        op = channel.recv(3)
                    except socket.timeout:
                        if proc.poll() is not None:
                            break
                        # Native apps may leave a static frame up indefinitely.
                        # Never request a new frame or touch sample just for the bar.
                        if not timing.get("navigation") and frames and hasattr(display, "idle"):
                            display.idle()
                        continue
                    if not op or op == b'E':
                        break
                    now = time.monotonic()
                    if op == b'I' and not ready:
                        if stream:
                            stream.check(proc.pid)
                        ready = True
                        timing["ready_ms"] = round((now - start) * 1000)
                    elif op == b'R' and ready:
                        data = buf[: 640 * 480 * 3]
                        if frames or any(data[::257]):
                            if not timing.get("navigation"):
                                display(data, frames)
                            frames += 1
                            if frames == 1:
                                timing["frame_ms"] = round((time.monotonic() - start) * 1000)
                    else:
                        raise RuntimeError("unexpected video message")
                    channel.sendall(b'K')
                deadline = time.monotonic() + 4
                while True:
                    feedback(time.monotonic())
                    try:
                        status = proc.wait(timeout=0.07 if timing.get("navigation") else 4)
                        break
                    except subprocess.TimeoutExpired as exc:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("no exit: " + app) from exc
                if status < 0:
                    timing["exit_signal"] = -status
                forced_exit = forced is not None and status == -signal.SIGTERM
                if (status not in (0, -signal.SIGINT) and not forced_exit) or not frames:
                    raise RuntimeError(
                        "%s exit %s, ready=%s frames=%d" % (app, status, ready, frames)
                    )
                timing.pop("_redraw", None)
                timing.pop("_feedback", None)
                timing.update(frames=frames, elapsed_ms=round((time.monotonic() - start) * 1000))
                return timing
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2)
    finally:
        os.close(fd)


def visit(host, update, app="settings", *, stop_after=None, launcher=None, permitted=None):
    """The shell keeps touch and VO, while the application handles its own Func key."""
    import time
    from maix import key

    if (
        (launcher is None) != (permitted is None)
        or not (permitted or available)(app)
        or NEXT.exists()
    ):
        raise RuntimeError("Application unavailable")
    host.standby.close()
    update("surface loading " + app)
    result = None
    original = host.screen
    loading = host.switch_card
    host.switch_card = None
    if loading is not None and not hasattr(host, "home_image"):
        host.paint(loading)
    host.ending = True
    bar = getattr(host, "bar", None)

    def show(data, index):
        host.activity_tick()
        if bar:
            bar.poll()
        host.output(b"R", data)
        if not index:
            update("surface " + app)

    def idle():
        host.activity_tick()
        if bar and bar.poll() and host.format == b"R" and host.buffer is not None:
            host.output(b"R", host.buffer)

    show.idle = idle
    returning = None

    def closing(dt, nav):
        nonlocal returning
        if returning is None:
            msg = "正在打开控制中心" if nav == "settings" else "正在关闭应用"
            returning = host.ui.transition(host.index[app], "returning", msg)
        host.activity_tick()
        host.paint(host.motion.waiting(returning, dt))

    show.closing = closing
    show.restore = lambda data: host.output(b"R", data)

    def waiting(dt):
        host.activity_tick()
        if bar:
            bar.poll()
        if loading is not None:
            host.paint(host.motion.waiting(loading, dt))

    try:
        key.rm_default_listener()
        if NEXT.exists():
            return None
        try:
            result = pump(
                "live",
                show,
                stop_after=stop_after,
                waiting=waiting,
                app=app,
                launcher=launcher,
                touch=host.touch,
            )
        except (ValueError, OSError, RuntimeError, TimeoutError):
            # The app may already have started. Never retry an uncertain launch.
            result = None
        if host.screen is not original or NEXT.exists():
            return None
        update("surface returning")
        host.app.set_exit_flag(False)
        host.wait_lift = True
        host.confirm = None
        if result:
            host.ui.settings = result.get("navigation") == "settings"
            if result.get("navigation") == "home":
                host.page = 0
            if hasattr(host, "home_image") and (returning is not None or loading is not None):
                host.ending = False
                host.return_page(
                    returning if returning is not None else loading,
                    host.tile_center(app),
                    shade=host.ui.settings,
                )
            else:
                host.home()
        else:
            host.warning(host.index[app])
        key.add_default_listener()
        host.standby.after = time.monotonic() + 0.5
        host.ending = False
        return result
    except (ValueError, OSError, RuntimeError):
        return None
