"""Host-only source inventory and legacy board layout. See docs/LAYOUT.md."""

import argparse
import ast
import re
import hashlib
from importlib.util import spec_from_file_location
import os
from pathlib import Path, PureWindowsPath
import runpy
import shutil
import stat
import sys
import secrets
import time


ROOT = Path(__file__).resolve().parents[1]

FRONTEND_PINS = {
    "app/main.py": ("GO53_ENTRY",),
    "build/ui53/go-ui53": (
        "GO53_ELF",
        "GO53_PORTABLE_ELF",
        "GO53_MODULAR_ELF",
        "GO_FRONTEND_ELF",
        "GO_PROGRESS_ELF",
    ),
}


def frontend_pins(source):
    """Read literal desktop pins without importing the desktop or executing any code."""
    tree = ast.parse(source)
    fields = {key for keys in FRONTEND_PINS.values() for key in keys}
    result = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or target.id not in fields:
            continue
        value = node.value
        if (
            target.id in result
            or not isinstance(value, ast.Constant)
            or not isinstance(value.value, str)
            or not re.fullmatch(r"[0-9a-f]{64}", value.value)
        ):
            raise ValueError(f"Invalid or duplicate desktop pin: {target.id}")
        result[target.id] = value.value
    return result


# Only named artifacts may leave app/. Never glob credentials, notebooks,
# host libraries or caches into a release. Keep __file__-relative assets nearby.
GROUPS = {
    "": ("main.py", "app.yaml", "icon.png", "startup.png"),
    "ui/chat": ("pinyin.txt",),
    "ui/terminal": ("console.py",),
    "runtime": (
        "pinea_models.py",
        "pinea_device.py",
        "harness.py",
        "agent_context.py",
        "agent_store.py",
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
    ),
    "runtime/agents": ("agents.py", "agent_loop.py", "team_worker.py"),
    "runtime/tools": ("schema.py", "productivity.py", "workspace_run.py"),
    "memory": ("agent_memory.py",),
    "skills": ("agent_skills.py", "skill_packages.py"),
    "voice": ("headless54.py", "live.py", "protocol.py", "voice.wav", "media_diag.py", "duplex.py"),
    "automation": ("sequence.py", "run_receipt.py"),
    "automation/background": ("background.py", "gesture_runner.py"),
    "automation/screen": ("gestures.py", "observe.py", "operator_scope.py", "goal_operator.py"),
    "companions": (
        "pet_local.py",
        "pet_peek.py",
        "pet_vision.py",
        "pet_world.py",
        "buddy_cat.py",
        "buddy_cat.rgbz",
    ),
    "ambient": ("ambient_sensor.py", "ambient_reply.py", "ambient_persona.py", "ambient_voice.py"),
    "addons": ("extensions.py", "community.json"),
    "addons/node": ("node_plugins.py", "node_bundle.zip", "node_host.mjs"),
}
# Source filenames describe responsibilities. The flat arm64 ABI still dispatches
# these paths by name, including from binaries predating this repository.
SOURCE_NAMES = {
    "addons54.py": "addon_handlers.py",
    "agent_tools54.py": "agent_tools.py",
    "attachments57.py": "attachments.py",
    "bridge54.py": "ui_bridge.py",
    "companion54.py": "pet_runtime.py",
    "extension_tools54.py": "extension_tools.py",
    "headless54.py": "voice_session.py",
    "lab54.py": "lab_tools.py",
    "productivity54.py": "productivity_handlers.py",
    "workspace54.py": "workspace.py",
}
BOARD_NAMES = {value: key for key, value in SOURCE_NAMES.items()}


def source_name(name):
    return SOURCE_NAMES.get(name, name)


FILES = {name: folder for folder, names in GROUPS.items() for name in names}
if not SOURCE_NAMES.keys() <= FILES.keys() or len(
    {source_name(name).casefold() for name in FILES}
) != len(FILES):
    raise ValueError("Invalid grouped module mapping")
if len({name.casefold() for name in FILES}) != sum(map(len, GROUPS.values())):
    raise ValueError("Duplicate flat release name in GROUPS")


