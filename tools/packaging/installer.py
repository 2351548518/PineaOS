"""PineaOS installer. No downloads, partition writes, or firmware replacement."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

if __name__ != "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import pinea_components as ext

RELEASE = "opt/pineacam/rust-public"
LINK = "opt/pineacam/apps16"
FRONTEND = "usr/local/libexec/pineadesk/frontend21"
SESSION = "usr/local/libexec/pineadesk/pineadesk-session"
ACCOUNT = "minicpm-go"
DATA = "var/lib/minicpm-go"
STATE = "var/lib/pineaos-installer"
WEIGHTS = "/" + STATE + "/gesture.weights"
MODEL_SIZE = 18 * 41 * 8
CONVERTER = RELEASE + "/gesture_classifier/prepare_model.py"
GESTURE_INPUTS = (
    ("clf_dump.npz", 7354, "8207fa71eb9cd8a5b15ba8e4a758d38a7ed6fa33bca10f81e438b462b7f88582"),
    ("trainSets.npz", 629266, "bb522b3834122ce935a7a1cded615f17d97ddcd1f9e7df80057da1ca2a550399"),
)
INFO = "maixapp/apps/app.info"
STOCK = "maixapp/apps/launcher/launcher"
STOCK_HASH = "b0084505c4d02d15f858bf3b67ab269ea3e01a162fff5a3883eb08cdb83f8eea"
LAUNCHER = "launcher.service"
TEMP = "run/systemd/system/launcher.service.d/99-pineaos.conf"
BOOT = "etc/systemd/system/launcher.service.d/99-pineaos.conf"
ENTRY = b"\n[minicpm_go]\nname=MiniCPM Go\nname[zh]=MiniCPM Go\nexec=main.py\nicon=icon.png\nversion=0.14.0\nauthor=PineaOS contributors\ndesc=MiniCPM workspace\n"
SOCKETS = tuple("pinea-" + s + ".socket" for s in ("audio", "camera", "power", "bt"))
WANTS = SOCKETS + ("minicpm-go.service", "pinea-network.service")
UNITS = WANTS + tuple(s.replace(".socket", ".service") for s in SOCKETS)
START = (*WANTS, *ext.WANTS)
STOP = (*UNITS, *ext.WANTS, ext.REMOTE_SOCKET, Path(ext.MOUNT).name)
OWNED = (
    "maixapp/apps/pinea_desk",
    "maixapp/apps/minicpm_go",
    RELEASE,
    "opt/pineacam/minicpm-go",
    "usr/local/libexec/pineadesk",
    ext.STATUS.rstrip("/"),
    ext.REMOTE,
)
LIBS = "/usr/local/lib:/usr/lib:/opt/lib:/opt/usr/lib:/soc/lib:/opt/pineacam/minicpm-go/lib"
DROPIN = f"""[Unit]
Wants={' '.join(START)}
After={' '.join(START)}

