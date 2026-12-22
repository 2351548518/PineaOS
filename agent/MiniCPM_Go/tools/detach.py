"""Remove only the six integration hooks added by the v0.1 installer."""

from pathlib import Path
import json
import os
import secrets
import subprocess
import tempfile

DATA = Path("/var/lib/minicpm-go")
CONFIG = Path("/root/o5_config.json")
ROUTES = ("note", "history", "sessions", "files", "apps", "tasks")


def detach():
    if not CONFIG.is_file():
        return
    if CONFIG.is_symlink():
        raise ValueError("O5 config symlink")
    old = CONFIG.read_bytes()
    d = json.loads(old)
    custom = d.get("tools", {}).get("custom", {})
    token = (DATA / "voice.token").read_text().strip()
    kept = []
    for item in custom.get("http", []):
        if any(
            item.get("name") == "go_" + r
            and item.get("url") == "http://127.0.0.1:18766/v1/" + r
            and item.get("headers", {}).get("X-Go-Token") == token
            for r in ROUTES
        ):
            continue
        kept.append(item)
    if kept == custom.get("http", []):
        return
    if subprocess.run(["pgrep", "-x", "o5-harness-rs"], stdout=subprocess.DEVNULL).returncode != 1:
        raise SystemExit("Close O5 before detaching v0.1 hooks")
    custom["http"] = kept
    backup = CONFIG.with_name("o5_config.before-detach-" + secrets.token_hex(5) + ".bak")
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, delete=False) as f:
        f.write((json.dumps(d, ensure_ascii=False, indent=2) + "\n").encode())
        tmp = Path(f.name)
    if CONFIG.read_bytes() != old:
        raise RuntimeError("O5 changed")
    with os.fdopen(os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
        f.write(old)
    os.replace(tmp, CONFIG)
    print("Detached v0.1 hooks, backed up", backup)


if __name__ == "__main__":
    detach()