def _exists(path, *, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError(f"Refusing a symlink or reparse point: {path}")
    if not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode):
        raise ValueError(f"Unexpected file type: {path}")
    return True


def _app_source(base, name):
    if name not in FILES:
        raise ValueError(f"Unknown app artifact: {name}")
    parent = base
    for part in Path(FILES[name]).parts:
        parent = parent / part
        if not _exists(parent, directory=True):
            break
    choices = {base / name, base / FILES[name] / source_name(name)}
    matches = [p for p in choices if _exists(p.parent, directory=True) and _exists(p)]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one source for {name}, found {len(matches)}")
    return matches[0]


def source_path(root, relative):
    """Resolve a legacy deployment name on the host. Do not change the remote name."""
    name = PureWindowsPath(relative)
    if name.anchor or not name.parts or ".." in name.parts or ":" in str(name):
        raise ValueError(f"Expected a project-relative path: {relative}")
    root = Path(root).resolve()
    if name.parts[0].casefold() != "app":
        return root.joinpath(*name.parts)
    if len(name.parts) != 2 or not _exists(root / "app", directory=True):
        raise ValueError(f"Expected app/<flat filename>: {relative}")
    return _app_source(root / "app", name.name)


def inventory(root=ROOT, *, python_only=False):
    """Return {board filename: source path}, rejecting mixed or shadowed layouts."""
    base = Path(root).resolve() / "app"
    for folder in GROUPS:
        directory = base / folder
        if _exists(directory, directory=True):
            for path in directory.glob("*.py"):
                board = BOARD_NAMES.get(path.name, path.name) if folder else path.name
                if board not in FILES or (
                    folder and (FILES[board] != folder or source_name(board) != path.name)
                ):
                    raise ValueError(f"Unregistered Python source: {path}")
    files = {
        name: _app_source(base, name) for name in FILES if not python_only or name.endswith('.py')
    }
    if len({p.parent == base for name, p in files.items() if FILES[name]}) != 1:
        raise ValueError(
            "Mixed flat and grouped layouts. Finish or undo the interrupted move first."
        )
    return files


def _digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.digest()


def _verify(files, expected):
    for name, path in files.items():
        if _digest(path) != expected[name]:
            raise ValueError(f"Contents changed: {path}")


def migrate(root=ROOT, *, undo=False):
    """Move known artifacts without rewriting bytes. Roll back a failed operation."""
    files = inventory(root)
    base = files["main.py"].parent
    target = {
        name: base / name if undo else base / FILES[name] / source_name(name) for name in files
    }
    if files == target:
        return 0
    expected = {name: _digest(src) for name, src in files.items()}
    moved = []
    created = []
    try:
        for name, src in files.items():
            dst = target[name]
            if src == dst:
                continue
            directory = base
            for part in dst.parent.relative_to(base).parts:
                directory = directory / part
                if not _exists(directory, directory=True):
                    directory.mkdir()
                    created.append(directory)
            if _exists(dst):
                raise FileExistsError(dst)
            src.rename(dst)
            moved.append((src, dst))
        _verify(inventory(root), expected)
    except BaseException:
        for src, dst in reversed(moved):
            if _exists(src):
                raise FileExistsError(f"Cannot roll back over {src}. Original remains at {dst}")
            dst.rename(src)
        for directory in reversed(created):
            if not any(directory.iterdir()):
                directory.rmdir()
        raise
    return len(moved)


def _copy_verified(staging, out, expected):
    """Win32 directory sharing can deny a rename even after closing every file."""
    out.mkdir()
    marker = out / ".incomplete"
    created = []
    try:
        with marker.open("xb"):
            pass
        created.append(marker)
        for name in expected:
            dest = out / name
            with (staging / name).open("rb") as src, dest.open("xb") as target:
                created.append(dest)
                shutil.copyfileobj(src, target)
        _verify({name: out / name for name in expected}, expected)
        marker.unlink()
    except BaseException:
        for item in reversed(created):
            item.unlink(missing_ok=True)
        out.rmdir()
        raise


