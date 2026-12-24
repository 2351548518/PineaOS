"""Assemble an allow-listed PineaOS zipapp from prepared ARM64 build products."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
DESK = ROOT / "desktop/PineaDesk"
GO = ROOT / "agent/MiniCPM_Go"
SDK = ROOT / "frameworks/PineaSDK"
NATIVE = ROOT / "build/public"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import installer
import runtime_release


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf-8").strip()


def check(condition, problem):
    if not condition:
        raise ValueError(problem)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def assemble(put):
    desk = runpy.run_path(str(DESK / "native/compile_frontend.py"))
    sources = {k + ".py": v for k, v in desk["inputs"]().items()}
    pins = json.loads((DESK / "native/frontend21.json").read_bytes())
    frontend = DESK / "native/frontend21"
    check(pins["elf"] == sha(frontend.read_bytes()), "stale desktop binary")
    check(pins["modules"] == {k: sha(v) for k, v in sources.items()}, "recompile desktop modules")
    put(installer.FRONTEND, frontend, 0o755)
    put(installer.SESSION, NATIVE / "pineadesk-session", 0o755)
    home = "maixapp/apps/pinea_desk/"
    for name, data in sources.items():
        put(home + name, data)
    for name in ("app.yaml", "icon.png", "startup.png"):
        put(home + name, DESK / "app" / name)
    put(home + "libpineadesk_blit.so", DESK / "native/libpineadesk_blit.so")
    for name in (
        "libdisplay24.so",
        "libsettings_vo.so",
        "libcamera_vo.so",
        "settings_prepare",
        "camera_prepare",
    ):
        put(home + name, NATIVE / name, 0o644 if name.endswith(".so") else 0o755)

    layout = runpy.run_path(str(GO / "tools/layout.py"))
    scripts = layout["inventory"](python_only=True)
    app = "maixapp/apps/minicpm_go/"
    go_ui = GO / "build/ui53/go-ui53"
    guards = layout["frontend_pins"](sources["session.py"])
    check(guards["GO_PROGRESS_ELF"] == sha(go_ui.read_bytes()), "rebuild MiniCPM Go UI")
    check(guards["GO53_ENTRY"] == sha(scripts["main.py"].read_bytes()), "unknown MiniCPM entry")
    put(app + "go-ui53", go_ui, 0o755)
    for name, path in scripts.items():
        put(app + name, path)
    for name in (
        "app.yaml",
        "icon.png",
        "startup.png",
        "ui/chat/pinyin.txt",
        "addons/community.json",
    ):
        put(app + Path(name).name, GO / "app" / name)
    for name in ("libgo_voice52.so", "libpreview.so", "libobserve.so", "libgoaudio.so"):
        put(app + name, NATIVE / name)

    backend = "opt/pineacam/minicpm-go/"
    for name in ("go-agent", "goctl", "go-terminal", "go-plugin", "minicpm-go"):
        put(backend + name, NATIVE / name, 0o755)
    for name in ("terminal_worker.py", "worker.py", "web/index.html", "web/ui.js"):
        put(backend + name, GO / name)
    for skill, ref in (
        ("board-status", "readings"),
        ("screen", "navigation"),
        ("workspace", "files"),
    ):
        for name in (f"skills/{skill}/SKILL.md", f"skills/{skill}/references/{ref}.md"):
            put(backend + name, GO / name)
    for stem in (
        "schema harness sequence extensions team_worker agents agent_loop ambient_reply "
        "ambient_persona ambient_voice pinea_models pinea_device agent_context agent_store "
        "agent_memory agent_skills skill_packages run_receipt"
    ).split():
        put(backend + "app/" + stem + ".py", scripts[stem + ".py"])

    sdk = runpy.run_path(str(SDK / "tools/assemble.py"))
    base = installer.RELEASE + "/"
    for src in sdk["sdk_sources"](SDK / "app"):
        if src.name == "pinea-studio":
            check(
                sha(src.read_bytes()).encode() in sources["session.py"],
                "unrecognized native model client",
            )
        put(base + "sdk/" + src.name, src, 0o755 if src.name == "pinea-studio" else 0o644)
    # Always rebuild outside the developer's SDK bundle directory. A private
    # build at apps/gesture_classifier/build may contain embedded model data.
    public = NATIVE / "device"
    build = runpy.run_path(str(SDK / "build.py"))
    build["build_apps"](["gesture_classifier"], packages=True, output=public, local_weights=False)
    names = sorted(sdk["NAMES"])
    check(len(set(names)) == len(names) == 51, "review new app inventory before publication")
    for name in names:
        folder = ROOT / "apps" / name
        target = (public / "apps" / name if name == "gesture_classifier" else folder) / "build"
        paths = {"libapp.so": target / "libapp.so"}
        if name == "gesture_classifier":
            check(
                installer.WEIGHTS.encode() in paths["libapp.so"].read_bytes(),
                "expected device model loader",
            )
            put(installer.CONVERTER, folder / "app/prepare_model.py")
        paths.update(
            {
                p.name: p
                for p in (folder / "app").glob("*.py")
                if p.name.endswith("_adapter.py") or p.name == "settings_wireless.py"
            }
        )
        with zipfile.ZipFile(target / (name + ".zip")) as bundle:
            meta = json.loads(bundle.read("bundle.json"))
        check(
            meta["abi"] == 16
            and meta["application"] == name
            and meta["target"] == "aarch64-unknown-linux-gnu",
            name,
        )
        check(
            meta["files"] == {f: sha(p.read_bytes()) for f, p in paths.items()},
            f"refresh {name} bundle",
        )
        for f, p in paths.items():
            put(base + name + "/" + f, p)
    for name in ("pinea-audio", "pinea-camera", "pinea-power"):
        put(
            "usr/local/libexec/pinea/" + name,
            ROOT / "services/target/aarch64-unknown-linux-gnu/release" / name,
            0o755,
        )
    put("opt/pineacam/bluetooth/pinea-bt", NATIVE / "pinea-bt", 0o755)
    put("usr/local/libexec/pinea-network", NATIVE / "pinea-network", 0o755)
    for unit in installer.UNITS:
        put("etc/systemd/system/" + unit, ROOT / "system/services" / unit)
    runtime_release.assemble(put)
    return names


def build(output, development=False):
    version = (ROOT / "VERSION").read_text(encoding="ascii").strip()
    check(
        re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-preview\.[0-9]+)?", version), "unexpected version"
    )
    if not development:
        check(not git("status", "--porcelain"), "build public assets from a clean checkout")
    tracked = set(git("ls-files").splitlines())
    output.mkdir(exist_ok=True, parents=True)
    name = f"PineaOS-{version}-pineacam-arm64" + ("-dev" if development else "") + ".pyz"
    dest = output / name
    partial = dest.with_suffix(".tmp")
    files = {}
    manifest = {
        "version": version,
        "commit": git("rev-parse", "HEAD"),
        "development": development,
        "files": files,
    }
    with zipfile.ZipFile(partial, "w") as z:

        def write(path, data):
            info = zipfile.ZipInfo(path)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)

        def put(path, src, mode=0o644):
            check(path not in files and installer.valid_path(path), path)
            if isinstance(src, Path):
                check(not src.is_symlink() and ROOT in src.resolve().parents, path)
                data = src.read_bytes()
                if not data.startswith(b"\x7fELF"):
                    check(src.relative_to(ROOT).as_posix() in tracked, f"untracked input {path}")
            else:
                data = src
            if mode == 0o755 or path.endswith(".so") or data.startswith(b"\x7fELF"):
                check(
                    data[:6] == b"\x7fELF\x02\x01" and data[18:20] == b"\xb7\x00",
                    f"expected ARM64 ELF {path}",
                )
            if path.endswith(".py"):
                compile(data, path, "exec")
            check(
                not re.search(
                    rb"(?i)[a-z]:[\\/](?:users|hardware)[\\/]|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:ghp_|sk-)[A-Za-z0-9_]{24,}",
                    data,
                ),
                f"private material in {path}",
            )
            files[path] = {"size": len(data), "mode": mode, "sha256": sha(data)}
            write("payload/" + path, data)

        write("__main__.py", Path(installer.__file__).read_bytes())
        for filename, source in runtime_release.modules().items():
            check(
                source.relative_to(ROOT).as_posix() in tracked and not source.is_symlink(), filename
            )
            body = source.read_bytes()
            compile(body, filename, "exec")
            write(filename, body)
        manifest["apps"] = assemble(put)
        write("manifest.json", json.dumps(manifest, sort_keys=True, indent=2).encode())
    with zipfile.ZipFile(partial) as z:
        installer.verify(z)
    partial.replace(dest)
    digest = sha(dest.read_bytes())
    dest.with_suffix(".pyz.sha256").write_bytes(f"{digest}  {name}\n".encode())
    print(name, len(files), "files", dest.stat().st_size, "bytes", digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--development", action="store_true", help="Mark the zipapp as a local test build"
    )
    parser.add_argument("--output", type=Path, default=ROOT / "output")
    args = parser.parse_args()
    build(args.output, args.development)