[Service]
Type=exec
WorkingDirectory=/
ExecStart=
ExecStart=/{SESSION}
Restart=always
RestartSec=1
KillMode=mixed
TimeoutStopSec=10
Environment=LANG=C.UTF-8
Environment=LD_LIBRARY_PATH={LIBS}
Environment=PYTHONDONTWRITEBYTECODE=1
UMask=0022
""".encode()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def valid_path(path):
    if path in ext.FILES:
        return True
    if not re.fullmatch(r"[a-zA-Z0-9_./-]+", path) or any(
        part in ("", ".", "..") for part in path.split("/")
    ):
        return False
    if path.startswith((ext.REMOTE + "/", ext.STATUS)):
        return False
    if "gesture_classifier" in path.split("/"):
        return path in {
            CONVERTER,
            RELEASE + "/gesture_classifier/libapp.so",
            RELEASE + "/gesture_classifier/gesture_adapter.py",
        }
    if path in ("opt/pineacam/bluetooth/pinea-bt", "usr/local/libexec/pinea-network"):
        return True
    if path in {"usr/local/libexec/pinea/pinea-" + s for s in ("audio", "camera", "power")}:
        return True
    if path in {"etc/systemd/system/" + unit for unit in UNITS}:
        return True
    if not any(path.startswith(p + "/") for p in OWNED):
        return False
    return Path(path).suffix in {".so", ".py", ".md", ".png", ".yaml", ".html", ".js"} or Path(
        path
    ).name in {
        "pinea-studio",
        "go-ui53",
        "go-agent",
        "goctl",
        "go-terminal",
        "go-plugin",
        "minicpm-go",
        "pinyin.txt",
        "community.json",
        "frontend21",
        "pineadesk-session",
        "settings_prepare",
        "camera_prepare",
    }


def verify(z):
    entries = z.infolist()
    names = set(z.namelist())
    require(
        len(entries) == len(names) and len(entries) < 650, "duplicate or excessive archive entries"
    )
    require(
        sum(e.file_size for e in entries) < 288 * 1024 * 1024
        and all(not e.is_dir() and stat.S_ISREG(e.external_attr >> 16) for e in entries),
        "invalid archive types or size",
    )
    manifest = json.loads(z.read("manifest.json"))
    files = manifest["files"]
    require(
        names == {"__main__.py", "manifest.json", *ext.MODULES} | {"payload/" + s for s in files},
        "unexpected files",
    )
    for name, info in files.items():
        require(valid_path(name) and info["mode"] in (0o644, 0o755), f"unsafe entry {name}")
        entry = z.getinfo("payload/" + name)
        with z.open(entry) as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        require(
            entry.file_size == info["size"] and digest == info["sha256"], f"corrupt entry {name}"
        )
        if name in ext.PINNED:
            require(digest == ext.PINNED[name], f"unapproved asset: {name}")
        if name == ext.POLICY:
            require(ext.policy_ok(z.read(entry)), "remote MCP must start disabled")
    require(
        {
            FRONTEND,
            *ext.FILES,
            SESSION,
            "maixapp/apps/minicpm_go/main.py",
            "maixapp/apps/pinea_desk/main.py",
            RELEASE + "/sdk/pinea_runtime.py",
            CONVERTER,
            RELEASE + "/gesture_classifier/gesture_adapter.py",
            *("etc/systemd/system/" + u for u in UNITS),
        }
        <= set(files),
        "missing components",
    )
    apps = manifest["apps"]
    require(
        len(set(apps)) == len(apps) == 51
        and "gesture_classifier" in apps
        and all(RELEASE + "/" + a + "/libapp.so" in files for a in apps),
        "application inventory mismatch",
    )
    return manifest


def exists(path):
    return os.path.lexists(path)


def write(path, data, mode=0o600, owner=None, *, replace=False):
    """Create via the destination filesystem. Never follow or replace an unexpected file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            if isinstance(data, bytes):
                out.write(data)
            else:
                shutil.copyfileobj(data, out, 256 * 1024)
            out.flush()
            if owner is not None:
                os.fchown(fd, *owner)
            os.chmod(name, mode)
            os.fsync(fd)
        if replace:
            os.replace(name, path)
        else:
            os.link(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    if os.name == "posix":
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def run(*args):
    subprocess.run(args, check=True, timeout=55, stdin=subprocess.DEVNULL)


def ctl(*args):
    run("systemctl", *args)


def active(unit):
    return subprocess.run(["systemctl", "is-active", "--quiet", unit], timeout=10).returncode == 0


def ensure_regular(path):
    require(
        not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1,
        f"unexpected file {path}",
    )


class Install:
    def __init__(self, root, z):
        self.root = root
        self.z = z
        self.manifest = verify(z)
        self.files = self.manifest["files"]
        self.state = root / STATE
        self.info = root / INFO
        self.link = root / LINK
        self.runtime = root / TEMP
        self.boot = root / BOOT

    def guard(self, path):
        require(self.root in path.parents, "outside destination")
        for parent in path.parents:
            if parent == self.root:
                break
            if exists(parent):
                require(not parent.is_symlink() and parent.is_dir(), f"unexpected parent {parent}")
                if self.root == Path("/"):
                    st = parent.stat()
                    require(
                        st.st_uid == 0
                        and not st.st_mode & 0o002
                        and not (st.st_gid and st.st_mode & 0o020),
                        f"untrusted directory {parent}",
                    )

    def paths(self):
        for rel in (
            *self.files,
            *ext.GENERATED,
            LINK,
            TEMP,
            BOOT,
            STATE,
            INFO,
            STOCK,
            DATA,
            "var/lib/minicpm-go-ui",
        ):
            self.guard(self.root / rel)

    def fresh(self):
        self.paths()
        for rel in (*OWNED, *ext.GENERATED, LINK, TEMP, BOOT, STATE, *self.files):
            require(not exists(self.root / rel), f"already exists: /{rel}")
        ensure_regular(self.info)
        original = self.info.read_bytes()
        require(
            len(original) + len(ENTRY) < 1048576
            and b"[minicpm_go]" not in original
            and b"[pinea_desk]" not in original,
            "incompatible app.info",
        )
        for name in (b"benchmark", b"settings", b"modelbest_update", b"camera"):
            require(
                original.count(b"[" + name + b"]") == 1, "missing firmware app " + name.decode()
            )
        return original

    def installed(self, full=False):
        self.paths()
        require(self.state.is_dir() and not self.state.is_symlink(), "no installer state")
        for name in ("manifest.json", "app.info"):
            ensure_regular(self.state / name)
        require(
            (self.state / "manifest.json").read_bytes() == self.z.read("manifest.json"),
            "use the same installer version",
        )
        if full:
            model = self.state / "gesture.weights"
            ensure_regular(model)
            ensure_regular(self.state / "complete")
            require(
                model.stat().st_size == MODEL_SIZE
                and (self.state / "complete").read_bytes() == sha(model.read_bytes()).encode()
                and self.link.is_symlink()
                and os.readlink(self.link) == Path(RELEASE).name,
                "incomplete install, run restore",
            )
            for name, info in self.files.items():
                path = self.root / name
                if name == ext.BACKEND + "node" and self.root == Path("/"):
                    ext.trusted(path)
                    require(
                        path.stat().st_nlink == 2 and path.samefile(self.root / ext.MCP / "node"),
                        "unexpected Node links",
                    )
                else:
                    ensure_regular(path)
                st = path.stat()
                require(
                    st.st_size == info["size"] and ext.digest(path) == info["sha256"],
                    f"modified file {name}",
                )
                if self.root == Path("/"):
                    require(
                        st.st_uid == 0 and stat.S_IMODE(st.st_mode) == info["mode"],
                        f"wrong permissions {name}",
                    )
            ensure_regular(self.info)
            require(self.info.read_bytes().count(b"[minicpm_go]") == 1, "application index changed")
            if self.root == Path("/"):
                ext.generated(self)

    def stage(self, prepare):
        original = self.fresh()
        self.state.mkdir(mode=0o700, parents=True)
        write(self.state / "app.info", original)
        write(self.state / "manifest.json", self.z.read("manifest.json"))
        try:
            for name, info in self.files.items():
                with self.z.open("payload/" + name) as source:
                    write(self.root / name, source, info["mode"])
            self.link.symlink_to(Path(RELEASE).name, target_is_directory=True)
            ensure_regular(self.info)
            require(self.info.read_bytes() == original, "app.info changed during install")
            self.replace_info(original + ENTRY)
            weights = prepare()
            require(len(weights) == MODEL_SIZE, "incomplete gesture model")
            if self.root == Path("/"):
                ext.generate(self, write)
                ctl("daemon-reload")
                for template in ext.TEMPLATES:
                    output = subprocess.check_output(
                        [
                            "systemctl",
                            "show",
                            "-p",
                            "LoadState",
                            "--value",
                            template.replace("@.", "@pinea-check."),
                        ],
                        timeout=8,
                        text=True,
                    )
                    require(output.strip() == "loaded", f"cannot load {template}")
                ext.generated(self)
            write(self.state / "gesture.weights", weights)
            write(self.state / "complete", sha(weights).encode())
        except BaseException:
            self.cleanup()
            if self.root == Path("/"):
                ctl("daemon-reload")
            raise

    def replace_info(self, data):
        st = self.info.stat()
        owner = (st.st_uid, st.st_gid) if os.name == "posix" else None
        write(self.info, data, stat.S_IMODE(st.st_mode), owner, replace=True)

    def cleanup(self):
        self.installed()
        require(
            not exists(self.runtime) and not exists(self.boot), "remove launcher drop-ins first"
        )
        ensure_regular(self.info)
        before = (self.state / "app.info").read_bytes()
        now = self.info.read_bytes()
        if now != before and b"[minicpm_go]" in now:
            require(
                now.count(ENTRY) == 1 and now.count(b"[minicpm_go]") == 1,
                "app.info was edited, inspect the backup before restore",
            )
            self.replace_info(now.replace(ENTRY, b"", 1))
        if exists(self.link):
            require(
                self.link.is_symlink() and os.readlink(self.link) == Path(RELEASE).name,
                "unexpected SDK link",
            )
            self.link.unlink()
        if self.root == Path("/"):
            ext.undo_tool(self, write)
            ext.generated(self, remove=True)
        folders = set()
        kept = []
        for name, info in self.files.items():
            path = self.root / name
            if exists(path):
                if (
                    path.is_symlink()
                    or not path.is_file()
                    or path.stat().st_size != info["size"]
                    or ext.digest(path) != info["sha256"]
                ):
                    kept.append(name)
                    continue
                path.unlink()
            for base in OWNED:
                if name.startswith(base + "/"):
                    folders.update(
                        p
                        for p in path.parents
                        if p == self.root / base or self.root / base in p.parents
                    )
        for folder in sorted(folders, key=lambda p: -len(p.parts)):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        archive = self.state.with_name(self.state.name + "-restored-" + secrets.token_hex(5))
        self.state.rename(archive)
        print("Saved original index and manifest in", archive)
        if kept:
            print("Preserved locally changed files:", *kept)

    def ready(self):
        try:
            pid = (self.root / "run/pineadesk/session-ready").read_text().strip()
            if not pid.isdigit() or os.readlink("/proc/" + pid + "/exe") != "/" + FRONTEND:
                return False
            main = subprocess.check_output(
                ["systemctl", "show", "-p", "MainPID", "--value", LAUNCHER], timeout=5, text=True
            ).strip()
            return (
                main.isdigit()
                and os.readlink("/proc/" + main + "/exe") == "/" + SESSION
                and all(active(s) for s in START)
            )
        except (OSError, subprocess.SubprocessError):
            return False

    def revert_launcher(self):
        for p in (self.runtime, self.boot):
            if exists(p):
                ensure_regular(p)
                require(p.read_bytes() == DROPIN, f"foreign drop-in {p}")
        for p in (self.runtime, self.boot):
            p.unlink(missing_ok=True)
        ctl("daemon-reload")
        ctl("restart", LAUNCHER)
        ctl("is-active", "--quiet", LAUNCHER)
        ctl("stop", *STOP)

    def trial(self):
        self.installed(full=True)
        require(
            not exists(self.boot) and not exists(self.runtime), "already selected, check status"
        )
        write(self.runtime, DROPIN, 0o644)
        try:
            ctl("daemon-reload")
            ctl("restart", LAUNCHER)
            for _ in range(30):
                time.sleep(1)
                if self.ready():
                    time.sleep(3)
                    if self.ready():
                        return
            raise RuntimeError("desktop not ready")
        except BaseException:
            self.revert_launcher()
            raise

    def enable(self):
        self.installed(full=True)
        ensure_regular(self.runtime)
        require(
            self.runtime.read_bytes() == DROPIN and self.ready(),
            "run try and verify the desktop first",
        )
        write(self.boot, DROPIN, 0o644)
        try:
            ctl("daemon-reload")
            require(self.ready(), "desktop is no longer healthy")
        except BaseException:
            self.boot.unlink()
            ctl("daemon-reload")
            raise


def user(create=False):
    import pwd

    try:
        account = pwd.getpwnam(ACCOUNT)
    except KeyError:
        if not create:
            return None
        run(
            "useradd",
            "--system",
            "--user-group",
            "--no-create-home",
            "--home-dir",
            "/" + DATA,
            "--shell",
            "/usr/sbin/nologin",
            ACCOUNT,
        )
        account = pwd.getpwnam(ACCOUNT)
    require(
        account.pw_shell == "/usr/sbin/nologin"
        and account.pw_dir == "/" + DATA
        and account.pw_uid > 0
        and account.pw_gid > 0,
        "unexpected service account",
    )
    return (account.pw_uid, account.pw_gid)


def private(folder, owner):
    if not exists(folder):
        folder.mkdir(mode=0o700)
        os.chown(folder, *owner)
    require(
        not folder.is_symlink()
        and folder.is_dir()
        and folder.stat().st_uid == owner[0]
        and stat.S_IMODE(folder.stat().st_mode) == 0o700,
        f"unexpected data directory {folder}",
    )


def stock():
    path = Path("/") / STOCK
    ensure_regular(path)
    require(
        sha(path.read_bytes()) == STOCK_HASH,
        "unsupported launcher, expected stock PineaCAM firmware",
    )
    require(active(LAUNCHER), "return to the original launcher first")
    require(
        subprocess.check_output(
            ["systemctl", "show", "--property=Id", "--value", LAUNCHER], text=True, timeout=8
        ).strip()
        == LAUNCHER,
        "launcher.service is an alias, unsupported installation",
    )
    startup = Path("/maixapp/auto_start.txt")
    require(
        not startup.exists() or startup.read_bytes().strip() in (b"", b"launcher"),
        "disable app auto-start first",
    )


def model_inputs(root=Path("/")):
    folder = root / "maixapp/apps/gesture_classifier"
    require(folder.resolve() == folder, "unexpected gesture source directory")
    sources = []
    for name, size, digest in GESTURE_INPUTS:
        path = folder / name
        ensure_regular(path)
        require(path.stat().st_size == size, f"unexpected factory model size: {name}")
        blob = path.read_bytes()
        require(sha(blob) == digest, f"unexpected factory model: {name}")
        sources.append(blob)
    return sources


def check_port(port=18766):
    import socket

    # Match the Unix Rust TcpListener. A recent close leaves TIME_WAIT sockets,
    # but a second listener must still fail even if both specify SO_REUSEADDR.
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(1)


def preflight(inst):
    import grp

    inst.fresh()
    stock()
    model_inputs()
    require(
        sys.version_info[:2] == (3, 13)
        and os.path.samefile(sys.executable, "/usr/local/bin/python3"),
        "use firmware /usr/local/bin/python3 (3.13)",
    )
    for module in ("maix", "PIL", "numpy"):
        require(importlib.util.find_spec(module) is not None, f"missing firmware module {module}")
    for directory in ("/maixapp/apps", "/opt", "/usr/local", "/var/lib", "/etc"):
        require(shutil.disk_usage(directory).free >= 420 * 1024**2, f"free up space on {directory}")
    ext.check_device()
    owner = user()
    data = Path("/") / DATA
    if exists(data):
        require(
            owner and not data.is_symlink() and (data / ".minicpm-go").is_file(),
            "unmanaged MiniCPM Go data",
        )
    grp.getgrnam("audio")
    for unit in (*UNITS, *ext.UNITS, Path(ext.MOUNT).name):
        # Some systemd versions return EXIT_NOTCONFIGURED for an unknown unit.
        result = subprocess.run(
            [
                "systemctl",
                "show",
                "-p",
                "LoadState",
                "--value",
                unit.replace("@.", "@pinea-check."),
            ],
            text=True,
            capture_output=True,
            timeout=8,
        )
        require(
            result.stdout.strip() == "not-found", f"unit already present or unavailable: {unit}"
        )
    check_port()
    check_port(18765)
    search = [
        Path(p)
        for p in (LIBS + ":/lib:/usr/lib/aarch64-linux-gnu:/lib/aarch64-linux-gnu").split(":")
    ]
    for name in (
        "libpython3.13.so.1.0",
        "libcurl.so.4",
        "libcrypto.so.3",
        "libsqlite3.so.0",
        "libcjson.so.1",
        "libgio-2.0.so.0",
        "libax_sys.so",
        "libax_vo.so",
    ):
        require(any((d / name).is_file() for d in search), f"missing required library {name}")
    print("Stock firmware, storage, system services and file destinations checked.")


def prepare():
    full, training = model_inputs()
    weights = subprocess.check_output(
        [sys.executable, "-IB", "/" + CONVERTER, str(len(full))],
        input=full + training,
        env=dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"),
        timeout=60,
    )
    run("/" + SESSION, "--check")
    run("/" + FRONTEND, "--check")
    for name in ("go-agent", "go-terminal"):
        probe = subprocess.run(
            ["/opt/pineacam/minicpm-go/" + name], stdin=subprocess.DEVNULL, timeout=8
        )
        require(probe.returncode == 64, f"cannot load {name}")
    run("/lib/ld-linux-aarch64.so.1", "--list", "/opt/pineacam/minicpm-go/minicpm-go")
    owner = user(create=True)
    base = Path("/") / DATA
    private(base, owner)
    if not exists(base / ".minicpm-go"):
        write(base / ".minicpm-go", b"", owner=owner)
    for name in ("admin.token", "voice.token"):
        if not exists(base / name):
            write(base / name, secrets.token_hex(32).encode(), owner=owner)
        ensure_regular(base / name)
        st = (base / name).stat()
        require(
            st.st_uid == owner[0] and stat.S_IMODE(st.st_mode) == 0o600, "unsafe token permissions"
        )
    ui = Path("/var/lib/minicpm-go-ui")
    for folder in (ui, ui / "inbox", ui / "skills"):
        private(folder, (0, 0))
    return weights


def configure_key():
    import getpass

    owner = user()
    require(owner and sys.stdin.isatty(), "interactive terminal required")
    base = Path("/") / DATA
    private(base, owner)
    require(not exists(base / "map.key"), "a key is already configured")
    value = getpass.getpass("Personal MAP API key (hidden): ")
    require(re.fullmatch(r"[!-~]{12,256}", value), "invalid key format")
    write(base / "map.key", value.encode(), owner=owner)
    if active("minicpm-go.service"):
        ctl("restart", "minicpm-go.service")
    print("Saved locally. No model call made.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=("verify", "check", "install", "try", "enable", "status", "restore", "key"),
    )
    op = parser.parse_args().command
    with zipfile.ZipFile(sys.argv[0]) as z:
        inst = Install(Path("/"), z)
        m = inst.manifest
        print(
            "PineaOS",
            m["version"],
            m["commit"],
            len(inst.files),
            "files verified",
            "(development)" if m["development"] else "",
        )
        if op == "verify":
            return
        require(
            sys.platform == "linux" and platform.machine() == "aarch64" and os.geteuid() == 0,
            "requires a PineaCAM ARM64 Linux root shell",
        )
        import fcntl

        os.umask(0o022)
        os.environ.clear()
        os.environ.update(
            PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            LANG="C.UTF-8",
            LD_LIBRARY_PATH=LIBS,
            HOME="/root",
        )
        os.chdir("/")
        with os.fdopen(
            os.open("/run/pineaos-installer.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600),
            "w",
        ) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if op in ("check", "install"):
                preflight(inst)
                if op == "install":
                    inst.stage(prepare)
                    print("Files installed. Use try from the factory home screen.")
            elif op == "try":
                stock()
                inst.trial()
                print("Trial running. Reboot to cancel, or use enable after checking the screen.")
            elif op == "enable":
                inst.enable()
                print("PineaOS selected for future boots.")
            elif op == "status":
                inst.installed(full=True)
                for service in (*ext.WANTS, ext.REMOTE_SOCKET):
                    print(service, "active" if active(service) else "inactive")
                print(
                    "Desktop ready:",
                    inst.ready(),
                    "Boot enabled:",
                    inst.boot.is_file() and inst.boot.read_bytes() == DROPIN,
                )
            elif op == "key":
                inst.installed(full=True)
                configure_key()
            elif op == "restore":
                inst.installed()
                if exists(inst.boot) or exists(inst.runtime) or any(active(s) for s in STOP):
                    inst.revert_launcher()
                inst.cleanup()
                ctl("daemon-reload")
                print("Factory launcher selected. Private data and account retained.")


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        zipfile.BadZipFile,
        subprocess.SubprocessError,
    ) as exc:
        sys.exit(f"PineaOS: {exc}")
