"""Local board UI acceptance. No network, photos or recordings. Only execute when idle."""

import json, os, secrets, time, sys, pwd, subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(root / "tools"), str(root / "tests"), "/maixapp/apps/minicpm_go"]
from activate import idle
from device import state, lamp, pressed, DEVICE_OPEN

assert __debug__ and os.geteuid() == 0
pid = idle()[0]
base = lamp()
home = f"{pid} home"
assert state() == home
u = pwd.getpwnam("minicpm-go")
os.chdir("/var/lib/minicpm-go")
request = Path("desktop.request")
result = Path("/run/minicpm-go-screen49/result")
owner = ""
rev = 0
name = None


def act(event, node=""):
    global owner, rev, name
    tag = secrets.token_hex(8)
    if event == "open":
        assert state() == home and not owner
        name = node
        node = ""
        owner = tag
        rev = 0
    start = time.monotonic()
    msg = dict(owner=owner, tag=tag, rev=rev, app=name, node=node, op=event, start=start)
    assert not request.exists()
    tmp = Path(".qa51-" + tag)
    with tmp.open("x") as f:
        os.fchmod(f.fileno(), 0o600)
        os.fchown(f.fileno(), u.pw_uid, u.pw_gid)
        f.write(json.dumps(msg))
    tmp.replace(request)
    try:
        while time.monotonic() - start < 10:
            time.sleep(0.045)
            if not result.is_file():
                continue
            r = json.loads(result.read_bytes())
            if r["tag"] != tag:
                continue
            print(
                event,
                round(time.monotonic() - start, 3),
                state(),
                r["status"],
                r["facts"],
                flush=True,
            )
            assert r["status"] == "done"
            if r["facts"] == ["home"]:
                rev = 0
                owner = ""
                time.sleep(0.24)
                assert state() == home
                return {}
            view = json.loads(r["facts"][0])
            assert view["app"] == name and (event not in ("tap", "back") or view["rev"] > rev)
            rev = view["rev"]
            if event == "screenshot":
                frame = result.parent / ("view-" + tag)
                data = frame.read_bytes()
                assert data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9"
                print("local-only screenshot bytes", len(data))
            return view
        raise TimeoutError(state())
    finally:
        if (
            request.is_file()
            and not request.is_symlink()
            and request.stat().st_size < 1025
            and json.loads(request.read_bytes())["tag"] == tag
        ):
            request.unlink()


args = sys.argv[1:]
if args == ["--benchmark"]:
    v = act("open", "benchmark")
    assert "切换模式" in v["buttons"] and v["selected"] == ["CV"]
    act("screenshot")
    assert act("tap", "NPU")["selected"] == ["NPU"]
    assert act("inspect")["selected"] == ["NPU"]
    assert act("tap", "显示")["selected"] == ["显示"]
elif args == ["--settings"]:
    v = act("open", "settings")
    assert "显示" in v["buttons"]
    assert act("tap", "显示")["local"] == str(round(base / 950)) + "%"
    assert act("back")["title"] == "设置"
elif args == ["--imu"]:
    v = act("open", "imu_ahrs")
    for _ in range(5):
        if "暂停显示" in v["buttons"]:
            break
        time.sleep(0.2)
        v = act("inspect")
    assert "继续显示" in act("tap", "暂停显示")["buttons"]
    assert "暂停显示" in act("tap", "继续显示")["buttons"]
else:
    raise SystemExit(2)
act("home")
assert lamp() == base
print("PASS", args[0], "same desktop and PWM")
