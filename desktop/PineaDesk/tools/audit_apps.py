"""Read-only MaixCAM compatibility inventory. Run with python3 -I -B.

Only app.info, the PineaDesk adapter sources, and registered main.py files
are read. No plugin imports or code execution. A candidate still needs
manual review and board testing: helpers and dynamic calls are not resolved.
"""

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import warnings


LIMIT = 512 * 1024
SKIP = {"basic", "launcher", "pinea_desk"}
BRIDGES = {"maix.display.Display": "Surface", "maix.touchscreen.TouchScreen": "Input"}
KINDS = {"Surface": "display", "Input": "touch"}


def read(path):
    """Bound input size and decline links, FIFOs, devices and path escapes."""
    if path.resolve() != path or not path.is_file():
        raise ValueError("link")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as fp:
        info = os.fstat(fp.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            raise ValueError("invalid source")
        data = fp.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("oversize")
        return data


def parse(data):
    # Decode explicitly, never import an encoding requested in source text.
    # Parser warnings can echo a source line to stderr.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(data.decode("utf-8-sig"))


def adapter(desk):
    """Inspect PineaDesk as data, including the two classes nested in serve()."""
    methods = {}
    for node in ast.walk(parse(read(desk / "client.py"))):
        if isinstance(node, ast.ClassDef) and node.name in KINDS:
            methods[node.name] = {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
    config = {}
    for node in parse(read(desk / "session.py")).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            key = node.targets[0].id
            if key in ("ALLOWED", "EXPERIMENTAL"):
                config[key] = ast.literal_eval(node.value)
    if set(methods) != set(KINDS) or not all(
        isinstance(config.get(k), dict) for k in ("ALLOWED", "EXPERIMENTAL")
    ):
        raise ValueError("unsupported adapter")
    return methods, config


def entries(root):
    # Mirror registry.py and preserve the declared exec. Also report stale
    # registrations instead of silently promoting an alternate main.py.
    table = {}
    current = None
    for line in read(root / "app.info").decode("utf-8-sig", "replace").splitlines():
        line = line.strip()
        if line.startswith("["):
            current = None
            match = re.fullmatch(r"\[([a-zA-Z0-9_][a-zA-Z0-9_-]{0,254})\]\s*(?:[#;].*)?", line)
            if match and match[1].lower() not in SKIP and match[1] not in table:
                current = match[1]
                table[current] = ""
        elif current and line.partition("=")[0].strip().lower() == "exec":
            table[current] = line.partition("=")[2].strip()
    for key, entry in table.items():
        folder = root / key
        choices = ("main.sh", "main.py", key)
        kind = "invalid"
        if (not entry or entry in choices) and not folder.is_symlink():
            for name, label in zip(choices, ("shell", "python", "native")):
                path = folder / name
                if (not entry or name == entry) and not path.is_symlink() and path.is_file():
                    kind = label
                    break
        yield key, kind


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = dotted(node.value)
        if prefix:
            return prefix + "." + node.attr
    return ""


class Scan(ast.NodeVisitor):
    """Resolve ordinary Maix imports, constructor aliases and self attributes."""

    def __init__(self, methods, folder=None):
        self.methods = methods
        self.folder = folder
        self.aliases = {}
        self.values = {}
        self.uses, self.risks, self.unsupported = set(), set(), set()

    def ref(self, node):
        if isinstance(node, ast.Call):
            return BRIDGES.get(self.ref(node.func), "")
        name = dotted(node)
        if name in self.aliases:
            return self.aliases[name]
        if isinstance(node, ast.Attribute):
            owner = self.ref(node.value)
            return owner + "." + node.attr if owner else ""
        return name

    def check_helper(self, module):
        # Only check for a local import's presence. Never read its contents.
        if self.folder and module:
            base = self.folder / module.split(".")[0]
            if base.with_suffix(".py").is_file() or base.is_dir():
                self.risks.add("helpers")

    def visit_Import(self, node):
        for item in node.names:
            first = item.name.split(".")[0]
            self.check_helper(first)
            self.aliases[item.asname or first] = item.name if item.asname else first

    def visit_ImportFrom(self, node):
        if node.level:
            self.risks.add("helpers")
        self.check_helper(node.module)
        for item in node.names:
            if item.name == "*":
                self.risks.add("wildcard")
            elif node.module:
                self.aliases[item.asname or item.name] = node.module + "." + item.name

    def value(self, node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            value = self.value(node.operand)
            if isinstance(value, int):
                return -value
        return self.values.get(dotted(node), Ellipsis)

    def visit_Assign(self, node):
        self.generic_visit(node)
        for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
            name = dotted(target)
            if name:
                self.aliases[name] = self.ref(node.value)
                self.values[name] = self.value(node.value)

    visit_AnnAssign = visit_Assign

    def visit_Constant(self, node):
        if not isinstance(node.value, str):
            return
        if node.value.startswith(("/dev/fb", "/dev/input/", "/dev/dri/", "/dev/uinput")):
            self.risks.add("raw-io")
        elif node.value.startswith("/dev/video"):
            self.uses.add("camera")
        elif node.value.startswith("/dev/snd/"):
            self.uses.add("audio")
        elif node.value in ("arecord", "/usr/bin/arecord"):
            self.uses.add("mic")
        elif node.value in ("aplay", "/usr/bin/aplay"):
            self.uses.add("audio")

    def dimensions(self, node):
        names = ("width", "height", "format", "device", "open")
        args = dict(zip(names, node.args))
        args.update({kw.arg: kw.value for kw in node.keywords})
        if None in args or any(isinstance(a, ast.Starred) for a in node.args):
            self.risks.add("dynamic-args")
        if len(node.args) > len(names) or set(args) - set(names) - {None}:
            self.unsupported.add("display.args")
        for key, allowed in (("width", (-1, 640)), ("height", (-1, 480)), ("device", (None, ""))):
            if key in args:
                value = self.value(args[key])
                if value is Ellipsis:
                    self.risks.add("dynamic-" + key)
                elif value not in allowed:
                    self.unsupported.add("display." + key)
        if "format" in args and not self.ref(args["format"]).endswith("FMT_RGB888"):
            self.risks.add("format")

    def visit_Call(self, node):
        name = self.ref(node.func)
        owner, _, method = name.rpartition(".")
        if name in BRIDGES:
            kind = BRIDGES[name]
            self.uses.add(KINDS[kind])
            if kind == "Surface":
                self.dimensions(node)
            elif node.args or node.keywords:
                self.risks.add("touch-args")
        elif owner in KINDS:
            if method not in self.methods[owner]:
                self.unsupported.add(KINDS[owner] + "." + method[:48])
            elif owner == "Surface" and method == "show":
                self.uses.add("show")
        elif owner in ("maix.display", "maix.touchscreen"):
            self.unsupported.add(owner[5:] + "." + method[:48])
        elif name in ("maix.app.switch_app", "maix.app.exit"):
            self.uses.add("handoff")
            self.risks.add("lifecycle")
        elif name in ("eval", "exec", "__import__", "getattr", "importlib.import_module"):
            self.risks.add("dynamic")
        elif name.startswith(
            (
                "subprocess.",
                "os.exec",
                "os.spawn",
                "os.system",
                "os.popen",
                "ctypes.",
                "multiprocessing.",
                "os.fork",
                "os.kill",
                "os._exit",
            )
        ):
            self.risks.add("process")
        elif name.startswith(("maix.key.", "maix.peripheral.key.", "maix.comm.")):
            self.risks.add("listener")
        elif name.startswith(("maix.sys.", "maix.system.", "maix.app.set_", "maix.app.install")):
            self.risks.add("system")
        elif name.startswith(("maix.camera.", "cv2.VideoCapture", "picamera")):
            self.uses.add("camera")
        elif name.startswith(
            (
                "maix.audio.Recorder",
                "maix.audio.record",
                "sounddevice.rec",
                "pyaudio.",
                "maix.speech.",
            )
        ):
            self.uses.add("mic")
        elif name.startswith(("maix.audio.", "sounddevice.")):
            self.uses.add("audio")
        elif name.startswith(("maix.nn.", "maix.llm.", "maix.vlm.")):
            self.uses.add("model")
        elif name.startswith(
            (
                "maix.peripheral.",
                "maix.pinmap.",
                "maix.gpio.",
                "maix.uart.",
                "maix.i2c.",
                "maix.spi.",
                "maix.pwm.",
            )
        ):
            self.uses.add("peripheral")
        elif name.startswith(
            (
                "requests.",
                "http.client.",
                "urllib.request.",
                "socket.",
                "websocket",
                "maix.network.",
            )
        ):
            self.uses.add("network")
        self.generic_visit(node)


def inspect(root, key, kind, methods, config):
    row = dict(
        id=key,
        entry=kind,
        route="exclusive",
        fit="exclusive",
        uses=[],
        unsupported=[],
        risks=[],
        sha256="",
    )
    if kind != "python":
        return row
    path = root / key / "main.py"
    scan = Scan(methods, path.parent)
    try:
        data = read(path)
        row["sha256"] = hashlib.sha256(data).hexdigest()
        secure = os.name == "posix" and all(
            not a.st_uid and not (a.st_mode & 0o022) for a in (path.stat(), path.parent.stat())
        )
        if not secure:
            scan.risks.add("ownership")
        for mode, table in (("managed", config["ALLOWED"]), ("trial", config["EXPERIMENTAL"])):
            if key in table:
                row["route"] = mode if secure and row["sha256"] == table[key] else "unverified"
                break
        scan.visit(parse(data))
    except (ValueError, OSError, SyntaxError, RuntimeError, OverflowError):
        row["risks"] = ["unreadable"]
        return row
    if "show" not in scan.uses:
        scan.risks.add("no-show")
    row.update(
        uses=sorted(scan.uses), risks=sorted(scan.risks), unsupported=sorted(scan.unsupported)
    )
    row["fit"] = "unsupported" if scan.unsupported else "review" if scan.risks else "candidate"
    return row


def audit(root, desk):
    root = Path(root).resolve()
    methods, config = adapter(Path(desk).resolve())
    return [inspect(root, key, kind, methods, config) for key, kind in entries(root)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/maixapp/apps"))
    parser.add_argument("--desk", type=Path, help="directory containing client.py and session.py")
    parser.add_argument("--json", action="store_true", help="print JSON instead of TSV")
    args = parser.parse_args(argv)
    local = Path(__file__).resolve().parents[1] / "app"
    desk = args.desk or (local if (local / "client.py").is_file() else args.root / "pinea_desk")
    try:
        rows = audit(args.root, desk)
    except (OSError, ValueError, SyntaxError, RuntimeError, OverflowError, TypeError):
        parser.error("cannot inspect app.info or PineaDesk adapter, check --root and --desk")
    if args.json:
        json.dump(rows, sys.stdout, separators=(",", ":"))
        print()
    elif rows:
        print("\t".join(rows[0]))
        for row in rows:
            print(
                "\t".join((",".join(v) if isinstance(v, list) else v) or "-" for v in row.values())
            )


if __name__ == "__main__":
    main()
