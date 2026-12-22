"""Offline .rgbz compositor test. Use --board for read-only installed artwork.
No running display, camera API, app frames or writes to the installed desktop.
"""

from pathlib import Path
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zlib

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def build(tmp, env):
    source = ROOT / "native" / "tiles.c"
    flags = ["-O2", "-std=c11", "-Wall", "-Wextra", "-Werror"]
    if sys.platform == "win32":
        exe = tmp / "tiles29.exe"
        lib = Path(sys.prefix) / "Library"
        env["PATH"] = str(lib / "bin") + os.pathsep + env.get("PATH", "")
        cc = ROOT / "native" / ".cross21" / "ziglang" / "zig.exe"
        cmd = [cc, "cc", *flags, "-I" + str(lib / "include"), source, lib / "lib" / "zlib.lib"]
    else:
        exe = tmp / "tiles29"
        cmd = [shutil.which("gcc") or "cc", *flags, source, "-lz"]
    subprocess.run([*cmd, "-o", exe], cwd=tmp, env=env, check=True)
    return exe


def main(tmp, board):
    env = dict(os.environ)
    exe = build(tmp, env)
    sys.path.insert(0, str(board or (ROOT / "app")))
    import desktop_ui as ui

    if board:
        from registry import list_apps
        from session import verified, NATIVE, managed_python

        apps = list_apps()
        for a in apps:
            a["managed"] = managed_python(a["id"]) or (a["id"] in NATIVE and verified(a["id"]))
        sheets = board / "tiles"
    else:
        sys.path.insert(0, str(ROOT / "tools"))
        from tiles import sheet_data

        sheets = tmp
        apps = [dict(id="sample" + str(i), name="Demo " + str(i), managed=True) for i in range(9)]
        apps.append(dict(id="minicpm_go", name="Go", managed=True))
        for name, data in sheet_data(apps):
            (tmp / name).write_bytes(data)
        for style in range(4):
            raw = ui._panorama(style).tobytes()
            (tmp / f"sky-{style}.rgbz").write_bytes(
                ui._sheet_key([], style, 0).encode() + zlib.compress(raw, 1)
            )

    items = sorted(apps, key=lambda a: ui.PRIORITY.get(a["id"], 2))
    count = (len(items) + ui.PAGE_SIZE - 1) // ui.PAGE_SIZE
    if not 1 <= count <= 16:
        raise ValueError("expected 1..16 baked pages")
    cases = 0
    for style in range(4):
        sky = sheets / f"sky-{style}.rgbz"
        skey = ui._sheet_key([], style, 0)
        bg = ui._unpack(sky, 640 * 480 * 3, skey)
        if bg is None:
            raise ValueError(f"stale sky {style}")
        for page in range(count):
            entries = items[page * ui.PAGE_SIZE : (page + 1) * ui.PAGE_SIZE]
            pkey = ui._sheet_key(entries, page, count)
            layer = sheets / f"{page}.rgbz"
            cap = ui.ICON_BYTES + 3 * ui.DOCK[0] * ui.DOCK[1]
            data = ui._unpack(layer, cap, pkey)
            if data is None:
                raise ValueError(f"stale page {page}")
            expected = Image.frombytes("RGB", (640, 480), bg)
            icons = Image.frombytes("RGBA", ui.GRID, data[: ui.ICON_BYTES])
            expected.paste(icons, (0, ui.GRID_TOP), icons)
            expected.paste(Image.frombytes("RGB", ui.DOCK, data[ui.ICON_BYTES :]), (0, ui.GRID_END))
            args = [exe, sky, skey, layer, pkey]
            actual = subprocess.run(args, stdout=subprocess.PIPE, check=True, env=env).stdout
            if actual != expected.tobytes():
                raise AssertionError(f"RGB mismatch style {style} page {page}")
            if not cases:

                def reject(cmd, rc):
                    out = subprocess.run(cmd, stdout=subprocess.PIPE, env=env)
                    if out.returncode != rc or out.stdout:
                        raise AssertionError("invalid cache accepted")

                reject([exe, sky, ui._sheet_key([], 1, 0), layer, pkey], 2)
                reject([exe, sky, skey, layer, skey], 3)
                bad = tmp / "bad.rgbz"
                blob = layer.read_bytes()
                for candidate in (
                    blob[:-1],
                    blob + b"!",
                    pkey.encode() + zlib.compress(bytes(cap + 1)),
                ):
                    bad.write_bytes(candidate)
                    reject([exe, sky, skey, bad, pkey], 3)
            cases += 1
    print(
        f"tiles29: {count} pages x 4 styles, {cases} RGB matches, 5 malformed/stale inputs rejected"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--board", nargs="?", type=Path, const=Path("/maixapp/apps/pinea_desk"))
    with tempfile.TemporaryDirectory(prefix="tiles29-") as folder:
        main(Path(folder), parser.parse_args().board)
