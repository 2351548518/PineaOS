"""Detach this installation without deleting history or rolling back unrelated settings."""

import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    app = Path("/maixapp/apps/minicpm_go")
    unit = Path("/etc/systemd/system/minicpm-go.service")
    if (
        not (app / ".minicpm-go").is_file()
        or unit.is_symlink()
        or "/opt/pineacam/minicpm-go/minicpm-go" not in unit.read_text()
    ):
        raise SystemExit("Unmanaged installation")
    subprocess.run(
        ["systemctl", "stop", "minicpm-go-talk", "minicpm-go-gesture"], stderr=subprocess.DEVNULL
    )
    subprocess.run(["systemctl", "disable", "--now", unit.name], check=True)
    if Path("/opt/pineacam/agentshell/.minicpm-isolated").is_file():
        subprocess.run(["systemctl", "disable", "--now", "minicpm-shell.socket"], check=True)
    if Path("/opt/pineacam/mcp51/mcp51.marker").is_file():
        subprocess.run(["systemctl", "disable", "--now", "minicpm-mcp.socket"], check=True)
    unit.unlink()
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    Path("/var/lib/minicpm-go/map.key").unlink(missing_ok=True)
    for f in (
        "go-ui53",
        "pinea_models.py",
        "pinea_device.py",
        "bridge54.py",
        "attachments57.py",
        "workspace54.py",
        "headless54.py",
        "productivity54.py",
        "addons54.py",
        "agent_tools54.py",
        "extension_tools54.py",
        "companion54.py",
        "companion54.rgbz",
        "lab54.py",
        "startup.png",
        "ambient_sensor.py",
        "buddy_cat.py",
        "buddy_cat.rgbz",
        "pet.py",
        "pet_peek.py",
        "pet_icons.py",
        "pet_lab.py",
        "pet_local.py",
        "pet_world.py",
        "pet_vision.py",
        "libpreview.so",
        "productivity.py",
        "terminal_ui.py",
        "tools_center.py",
        "background.py",
        "gestures.py",
        "gesture_runner.py",
        "workspace_run.py",
        "agent_context.py",
        "agent_store.py",
        "agent_memory.py",
        "agent_skills.py",
        "skill_packages.py",
        "main.py",
        "panel.py",
        "app.yaml",
        "icon.png",
        "harness.py",
        "sequence.py",
        "run_receipt.py",
        "schema.py",
        "voice.wav",
        "protocol.py",
        "live.py",
        "chat_ui.py",
        "pinyin.txt",
    ):
        (app / f).unlink(missing_ok=True)
    subprocess.run([sys.executable, str(app.parent / "gen_app_info.py")], check=True)
    print("Detached app, service and personal Key. Preserved workspace and installation files.")
