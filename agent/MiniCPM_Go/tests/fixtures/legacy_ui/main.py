"""One foreground for conversation, approvals, vision, playback and workspace."""

import os
import sys
import time


def startup_screen():
    # The launcher has already released the previous display. Paint immediately
    # with Maix, without waiting for Pillow, audio, the database or any network.
    from maix import display, image

    screen = display.Display(width=640, height=480)
    if getattr(type(screen), "pinea_rgb", False):
        return screen  # PineaDesk already presents the loading animation.
    try:
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "startup.png")
        first = image.load(path, image.Format.FMT_RGB888)
        if first is not None:
            screen.show(first)
    except Exception:
        # The optional loading picture must never prevent the real UI starting.
        pass
    return screen


if __name__ == "__main__":
    _screen = startup_screen()

import base64
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from panel import Panel
from harness import call, DATA
import background
from pet import Pet


def capture(mode, sid):
    from live import resources
    from PIL import Image
    from maix import camera
    import io

    with resources():
        cam = camera.Camera(640, 480)
        try:
            start = time.monotonic()
            while True:
                img = cam.read()
                if time.monotonic() - start > 1.1:
                    break
            data = bytes(img.to_jpeg(91).to_bytes())
        finally:
            cam.close()
    preview = Image.open(io.BytesIO(data)).convert("RGB").resize((400, 300))
    return dict(mode=mode, preview=preview, jpeg=base64.b64encode(data).decode(), sid=sid)


def submit(item):
    model, text = {
        "fast": ("MiniCPM-V-4.7-1B", "用简洁中文描述画面，突出主要物体和位置。"),
        "deep": (
            "MiniCPM-V-4.7-35B-A3B",
            "分析这张图片或图表，给出关键细节、数字和结论，模糊处标注不确定。",
        ),
        "ocr": ("MiniCPM-OCR-1.0", "将这份文档解析成 Markdown"),
        "verify": ("MiniCPM-OCR-1.0", "识别单段文字并用 Jev 核验"),
    }[item["mode"]]
    return call(
        "tasks",
        op="add",
        kind="chat",
        text=item.get("question") or text,
        model=model,
        image=item["jpeg"],
        _sid=item["sid"],
        verify="yes" if item["mode"] == "verify" else "no",
    )


def present(screen, image, canvas):
    """Retain zero-copy scanout data only for the physical SDK display."""
    raw = canvas.tobytes()
    if getattr(type(screen), "pinea_rgb", False):
        screen.show_rgb(raw)
        return None
    frame = image.from_bytes(640, 480, image.Format.FMT_RGB888, raw, copy=False)
    screen.show(frame)
    return raw, frame


def read_touch(touch, idle):
    """A single bounded hardware wait. Old adapters keep their polling path."""
    if idle:
        if hasattr(type(touch), "read_idle"):
            return touch.read_idle()
        started = time.monotonic()
        try:
            if touch.available(88):
                return touch.read()
        except (AttributeError, TypeError, OSError, RuntimeError):
            pass
        if time.monotonic() - started < 0.02:
            time.sleep(0.035)
    return touch.read()


def at_edge(x, y):
    return x < 22 or x >= 618 or y < 24 or y >= 456


def edge_drag(pressed, held, hosted):
    if not hosted or not pressed or held >= 1.2:
        return False
    return at_edge(*pressed)


def touch_action(panel, touch, x, y, dx, dy, travel):
    """Route one released contact. Its start determines who may consume it."""
    if at_edge(x, y):
        if hasattr(type(touch), "navigation"):
            nav = touch.navigation(x, y, dx, dy)
            if nav in ("home", "settings"):
                return "home-os"
            if nav == "back":
                return panel.nav_back()
        else:
            # Direct MaixPy launch has no PineaDesk touch adapter.
            if y >= 456 and dy <= -58 and abs(dy) * 4 >= abs(dx) * 5:
                return "home-os"
            if abs(dx) * 4 >= abs(dy) * 5 and ((x < 22 and dx >= 60) or (x >= 618 and dx <= -60)):
                return panel.nav_back()
        # An aborted edge gesture must not tap an approval, open a drawer
        # or scroll a page. Even a reversal can end close to the start.
        if travel >= 16:
            return
    if not panel.banner and panel.canvas_drag(x, y, dx, dy):
        return
    if max(abs(dx), abs(dy)) >= 40:
        panel.swipe(dx, dy)
    elif travel < 54:
        return panel.tap(x, y)


