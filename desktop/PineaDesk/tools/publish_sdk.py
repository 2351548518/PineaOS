"""Paired desktop, Go and shared SDK update with distinct rollback identities."""

import sys, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_frontend as release
from publish_frontend import APP, GO, SRC, PROJECTS, CHANGES, LIVE, RUNTIME, digest, secure, restore

release.TAG = "native22-"
release.EXTRA = (APP / "shell_core.py",)
for n in (
    "shell_core",
    "navigation",
    "session",
    "client",
    "overlay",
    "system_bar",
    "pacing",
    "overview",
):
    CHANGES[APP / (n + ".py")] = SRC / "app" / (n + ".py")
CHANGES[GO / "main.py"] = PROJECTS / "MiniCPM_Go/app/main.py"


def check():
    current, stage = release.preflight()
    assert "BACK_INPUT = 1" in stage.read_text()
    assert digest(CHANGES[GO / "main.py"]) in CHANGES[APP / "session.py"].read_text()
    assert len(set(map(release.slot, CHANGES))) == len(CHANGES)
    if current.name == "rust-1p_sv3pp":
        assert (
            digest(secure(current / RUNTIME))
            == "49a9df90bedd9f2e211119ebd353bc4679fddd75c40990b116698bae5e597b74"
        )
        assert (
            digest(secure(GO / "main.py"))
            == "9f6421e6b7aaaa0ab7ff56bf6a88ac0c761341b4b21bf87760345e0e50c92a3e"
        )
        assert (
            digest(secure(release.FRONT))
            == "151d9de1118d9fe91bc47259cbb8ba86bceeaaccd30f1f7b0aeccbabe9d70fe9"
        )
    else:
        assert digest(secure(current / RUNTIME)) == digest(stage)
        assert digest(secure(GO / "main.py")) == digest(CHANGES[GO / "main.py"])
    print("Checked", len(CHANGES), "files, SDK revision", current.name)


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    if sys.argv[1:] == ["--check"]:
        check()
    elif sys.argv[1:] == ["--idle-install"]:
        check()
        release.publish()
    elif len(sys.argv) >= 3 and sys.argv[1] in ("--check-restore", "--idle-restore"):
        restore(sys.argv[2:], sys.argv[1] == "--check-restore")
    else:
        raise SystemExit(
            "use --check, --idle-install, --check-restore or --idle-restore native22-<id> ..."
        )