def flatten(root, destination):
    """Stage an explicit, byte-identical app/ tree. Return only verified exports."""
    files = inventory(root)
    out = Path(destination).absolute()
    if os.path.lexists(out) or out.resolve().is_relative_to(files["main.py"].parent):
        raise ValueError("Choose a new destination outside the source app/ directory")
    expected = {name: _digest(src) for name, src in files.items()}
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = out.parent / (".go-stage-" + secrets.token_hex(12))
    staging.mkdir(mode=0o755)
    try:
        for name, src in files.items():
            shutil.copyfile(src, staging / name)
        _verify({name: staging / name for name in files}, expected)
        if os.path.lexists(out):
            raise FileExistsError(out)
        # Windows indexers may briefly keep a newly copied asset open.
        # Recheck the destination before retrying the same-directory rename.
        for attempt in range(3):
            try:
                staging.rename(out)
                return out
            except PermissionError:
                if os.name != "nt" or os.path.lexists(out):
                    raise
                if attempt == 2:
                    _copy_verified(staging, out, expected)
                    break
                time.sleep(0.1 * (attempt + 1))
    finally:
        if _exists(staging, directory=True):
            for name in files:
                (staging / name).unlink(missing_ok=True)
            staging.rmdir()
    return out


class _BoardModules:
    """Resolve only pinned flat imports in host-side tests and tools."""

    def __init__(self, files):
        self.sources = {
            Path(name).stem: src
            for name, src in files.items()
            if name in SOURCE_NAMES and name != src.name
        }

    def find_spec(self, fullname, path=None, target=None):
        source = self.sources.get(fullname)
        if source is not None and path is None:
            return spec_from_file_location(fullname, source)
        return None


def activate(root=ROOT):
    """Register only the known local source directories for legacy top-level imports."""
    # Only import paths are needed here. Full checks, moves and releases still
    # require every resource, including files omitted from public checkouts.
    files = inventory(root, python_only=True)
    paths = list(dict.fromkeys(str(src.parent) for src in files.values()))
    sys.path[:] = paths + [p for p in sys.path if p not in paths]
    # Leave the board interpreter untouched. This function is host-only.
    sys.meta_path[:] = [finder for finder in sys.meta_path if not isinstance(finder, _BoardModules)]
    finder = _BoardModules(files)
    if finder.sources:
        sys.meta_path.insert(0, finder)
    return paths


def main(argv=None, *, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check layout and Python syntax without importing modules")
    sub.add_parser("migrate", help="organize sources once").add_argument(
        "--undo", action="store_true"
    )
    sub.add_parser("flatten", help="export to a new staging app directory").add_argument(
        "destination"
    )
    run = sub.add_parser("run", help="run a local project script")
    run.add_argument("script")
    run.add_argument("arguments", nargs=argparse.REMAINDER)
    sub.add_parser("test", help="run pytest with local app imports enabled")
    options, extra = parser.parse_known_args(argv)
    if extra and options.command not in ("run", "test"):
        parser.error("unexpected arguments: " + " ".join(extra))
    if options.command == "check":
        files = inventory(root)
        modules = [path for path in files.values() if path.suffix == ".py"]
        for path in modules:
            compile(path.read_bytes(), str(path), "exec")
        print(f"Verified {len(modules)} modules and {len(files) - len(modules)} resources")
    elif options.command == "migrate":
        print(f"Moved {migrate(root, undo=options.undo)} files")
    elif options.command == "flatten":
        print(flatten(root, options.destination))
    else:
        activate(root)
        sys.path.insert(0, str(Path(root).resolve()))
        if options.command == "run":
            extra += options.arguments
        if extra[:1] == ["--"]:
            extra = extra[1:]
        if options.command == "test":
            import pytest

            return pytest.main(extra or [str(Path(root) / "tests")])
        script = source_path(root, options.script)
        if script.suffix != ".py" or not _exists(script):
            raise ValueError(f"Expected a Python script: {script}")
        sys.path.insert(0, str(script.parent))
        sys.argv = [str(script), *extra]
        runpy.run_path(str(script), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