def touch_delay(dragging, feed):
    # Only a short system-edge drag needs fresh positions for each display frame.
    # Keep a long hold, normal chat, media and physical adapters at their old rate.
    if dragging:
        return 0.006
    return 0.013 if feed else 0.035


def receive_handoff(panel, live):
    """Consume one foreground tool receipt. No actions from assistant prose."""
    item = live.take_handoff()
    if not item:
        return
    sid, app_id, preset, stamp, *chain = item
    from harness import execution_mode

    if (
        str(panel.sid) != sid
        or time.monotonic() - stamp > 8
        or str(call("timeline")["session"]["id"]) != sid
    ):
        raise ValueError("会话或权限已改变，已取消切换")
    if chain and not app_id and not preset:
        if len(chain) == 2 and chain[0] == "agent":
            text, mode, review, asr = chain[1]
            if execution_mode(sid) != mode:
                raise ValueError("执行权限已改变，请重新发起")
            target = panel.native_plan(text, kind="goal", prefilled=review)
            if review:
                panel.item["title"] = "确认语音任务" if asr else "核对 O5 转述后执行"
            return target
        if len(chain) != 2 or execution_mode(sid) != chain[1]:
            raise ValueError("执行权限已改变，请重新发起")
        return panel.start_sequence(chain[0])
    if execution_mode(sid) != "full":
        raise ValueError("会话或权限已改变，已取消切换")
    if app_id and not preset and app_id in panel.apps:
        return app_id
    if preset in ("mode", "axis", "swipe") and not app_id:
        panel.gesture_review(preset)
        return panel.center_action("go")
    raise ValueError("应用不可用，未执行切换")


def take_compat53(hosted):
    """Only a managed client can inherit a one-shot page or sealed draft."""
    entry = os.environ.pop("GO_ENTER53", "")
    raw = os.environ.pop("GO_DRAFT53", "")
    if not hosted or entry not in (
        "voice",
        "ai",
        "background",
        "tools",
        "memory",
        "skills",
        "sessions",
        "compose",
        "tasks",
    ):
        return "", ""
    if entry != "compose" or not raw:
        return entry, ""
    import fcntl

    if len(raw) > 8 or not raw.isascii() or not raw.isdecimal() or int(raw) < 3:
        return "compose", ""
    fd = int(raw)
    try:
        if os.readlink("/proc/self/fd/" + raw) != "/memfd:go53-input (deleted)":
            return "compose", ""
        try:
            sealed = fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_GROW | fcntl.F_SEAL_WRITE
            if (
                fcntl.fcntl(fd, fcntl.F_GET_SEALS) & sealed != sealed
                or os.fstat(fd).st_size > 12000
            ):
                return "compose", ""
            return entry, os.pread(fd, 12000, 0).decode("utf8")
        finally:
            os.close(fd)
    except (OSError, UnicodeError):
        return "compose", ""


