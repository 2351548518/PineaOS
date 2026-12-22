"""Run from the staged source tree as root on PineaCam after make."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import pwd
import secrets
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
BIN = Path("/opt/pineacam/minicpm-go")
APP = Path("/maixapp/apps/minicpm_go")
UNIT = Path("/etc/systemd/system/minicpm-go.service")
DATA = Path("/var/lib/minicpm-go")
ACCOUNT = "minicpm-go"
UI = Path("/var/lib/minicpm-go-ui")


def run(*a):
    subprocess.run(a, check=True)


def put(src, dst, mode=0o644, owner=None):
    tmp = dst.with_name("." + dst.name + "-" + secrets.token_hex(4))
    with tmp.open("xb") as f:
        if isinstance(src, bytes):
            f.write(src)
        else:
            with src.open("rb") as s:
                shutil.copyfileobj(s, f)
    tmp.chmod(mode)
    if owner:
        os.chown(tmp, owner.pw_uid, owner.pw_gid)
    os.replace(tmp, dst)


def ping():
    for _ in range(20):
        conn = http.client.HTTPConnection("127.0.0.1", 18766, timeout=2)
        try:
            conn.request(
                "POST",
                "/v1/home",
                b"{}",
                {"X-Go-Token": (DATA / "admin.token").read_text().strip()},
            )
            res = conn.getresponse()
            if res.status == 200:
                print("service ready; personal MAP key configured:", json.load(res)["key"])
                return
        except OSError:
            pass
        finally:
            conn.close()
        time.sleep(0.25)
    raise RuntimeError("No healthy MiniCPM Go service; check systemctl status minicpm-go")


def pin_app(info):
    """Change only the position of this app's section in the generated launcher list."""
    import re

    source = info.read_text("utf8")
    sections = re.split(r"(?m)(?=^\[[^\]\n]+\]\s*$)", source)
    matches = [s for s in sections if s.startswith("[minicpm_go]")]
    if len(matches) != 1:
        raise ValueError("Unexpected launcher index")
    entry = matches[0]
    sections.remove(entry)
    i = next(n for n, s in enumerate(sections) if s.startswith("[basic]"))
    sections.insert(i + 1, entry.rstrip() + "\n\n")
    updated = "".join(sections)
    if updated != source:
        put(updated.encode(), info, info.stat().st_mode & 0o777)


