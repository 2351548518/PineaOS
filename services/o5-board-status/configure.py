"""Register just this tool without replacing settings or unrelated tools."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = Path("/maixapp/modelbest/current/apps/map_omni_cam2")
CONFIG = Path("/root/o5_config.json")


def register(config, tool):
    foreground = config["foreground"]
    if foreground.get("protocolVersion") != "5" or foreground.get("omniMode") != "video":
        raise ValueError("Unsupported O5 config. Check protocolVersion and omniMode.")
    custom = config.setdefault("tools", {}).setdefault("custom", {})
    http = custom.setdefault("http", [])
    for entry in http:
        if entry["name"] == tool["name"]:
            if entry != tool:
                raise ValueError("A different tool already uses this name.")
            return False
    if len(http) + len(custom.get("mcp", [])) >= 64:
        raise ValueError("No free custom tool slot.")
    http.append(tool)
    return True


def install(config_path, template, tool):
    if config_path.is_symlink():
        raise ValueError("Refusing to replace a config symlink.")
    existing = config_path.exists()
    original = (config_path if existing else template).read_bytes()
    config = json.loads(original)
    if not register(config, tool):
        print("get_board_status is already registered.")
        return
    if existing:
        with tempfile.NamedTemporaryFile(
            dir=config_path.parent, prefix="o5_config.before-status.", suffix=".bak", delete=False
        ) as backup:
            backup.write(original)
            print("Original config saved to", backup.name)
    with tempfile.NamedTemporaryFile(dir=config_path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write((json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode())
    try:
        if (config_path.read_bytes() if config_path.exists() else None) != (
            original if existing else None
        ):
            raise RuntimeError("Config changed during installation. Retry after exiting Harness.")
        os.replace(temp, config_path)
    finally:
        temp.unlink(missing_ok=True)
    print("Registered get_board_status in", config_path)


if __name__ == "__main__":
    if not (APP / "o5-harness-rs").is_file():
        raise SystemExit("O5 Harness is not installed.")
    if subprocess.run(["pgrep", "-x", "o5-harness-rs"], stdout=subprocess.DEVNULL).returncode != 1:
        raise SystemExit("Exit O5 Harness on the board before installing.")
    install(CONFIG, APP / "config.example.json", json.loads((HERE / "tool.json").read_text("utf8")))