def run(screen=None):
    from maix import app, image, touchscreen

    if screen is None:
        screen = startup_screen()
    touch = touchscreen.TouchScreen()
    hosted = hasattr(type(touch), "navigation")
    sid53 = os.environ.pop("GO_SID53", "")
    entry53, draft53 = take_compat53(hosted)
    live = None
    panel = Panel(call)
    from run_receipt import collect, dispatch

    collect(call)
    panel.pet = Pet(background.UI / "pet.json")

    def open_destination():
        page = touch.activity_page() if hasattr(type(touch), "activity_page") else None
        if page in ("屏幕操作", "后台中心"):
            panel.overlay = ""
            panel.handle(page)

    open_destination()
    audio = guard = None
    last = 0
    pressed = None
    pressed_at = 0
    dirty = True
    seen = None
    idle = False
    scanout = None

    def stop_audio():
        nonlocal audio, guard
        if audio and audio.poll() is None:
            audio.terminate()
            try:
                audio.wait(1)
            except subprocess.TimeoutExpired:
                audio.kill()
                audio.wait()
        if guard:
            guard.__exit__(None, None, None)
        audio = guard = None

    def transition(label):
        nonlocal scanout
        from chat_ui import BG, TEAL

        panel.box((0, 0, 640, 480), None, BG, 0)
        panel.glyph("go", 320, 192, TEAL, 65)
        panel.text(max(26, (640 - panel.width(label, 24)) / 2), 279, label, 24, TEAL, 586)
        scanout = present(screen, image, panel.im)

    def handle(target):
        nonlocal guard, audio, live
        if not target:
            return False
        if target == "home-os":
            return True
        if target == "run-sequence":
            steps = panel.take_sequence()
            if not hasattr(type(touch), "run_sequence"):
                raise ValueError("桌面暂不支持连续操作")
            if background.remaining() or (live and live.active):
                raise ValueError("请先结束语音")
            stop_audio()
            transition("正在执行 · 共 %d 步" % len(steps))
            dispatch(touch, steps, panel.sid)
            return True
        if target == "exit":
            # Only an explicit long press can park an idle, hosted chat.
            # Stay at a normal event-loop boundary. Never freeze media or a task.
            if time.monotonic() - pressed_at >= 0.75 and hasattr(touch, "park"):
                if panel.sh:
                    raise ValueError("请先关闭交互终端再挂起")
                if (live and live.active) or audio or background.remaining():
                    raise ValueError("请先结束通话或播放，再长按挂起")
                if panel.page != "首页":
                    raise ValueError("请先返回聊天首页，再长按挂起")
                touch.park()
                open_destination()
                return False
            if live and live.active:
                transition("正在结束通话")
            return True
        if target == "end-bg":
            background.stop_session(background.ENGINE)
            panel.goto("首页")
            return False
        if target == "start-bg":
            if live and live.active:
                raise ValueError("请先结束当前通话")
            if call("timeline")["key"] != "yes":
                raise ValueError("请先配置个人 Key")
            stop_audio()
            background.start_talk()
            return True
        if background.remaining() and (
            target in ("voice", "video", "casual")
            or target.startswith(("capture:", "wav:", "gesture:"))
        ):
            raise ValueError("请先结束后台语音")
        if target == "garden:run":
            if background.remaining() or (live and live.active):
                raise ValueError("请先结束语音")
            stop_audio()
            panel.garden.start(panel)
        elif target == "stop":
            live.stop()
        elif target == "mute":
            live.muted = not live.muted
        elif target == "interrupt":
            live.interrupt()
        elif target in ("voice", "video", "casual"):
            stop_audio()
            panel.goto("首页")
            if live is None:
                from live import Live

                live = panel.live = Live()
            live.start(target)
        elif target.startswith("capture:"):
            if live and live.active:
                raise ValueError("请先结束语音")
            stop_audio()
            panel.goto("预览", capture(target[8:], panel.sid))
        elif target == "submit":
            submit(panel.item)
            panel.goto("首页")
        elif target.startswith("wav:") and target[4:].isdecimal():
            if live and live.active:
                raise ValueError("请先结束语音")
            from live import resources

            stop_audio()
            ctx = resources()
            ctx.__enter__()
            guard = ctx
            try:
                # Limit PCM already queued downstream of the live volume control.
                audio = subprocess.Popen(
                    [
                        "aplay",
                        "-q",
                        "-D",
                        "plughw:0,1",
                        "--period-time=20000",
                        "--buffer-time=100000",
                        str(DATA / f"audio-{target[4:]}.wav"),
                    ]
                )
            except OSError:
                stop_audio()
                raise
        elif target in panel.apps or target.startswith("gesture:"):
            gesture = target.startswith("gesture:")
            if gesture:
                target = target.split(":")[1]
            scope = panel.item.get("approved_scope") if gesture else None
            if scope is not None:
                if target != scope["target"]:
                    raise ValueError("操作授权目标不符")
                label = scope["name"]
            else:
                if target not in panel.apps:
                    raise ValueError("目标应用未安装")
                label = panel.apps[target]
            if gesture or audio or (live and live.active):
                transition("正在打开 " + label)
            stop_audio()
            if live and live.active:
                live.stop(wait=True)
            if live and live.active:
                raise ValueError("正在释放设备，请稍后再试")
            if gesture:
                background.start_gesture(
                    target, panel.item["steps"], panel.item.get("confirmed_visual", ""), scope
                )
            try:
                if not gesture and hasattr(type(touch), "open_managed"):
                    touch.open_managed(target)
                else:
                    app.switch_app(target)
            except Exception:
                if gesture:
                    background.stop_session(background.GESTURE)
                raise
            return True
        else:
            raise ValueError("未知操作")
        return False

    try:
        if entry53 and not app.need_exit():
            try:
                panel.sid = call("timeline")["session"]["id"]
                if sid53 and sid53 != str(panel.sid):
                    raise ValueError("会话已改变，请重新选择")
                if entry53 == "voice":
                    handle("voice")
                else:
                    key = {
                        "ai": "屏幕操作",
                        "background": "后台中心",
                        "sessions": "drawer",
                        "tasks": "任务",
                        "memory": "context:memory",
                        "skills": "context:skills",
                        "tools": "功能",
                        "compose": "compose",
                    }
                    panel.handle(key[entry53])
                    if entry53 == "compose":
                        panel.input_text = draft53
                        panel.pinyin = ""
            except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError):
                panel.goto("首页")
                panel.banner = "页面暂不可用，请重新选择"
            entry53 = draft53 = ""
        while not app.need_exit():
            if audio and audio.poll() is not None:
                if audio.returncode:
                    panel.banner = "播放失败，请检查音频设备"
                stop_audio()
                dirty = True
            x, y, down = read_touch(touch, idle and not dirty)
            if down and pressed is None:
                pressed = x, y
                travel = 0
                pressed_at = time.monotonic()
            if down:
                endpoint = x, y
                travel = max(travel, abs(x - pressed[0]) + abs(y - pressed[1]))
            if not down and pressed:
                x, y = pressed
                dx, dy = endpoint[0] - x, endpoint[1] - y
                pressed = None
                try:
                    if handle(touch_action(panel, touch, x, y, dx, dy, travel)):
                        break
                except (
                    ValueError,
                    OSError,
                    RuntimeError,
                    subprocess.SubprocessError,
                    KeyError,
                ) as e:
                    panel.banner = str(e)[:40]
                dirty = True
            if live and live.error:
                panel.banner = live.error
                live.error = ""
                dirty = True
            if (
                live
                and not live.active
                and not pressed
                and not down
                and getattr(live, "_handoff", None)
            ):
                try:
                    if handle(receive_handoff(panel, live)):
                        break
                except (
                    ValueError,
                    OSError,
                    RuntimeError,
                    KeyError,
                    subprocess.SubprocessError,
                ) as e:
                    panel.banner = str(e)[:40]
                dirty = True
            now = time.monotonic()
            if panel.garden and panel.garden.tick(panel, now):
                dirty = True
            if panel.studio_poll(now) or panel.poll_local():
                dirty = True
            key = (live.active, live.status, live.muted, live.draft) if live else ()
            if key != seen and now - last > 0.17:
                dirty = True
            interval = (
                0.24
                if panel.page == "宠物"
                else 0.90
                if (live and live.active)
                or panel.background_seconds
                or panel.page in ("后台中心", "终端")
                else 2.0
            )
            dragging = edge_drag(pressed, now - pressed_at, hosted)
            # A synchronous timeline call can block for much longer than a
            # frame. Defer periodic refresh only during a short system gesture.
            periodic = (
                not dragging
                and now - last > interval
                and panel.page
                in ("首页", "任务", "终端", "目标与计划", "自动化", "宠物", "后台中心", "屏幕操作")
            )
            if dirty or periodic:
                picture = panel.render() if dirty else panel.render(periodic=True)
                if picture is not None:
                    scanout = present(screen, image, picture)
                picture = None
                if not panel.apps and panel.sid:
                    try:
                        panel.apps = {a["id"]: a["name"] for a in call("apps")["apps"]}
                    except (ValueError, OSError):
                        pass
                last = now
                dirty = False
                seen = key
            # Never postpone live audio, physical gestures, games or async work.
            idle = (
                not down
                and not pressed
                and not audio
                and not (live and live.active)
                and not panel.background_seconds
                and panel.page == "首页"
                and not panel.overlay
                and not panel.sync
                and not panel.sh
            )
            if not idle:
                time.sleep(touch_delay(dragging, panel.garden and panel.garden.feed))
    finally:
        if getattr(panel, "workspace_job", None):
            panel.workspace_job["stop"].set()
        if panel.garden:
            panel.garden.finish(panel)
        if live and live.active:
            live.stop(wait=True)
        stop_audio()
        panel.studio_close()


if __name__ == "__main__":
    run(_screen)
