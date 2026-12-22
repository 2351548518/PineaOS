"""Read-only audit of installed pages. Compare known code only, never user data."""

from pathlib import Path
import hashlib, json, sys

BASE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from assemble import NAMES, sdk_sources


def files():
    result = {}
    for name in [*NAMES, "PineaSDK"]:
        root = BASE / ("frameworks" if name == "PineaSDK" else "apps") / name
        if name != "PineaSDK":
            result[name + "/libapp.so"] = hashlib.sha256(
                (root / "build/libapp.so").read_bytes()
            ).hexdigest()
        source = root / "app"
        for file in (
            sdk_sources(source, staged=False) if name == "PineaSDK" else source.glob("*.py")
        ):
            if name == "PineaSDK":
                key = "sdk"
            else:
                if not file.name.endswith("_adapter.py") and file.name != "settings_wireless.py":
                    continue
                key = name
            result[key + "/" + file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    return result


# Only unprivileged metadata is sent to the board. Do not start any application.
AUDIT = r"""
import sys,hashlib,json
from pathlib import Path
sys.path.insert(0,"/maixapp/apps/pinea_desk")
from session import (SDK_PAGES,SDK_ROOT,SDK_NATIVE,SDK_ENTRY,SDK_EXEC,APPS,SDK_REPLACED,
                     sdk_ready,managed_python,verified_port)
from registry import list_apps
code=json.load(sys.stdin)
wanted={n.split('/')[0] for n in code if n.endswith('/libapp.so')}
present={row['id'] for row in list_apps()}
assert wanted==SDK_PAGES and (wanted|{'minicpm_go'})<=present
root=SDK_ROOT.resolve(strict=True)
assert root.parent==SDK_ROOT.parent
def digest(file):
    assert file.resolve()==file and file.is_file() and file.stat().st_uid==0
    with file.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
for name,sha in code.items():
    assert digest(root/name)==sha
for name in sorted(wanted):
    assert sdk_ready(name)
    assert (verified_port(name) if name in ("photos","settings") else managed_python(name))
    if name in SDK_REPLACED:
        native=name in SDK_NATIVE
        assert digest(APPS/name/(name if native else "main.py"))==(SDK_EXEC if native else SDK_ENTRY)
assert SDK_ROOT.resolve()==root
print(json.dumps({"icons":len(present),"pages":len(wanted),"replaced":len(SDK_REPLACED),
                  "files":len(code),"revision":root.name}))
"""


def audit(transport):
    import shlex

    with transport.open_session() as channel:
        channel.settimeout(45)
        channel.exec_command("python3 -I -B -c " + shlex.quote(AUDIT))
        channel.sendall(json.dumps(files()).encode("ascii"))
        channel.shutdown_write()
        response = channel.makefile("rb").read(2049)
        if channel.recv_exit_status() or len(response) > 2048:
            raise RuntimeError(
                "Installation mismatch. Check the current SDK, entries and desktop version."
            )
    return json.loads(response)


if __name__ == "__main__":
    if sys.argv[1:] != ["--verify"]:
        raise SystemExit("Use --verify")
    sys.path.insert(0, str(BASE / "agent/MiniCPM_Go/tools"))
    import board

    with board.connect() as tr:
        print(audit(tr))