def main():
    assert os.getuid() == 0
    # Fail before changing the system if the staged app cannot import its clients.
    run(sys.executable, "-IB", str(ROOT / "tools/check_clients.py"), str(ROOT / "app"))
    # Probe the target dynamic loader before changing the installed service.
    # Without a job ID both workers exit with usage status and never open go.db.
    for name in ("go-agent", "go-terminal"):
        probe = subprocess.run([str(ROOT / "native" / name)], stdin=subprocess.DEVNULL, timeout=5)
        if probe.returncode != 64:
            raise SystemExit(f"Cannot load native worker {name}")
    run(str(ROOT / "native/goctl"), "--help")
    if UI.is_symlink() or (UI.exists() and UI.stat().st_uid != 0):
        raise SystemExit("Unexpected UI directory")
    UI.mkdir(mode=0o700, exist_ok=True)
    UI.chmod(0o700)
    for folder in (UI / "inbox", UI / "skills"):
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.is_symlink() or folder.stat().st_uid != 0:
            raise ValueError("Invalid package directory")
        folder.chmod(0o700)
    for root in (APP, BIN, DATA):
        if root.is_symlink() or (root.exists() and not (root / ".minicpm-go").is_file()):
            raise SystemExit(f"Unmanaged directory {root}")
    if UNIT.is_symlink() or UNIT.exists() and str(BIN) + "/minicpm-go" not in UNIT.read_text():
        raise SystemExit("Unmanaged service name")
    run(sys.executable, "-IB", str(ROOT / "tools/activate_extensions.py"), "--remove")
    if not UNIT.exists():
        import socket

        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 18766))
    try:
        owner = pwd.getpwnam(ACCOUNT)
        if owner.pw_shell != "/usr/sbin/nologin" or owner.pw_dir != str(DATA):
            raise SystemExit("Account collision")
    except KeyError:
        run(
            "useradd",
            "--system",
            "--user-group",
            "--no-create-home",
            "--home-dir",
            str(DATA),
            "--shell",
            "/usr/sbin/nologin",
            ACCOUNT,
        )
        owner = pwd.getpwnam(ACCOUNT)
    for root in (DATA, BIN, APP):
        root.mkdir(parents=True, exist_ok=True)
        (root / ".minicpm-go").touch()
    DATA.chmod(0o700)
    os.chown(DATA, owner.pw_uid, owner.pw_gid)
    shell = ROOT / "tools/install_shell.py"
    if not Path("/opt/pineacam/agentshell").exists():
        run(sys.executable, "-IB", str(shell), "--prepare")
    run(sys.executable, "-IB", str(shell), "--install")
    run(sys.executable, "-IB", str(shell), "--enable")
    for name in ("admin.token", "voice.token"):
        if not (DATA / name).exists():
            put(secrets.token_hex(32).encode(), DATA / name, 0o600, owner)
    (BIN / "web").mkdir(exist_ok=True)
    (BIN / "tools").mkdir(exist_ok=True)
    (BIN / "app").mkdir(exist_ok=True)
    for pkg, ref in (
        ("board-status", "readings"),
        ("screen", "navigation"),
        ("workspace", "files"),
    ):
        root = Path("skills") / pkg
        (BIN / root / "references").mkdir(parents=True, exist_ok=True)
        for rel in (root / "SKILL.md", root / "references" / (ref + ".md")):
            put(ROOT / rel, BIN / rel)
    if (BIN / "tools/register.py").exists():
        import detach

        detach.detach()
        (BIN / "tools/register.py").rename(BIN / "tools/register.v01.disabled")
    for f in (
        "terminal_worker.py",
        "worker.py",
        "web/index.html",
        "web/ui.js",
        "tools/remove.py",
        "app/schema.py",
        "app/harness.py",
        "app/sequence.py",
        "app/extensions.py",
        "app/team_worker.py",
        "app/agents.py",
        "app/agent_loop.py",
        "app/ambient_reply.py",
        "app/ambient_persona.py",
        "app/ambient_voice.py",
    ):
        put(ROOT / f, BIN / f)
    # Both workers and the UI import these generated clients on startup.
    for module in ("pinea_models.py", "pinea_device.py"):
        payload = (ROOT / "app" / module).read_bytes()
        for parent in (APP, BIN / "app"):
            target = parent / module
            put(payload, target)
            if target.read_bytes() != payload:
                raise RuntimeError(f"Installed client mismatch: {target}")
    put(ROOT / "build/ui53/go-ui53", APP / "go-ui53", 0o755)
    # The Rust scheduler resolves both workers beside the service executable.
    # Leave the Python worker installed for legacy job types.
    for name in ("go-agent", "go-terminal", "goctl", "minicpm-go"):
        put(ROOT / "native" / name, BIN / name, 0o755)
    (BIN / "samples49").mkdir(mode=0o755, exist_ok=True)
    for name in ("red7.jpg", "blue2.jpg", "digit.pcm"):
        put(ROOT / "samples/agent" / name, BIN / "samples49" / name)
    put(ROOT / "native/go-plugin", BIN / "go-plugin", 0o755)
    put(ROOT / "native/node-guard", BIN / "node-guard", 0o755)
    # MCP hard-links this immutable Node runtime. Avoid retaining another large
    # private copy after every full redeploy of identical, verified bytes.
    import filecmp, stat

    node_src = ROOT / "build/node-v24.24.0-linux-arm64/bin/node"
    node_dst = BIN / "node"
    if (
        not node_dst.is_file()
        or node_dst.is_symlink()
        or node_dst.stat().st_uid != 0
        or stat.S_IMODE(node_dst.stat().st_mode) != 0o755
        or not filecmp.cmp(node_src, node_dst, shallow=False)
    ):
        put(node_src, node_dst, 0o755)
    put(ROOT / "build/node-v24.24.0-linux-arm64/LICENSE", BIN / "NODE-LICENSE")
    put(ROOT / "native/libobserve.so", APP / "libobserve.so")
    put(ROOT / "native/libgoaudio.so", APP / "libgoaudio.so")
    put(ROOT / "native/libgo_voice52.so", APP / "libgo_voice52.so")
    put(ROOT / "native/libpreview.so", APP / "libpreview.so")
    put(ROOT / UNIT.name, UNIT)
    run("systemctl", "daemon-reload")
    run("systemctl", "restart", UNIT.name)
    ping()
    put(ROOT / "app/workspace_run.py", APP / "workspace_run.py")
    for module in (
        "agent_context.py",
        "agent_store.py",
        "agent_memory.py",
        "agent_skills.py",
        "skill_packages.py",
    ):
        put(ROOT / "app" / module, APP / module)
        put(ROOT / "app" / module, BIN / "app" / module)
    for name in (
        "sequence.py",
        "run_receipt.py",
        "startup.png",
        "ambient_sensor.py",
        "buddy_cat.py",
        "buddy_cat.rgbz",
        "pet_peek.py",
        "pet_local.py",
        "pet_world.py",
        "pet_vision.py",
        "productivity.py",
        "background.py",
        "gestures.py",
        "gesture_runner.py",
        "harness.py",
        "schema.py",
        "voice.wav",
        "protocol.py",
        "live.py",
        "pinyin.txt",
        "icon.png",
        "app.yaml",
        "console.py",
        "media_diag.py",
        "extensions.py",
        "community.json",
        "agents.py",
        "agent_loop.py",
        "observe.py",
        "operator_scope.py",
        "goal_operator.py",
        "node_plugins.py",
        "node_bundle.zip",
        "node_host.mjs",
        "duplex.py",
        "main.py",
        "headless54.py",
        "bridge54.py",
        "attachments57.py",
        "workspace54.py",
        "productivity54.py",
        "addons54.py",
        "agent_tools54.py",
        "extension_tools54.py",
        "companion54.py",
        "lab54.py",
        "companion54.rgbz",
    ):
        put(ROOT / "app" / name, APP / name)
    run(sys.executable, "-IB", str(ROOT / "native/agent/mcp/setup.py"), "--sync")
    run(sys.executable, "-IB", str(ROOT / "tools/install_mcp.py"), "--sync")
    import py_compile

    for module in (ROOT / "app").glob("*.py"):
        if (APP / module.name).is_file():
            py_compile.compile(str(APP / module.name), doraise=True)
    info = APP.parent / "app.info"
    if not (BIN / "app.info.before").exists():
        put(info, BIN / "app.info.before", 0o600)
    run(sys.executable, str(APP.parent / "gen_app_info.py"))
    if "[minicpm_go]" not in info.read_text():
        raise RuntimeError("launcher registration failed")
    pin_app(info)
    run("systemctl", "enable", UNIT.name)
    print("Installed MiniCPM Go. Original applications untouched.")


if __name__ == "__main__":
    main()
