"""Board-only read-path regression for the installed native foreground bridge.

Run: /usr/local/bin/python3 -IBu /tmp/qa_reads.py
Each request uses the production one-line JSON + optional RGB wire protocol.
No returned text, file names, session ids, telemetry or image bytes are printed.
"""

from contextlib import contextmanager
from pathlib import Path
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import time

APP = Path("/maixapp/apps/minicpm_go")
BRIDGE = APP / "bridge54.py"
REQUESTS = (
    "ws.sessions ws.permissions ws.files ws.records ws.search ws.goals ws.automation "
    "ws.favorites ws.templates ws.memory ws.skills ws.quick ws.metrics ws.log ws.usage "
    "ws.background ws.screen ws.gestures ws.apps ws.receipt "
    "addon.home addon.agents addon.a.cards addon.a.new addon.team addon.plugins addon.p.new "
    "addon.exchange addon.code addon.community addon.ssh addon.mcp "
    "pet.home pet.settings pet.skins pet.reactions pet.focus pet.lab"
).split()
PET_SPRITES = {"pet.home", "pet.settings", "pet.skins", "pet.reactions", "pet.focus"}
# These pages normally create empty state or synchronize completion/XP. Always
# use a disposable new profile for that state, never the owner's private DB.
ISOLATE = ("memory", "skills", "favorites", "templates", "goals")
ALLOWED = {
    "timeline",
    "background",
    "info",
    "sessions",
    "apps",
    "files",
    "tasks",
    "agent",
    "search",
    "history",
}


def _require(ok):
    if not ok:
        raise ValueError("invalid")


@contextmanager
def _guard(tmp):
    active = True

    def check(event, args):
        if not active:
            return
        if event == "socket.connect":
            _require(args[1] == ("127.0.0.1", 18766))
        elif event in ("subprocess.Popen", "os.exec", "os.system", "os.posix_spawn"):
            raise PermissionError()
        elif event == "open":
            name, mode, flags = args
            if not isinstance(name, int):
                path = Path(os.fsdecode(name))
                if str(path).startswith("/dev/") and str(path) not in ("/dev/null", "/dev/urandom"):
                    raise PermissionError()
                if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                    _require(tmp in path.resolve().parents)
        elif event in (
            "os.remove",
            "os.rename",
            "os.rmdir",
            "os.mkdir",
            "os.chmod",
            "os.unlink",
            "sqlite3.connect",
        ):
            for name in args[: 2 if event == "os.rename" else 1]:
                if not isinstance(name, int):
                    _require(tmp in Path(os.fsdecode(name)).resolve().parents)

    sys.addaudithook(check)
    try:
        yield
    finally:
        active = False


def _child(op):
    _require(op in REQUESTS or op == "pet.model")
    sys.path.insert(0, str(APP))
    with (
        tempfile.TemporaryDirectory(prefix="minicpm-read-", dir="/tmp") as directory,
        _guard(Path(directory).resolve()),
    ):
        tmp = Path(directory).resolve()
        import harness

        original = harness.call

        def readonly(route, **fields):
            _require(route in ALLOWED)
            _require(fields.get("op", "list") in ("list", "get", "log"))
            # The native file browser creates the workspace directory when
            # listing for the first time. Avoid that initialization in QA.
            if route == "files" and not (harness.DATA / "files" / fields["_sid"]).is_dir():
                return dict(files=[])
            return original(route, **fields)

        harness.call = readonly
        if op.startswith("addon."):
            import addons54
            import extensions
            import agents
            import background

            addons54.CACHE = tmp / "addon-cache"
            background.UI = agents.STATE = extensions.STATE = tmp
        elif op.startswith("pet."):
            import background

            background.UI = tmp
        elif op[3:] in ISOLATE:
            import agent_context
            import productivity54

            agent_context.DATA = agent_context.UI = productivity54.STATE = tmp
        runpy.run_path(str(BRIDGE), run_name="__main__")
        _require(not any(k in sys.modules for k in ("panel", "client", "chat_ui", "PIL", "maix")))


def _read(sid, op, arg=""):
    payload = dict(sid=sid, op=op, arg=arg, text="", confirmed=False, photo="")
    child = subprocess.run(
        [sys.executable, "-IBu", str(Path(__file__).resolve()), "--request", op],
        input=json.dumps(payload).encode(),
        cwd=APP,
        timeout=15,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    _require(child.returncode == 0 and 0 < len(child.stdout) <= 2 * 1024 * 1024)
    packet, parts, pixels = child.stdout.partition(b"\n")
    _require(parts and len(pixels) == (76800 if op in PET_SPRITES else 0))
    view = json.loads(packet)
    _require(isinstance(view, dict) and view.get("title") and view["title"] != "操作未完成")
    _require(not any(view.get(name) for name in ("launch", "play", "exit", "home", "photo")))
    _require(
        len(view.get("body", "").encode()) <= 24000
        and len(view.get("refresh_arg", "").encode()) <= 4096
    )
    rows = view.get("rows", [])
    _require(type(rows) is list and len(rows) <= 100)
    for row in rows:
        _require(type(row) is dict and row.get("label") and row.get("op"))
        _require(re.fullmatch("[a-zA-Z0-9_.-]+", row["op"]))
        for key in ("label", "op", "arg", "hint", "prefill", "confirm", "input"):
            text = row.get(key, "")
            _require(type(text) is str and "\0" not in text and len(text.encode()) <= 4096)
        for key in ("danger", "secret"):
            _require(type(row.get(key, False)) is bool)
    return rows


def main():
    _require(sys.platform == "linux" and BRIDGE.is_file() and not BRIDGE.is_symlink())
    sys.path.insert(0, str(APP))
    from harness import call

    sid = str(call("timeline")["session"]["id"])
    _require(re.fullmatch(r"[1-9][0-9]{0,17}", sid))
    jobs = [(op, "") for op in REQUESTS]
    failures = 0
    for op, arg in jobs:
        begin = time.monotonic()
        try:
            rows = _read(sid, op, arg)
            if op == "pet.lab":
                # This static model catalog never dispatches lab.start.
                _require(0 < len(rows) <= 32)
                for row in rows:
                    _require(
                        row["op"] == "pet.model" and re.fullmatch("[a-z_0-9]{1,24}", row["arg"])
                    )
                jobs.extend(("pet.model", r["arg"]) for r in rows)
            result = dict(op=op, ok=True, rows=len(rows))
        except Exception:
            result = dict(op=op, ok=False)
            failures += 1
        result["ms"] = round((time.monotonic() - begin) * 1000)
        print(json.dumps(result), flush=True)
    print(json.dumps(dict(total=len(jobs), passed=len(jobs) - failures, failed=failures)))
    return int(bool(failures))


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--request":
            _child(sys.argv[2])
        elif len(sys.argv) == 1:
            sys.exit(main())
        else:
            sys.exit(2)
    except Exception:
        if len(sys.argv) == 1:
            print('{"bootstrap":false}')
        sys.exit(2)
