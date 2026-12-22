"""Upgrade the two existing 0.10.2 frontends on this board. No daemon or key changes."""

import os, sys, hashlib, re, py_compile, signal, subprocess, tarfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "tools"), str(BASE / "tests")]
from install import APP, INFO, BACKUP, STATE, STOCK, digest, install, place, require
from activate import idle, wait_home

GO = APP.parent / "minicpm_go"
FILES = (
    "operator_scope.py",
    "observe.py",
    "goal_operator.py",
    "gesture_runner.py",
    "gestures.py",
    "node_plugins.py",
    "node_host.mjs",
    "node_bundle.zip",
    "node_ui.py",
    "tools_center.py",
    "studio.py",
    "background.py",
    "app.yaml",
    "main.py",
    "chat_ui.py",
    "panel.py",
    "pet.py",
    "pet_peek.py",
    "pet_icons.py",
    "pet_lab.py",
    "pet_local.py",
    "pet_vision.py",
    "pet_world.py",
    "live.py",
    "ambient_sensor.py",
    "libpreview.so",
)


def update(folder):
    require(
        os.getuid() == 0 and digest(STOCK) == digest(BACKUP / "front.sh"),
        "Default desktop required",
    )
    require(
        (GO / ".minicpm-go").is_file() and GO.resolve() == GO and APP.resolve() == APP,
        "Not managed",
    )
    require(
        not (STATE / "trial.once").exists() and (STATE / "inflight").exists(), "No trial permitted"
    )
    require(
        subprocess.run(["systemctl", "is-active", "--quiet", "minicpm-go-gesture"]).returncode == 3,
        "Check gesture unit before upgrade",
    )
    before = BACKUP / "before-0.11.0.tar.gz"
    require(
        before.is_file() and before.stat().st_uid == 0 and not before.stat().st_mode & 0o077,
        "Create a root-only backup first",
    )
    with tarfile.open(before, "r:gz") as f:
        for name in (
            "maixapp/apps/app.info",
            "maixapp/apps/pinea_desk/main.py",
            "maixapp/apps/minicpm_go/main.py",
        ):
            require(f.getmember(name).isfile(), "Missing backup " + name)
    require(
        digest(folder / "native/libpreview.so") == digest(folder / "app/libpreview.so"),
        "Rebuild the preview library",
    )
    for name in FILES:
        file = folder / "app" / name
        require(file.is_file() and not file.is_symlink(), "Missing source " + name)
        if name.endswith(".py"):
            compile(file.read_bytes(), name, "exec")
    require(
        digest(folder / "app/main.py") in (BASE / "app/session.py").read_text(),
        "Go signature mismatch",
    )
    for name in ("gesture_runner.py", "gestures.py"):
        require(
            digest(folder / "app" / name) in (BASE / "app/exclusive_pet.py").read_text(),
            "Gesture signature mismatch",
        )
    for name in ("camera_prepare", "settings_prepare"):
        executable = (BASE / "native" / name).read_bytes()
        require(
            b"func-fixture" not in executable and b"temporary test only" not in executable,
            "Refuse test build",
        )
    require("version: 0.11.0" in (folder / "app/app.yaml").read_text(), "Wrong Go version")
    reply = Path("/opt/pineacam/minicpm-go/app/ambient_reply.py")
    require(
        reply.resolve() == reply and reply.parent.is_dir() and reply.parent.stat().st_uid == 0,
        "Unexpected MAP helper path",
    )
    helper = (folder / "app/ambient_reply.py").read_bytes()
    compile(helper, str(reply), "exec")
    token = idle()
    install(reply, helper)
    require(reply.read_bytes() == helper, "MAP helper mismatch")
    for name in FILES:
        src = folder / "app" / name
        install(GO / name, src.read_bytes())
        if name.endswith(".py"):
            py_compile.compile(str(GO / name), doraise=True)
    place(False)
    src = INFO.read_text("utf8")
    out, n = re.subn(
        r"(?ms)(^\[minicpm_go\]\n(?:(?!^\[).)*?^version=)0\.(?:10\.2|11\.0)$", r"\g<1>0.11.0", src
    )
    require(n == 1 and src.count("[minicpm_go]") == 1, "Unknown Go registration")
    if src != out:
        install(INFO, out.encode(), INFO.stat().st_mode & 0o777)
    for name in FILES:
        require(digest(GO / name) == digest(folder / "app" / name), "File mismatch " + name)
    require(idle() == token, "Foreground changed, new version on next normal start")
    (STATE / "inflight").unlink()
    os.kill(token[0], signal.SIGINT)
    wait_home(token)
    print("Installed PineaDesk and MiniCPM Go 0.11.0")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--from-go":
        raise SystemExit("Use --from-go <verified staged MiniCPM_Go directory>")
    update(Path(sys.argv[2]).resolve(strict=True))
