"""Install or restore the paired desktop bridge and native agent, only when idle."""

import json, os, re, sys, tempfile, time, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release_service_isolation as v
import release_service_native as last

sys.path.insert(0, str(ROOT.parents[1] / "tools"))
from activate import idle, wait_home

D = Path("/maixapp/apps/pinea_desk")
SDK = Path("/opt/pineacam/apps16/sdk").resolve(strict=True)
A = last.APP
B = last.BIN
M = B / "samples49"
P = ROOT / "build"
staged = {D / n: P / "desk49" / n for n in ("agent_bridge.py", "main.py")}
staged.update(
    {SDK / n: P / "desk49" / n for n in ("libgo_harness.so", "pinea_runtime.py", "sdk_flow.py")}
)
staged.update({A / n: P / "desk49b" / n for n in ("panel.py", "chat_ui.py")})
staged.update({M / n: P / "media49" / n for n in ("red7.jpg", "blue2.jpg", "digit.pcm")})
staged[B / "go-agent"] = P / "agent49c"
FRONT = Path("/usr/local/libexec/pineadesk/frontend21")
staged[FRONT] = P / "desk49" / "frontend21"
old = {
    "main.py": "f2c4baa4fcc48311c483211741b242cbce0f1a334ced3b46510dd87d7d8829ec",
    "pinea_runtime.py": "e91fdca9aa003fcbe74d6f8ee74f3817a9781b2768f407287e6b5602234cbb0e",
    "sdk_flow.py": "b38681e7b8e0e386b8f7f4d73235d481a7014ac4b5f4e34ff27242ebf74ad6b8",
    "libgo_harness.so": "f58a4e5144b4e1eca849d91bbd18a15b61157edc67f7a3d5464bc8b4ee826cb8",
}
old.update({n: last.NEW[n] for n in ("panel.py", "chat_ui.py", "go-agent")})
old["frontend21"] = "f43ba2fb65856d5fc0a60c15ebd7e3fd15ba4f76d9d05d5e4ece5c352b6977b3"


def hashes(items):
    return {n: v.sha(buf) for n, buf in items.items()}


def files(source):
    out = {}
    for path, p in source.items():
        if not os.path.lexists(p):
            continue
        assert p.is_file() and p.stat().st_nlink == 1
        v.secure(p.parent)
        raw = v.secure(p).read_bytes()
        if path.suffix == ".py":
            compile(raw, str(path), "exec")
        if path.suffix == ".so" or path.name in ("go-agent", "frontend21"):
            v.executable(p)
        out[path.name] = raw
    return out


def commit(path, items):
    if path.name in items:
        v.atomic(
            path, items[path.name], 0o755 if path.name in ("go-agent", "frontend21") else 0o644
        )
    else:
        assert path.name not in old
        v.secure(path).unlink()


def restart(initial):
    duty = Path("/sys/class/pwm/pwmchip0/pwm3/duty_cycle")
    before = int(duty.read_text())
    v.system("restart", "pineadesk.service")
    wait_home(initial)
    assert v.system("is-active", "pineadesk.service") == "active"
    if 9500 <= before <= 95000 and before != 47500 and int(duty.read_text()) == 47500:
        duty.write_text(str(before))
        assert int(duty.read_text()) == before


def main(args):
    if not __debug__ or os.geteuid():
        raise SystemExit(1)
    os.umask(0o077)
    assert SDK.parent.parent == Path("/opt/pineacam") and SDK.name == "sdk"
    v.secure(SDK.parent)
    restore = len(args) == 2 and args[0] in ("--check-restore", "--idle-restore")
    patch = len(args) == 2 and args[0] == "--patch"
    assert restore or patch or args in (["--check"], ["--idle-install"])
    candidate = files(staged)
    live = {p: p for p in staged}
    assert len(candidate) == len(staged) == 12
    new = hashes(candidate)
    have = files(live)
    v.secure(v.BACKUP)
    if patch:
        assert re.fullmatch(r"bridge49-[0-9a-z_]{8}", args[1])
        folder = v.secure(v.BACKUP / args[1])
        first = json.loads(v.secure(folder / "release.json").read_bytes())
        assert first == dict(before=old, after=hashes(have))
        assert hashes(files({p: folder / p.name for p in staged if p.name in old})) == old
        assert all(
            p.name in ("go-agent", "panel.py", "chat_ui.py") or have[p.name] == candidate[p.name]
            for p in staged
        )
        target = candidate
    elif restore:
        assert hashes(have) == new
        assert re.fullmatch(r"bridge49-[0-9a-z_]{8}", args[1])
        folder = v.secure(v.BACKUP / args[1])
        assert json.loads(v.secure(folder / "release.json").read_bytes()) == dict(
            before=old, after=new
        )
        target = files({p: folder / p.name for p in staged if p.name in old})
        assert hashes(target) == old
    else:
        assert hashes(have) == old
        target = candidate
    pid = v.healthy(last.NEW["minicpm-go"])
    print("verified", len(candidate), "agent", new["go-agent"], flush=True)
    if args[0].startswith("--check"):
        return
    before = idle()
    v.idle()
    last.disallow_pending()
    if not restore and not patch:
        folder = Path(tempfile.mkdtemp(prefix="bridge49-", dir=v.BACKUP))
        for n, data in have.items():
            v.atomic(folder / n, data, 0o600)
        assert hashes(files({p: folder / p.name for p in staged if p.name in old})) == old
        v.atomic(folder / "release.json", json.dumps(dict(before=old, after=new)).encode(), 0o600)
        print("backup", folder.name, flush=True)
        if not M.exists():
            M.mkdir(mode=0o755)
            M.chmod(0o755)
    v.secure(M)
    assert before == idle()
    written = []
    try:
        for path in staged:
            if patch and have[path.name] == target[path.name]:
                continue
            assert v.idle() == str(before[0]) + " home"
            if path == FRONT:
                assert idle() == before
            commit(path, target)
            written.append(path)
        # After rename /proc/PID/exe has a deleted suffix until service restart.
        from device import DEVICE_OPEN, pressed, remaining, BUSY, PENDING

        assert hashes(files(live)) == hashes(target) and v.idle() == str(before[0]) + " home"
        assert not remaining() and not BUSY.exists() and not PENDING.exists()
        with DEVICE_OPEN() as touch:
            assert not pressed(touch.fileno())
        if not patch:
            restart(before)
        assert v.healthy(last.NEW["minicpm-go"]) == pid
        if patch:
            v.atomic(
                folder / "release.json", json.dumps(dict(before=old, after=new)).encode(), 0o600
            )
        print("healthy", v.idle(), flush=True)
    except BaseException:
        for path in reversed(written):
            commit(path, have)
        if patch:
            v.atomic(folder / "release.json", json.dumps(first).encode(), 0o600)
        if written and not patch:
            restart(before)
        raise
    if restore and M.is_dir() and not any(M.iterdir()):
        M.rmdir()


if __name__ == "__main__":
    main(sys.argv[1:])
