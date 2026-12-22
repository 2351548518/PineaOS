"""Map checkout sources to the flat module names of the display client."""

from io import BytesIO
from pathlib import Path
import tokenize

ROOT = Path(__file__).resolve().parents[1]
MODULES = {"system_bar.py": "status_bar/system_bar.py"}
BRIDGE = b"# PineaDesk source bridge."


def published_name(name):
    """Preserve the Python module ABI shared with already installed SDK clients."""
    return "operator51.py" if name == "screen_operator.py" else name


def published_bytes(path):
    """Translate import identifiers only. Preserve strings, comments and line numbers."""
    data = path.read_bytes()
    if path.name not in ("agent_bridge.py", "session.py"):
        return data
    tokens = []
    for token in tokenize.tokenize(BytesIO(data).readline):
        if token.type == tokenize.NAME and token.string == "screen_operator":
            token = token._replace(string="operator51")
        tokens.append(token)
    return tokenize.untokenize(tokens)


def app_source(name, root=ROOT):
    if not name or Path(name).name != name or name in (".", "..") or any(c in name for c in "/\\:"):
        raise ValueError("Expected one release filename")
    path = root / "app" / name
    if name == "operator51.py":
        source = path.with_name("screen_operator.py")
        if source.exists():
            if path.exists() or path.is_symlink():
                raise ValueError("Duplicate screen operator")
            path = source
    if name in MODULES:
        if path.resolve(strict=True) != path:
            raise ValueError("Invalid module path")
        with path.open("rb") as stream:
            # A flattened staging tree already contains the actual Python source.
            grouped = root / MODULES[name]
            if stream.read(len(BRIDGE)) == BRIDGE:
                path = grouped
            elif grouped.exists():
                raise ValueError(f"Ambiguous source for {name}")
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError(f"Unsafe app source: {name}")
    return path


# Old board-side builders copy individual files under native/ to a temporary tree.
# Export those entry points explicitly, without copying the checkout or SDK caches.
NATIVE = {
    "camera_vo.cpp": "../../hardware/display",
    "settings_vo.cpp": "../../hardware/display",
    "pineadesk.hpp": "../../hardware/display",
    "session_manager.cpp": "launcher",
    "window_manager.h": "window",
    "window_manager.cpp": "window",
    "window_status.cpp": "window",
    "window_surface.cpp": "window",
    "shell_gestures.rs": "gestures",
    "shade.rs": "control_center",
    "layers.rs": "compositor",
    "blit.rs": "compositor",
}


def native_source(name, root=ROOT):
    directory = NATIVE[name]
    stub = root / "native" / name
    group = (
        root.parents[1] / "hardware/display"
        if directory == "../../hardware/display"
        else root / directory
    )
    source = group / name
    for path in (stub, source):
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f"Unsafe native source: {name}")
    link = f'"../{directory}/{name}"'
    directive = f"include!({link});" if name.endswith(".rs") else f"#include {link}"
    data = stub.read_bytes()
    if data.splitlines().count(directive.encode()) != 1:
        raise ValueError(f"Invalid native bridge: {name}")
    # Keep blit.rs crate attributes and mod declarations before its implementation.
    return data.replace(directive.encode(), source.read_bytes(), 1)


def export_overlay(destination, root=ROOT):
    """Create only the moved sources for an old, flat staging recipe."""
    files = {"native/" + name: native_source(name, root) for name in NATIVE}
    files.update({"app/" + name: app_source(name, root).read_bytes() for name in MODULES})
    files["tools/desk_sources.py"] = Path(__file__).read_bytes()
    destination.mkdir(exist_ok=False)
    for name, data in files.items():
        path = destination / name
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as output:
            output.write(data)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Export the legacy flat layout of the moved modules"
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="New directory for the source overlay"
    )
    export_overlay(parser.parse_args().output)
