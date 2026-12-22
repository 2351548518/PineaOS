"""Install just the matching Go companion in an idle window. No service, model or key changes."""

import os, sys, tarfile, py_compile
from pathlib import Path
from verify_buddy import maintenance
from activate import idle
from install import install, APP, SRC, BACKUP, digest, require

GO = APP.parent / "minicpm_go"
BUNDLE = SRC.parent / "go" / "app"
FILES = ("buddy_cat.rgbz", "buddy_cat.py", "pet_lab.py", "pet.py", "app.yaml")
ARCHIVE = BACKUP / "before-0.15.0.tar.gz"
MANIFEST = BACKUP / "go-before-015.yaml"


def apply(undo=False):
    require(
        os.getuid() == 0 and GO.resolve() == GO and (GO / ".minicpm-go").is_file(),
        "Not a managed app",
    )
    require(
        BACKUP.resolve() == BACKUP
        and BACKUP.stat().st_uid == 0
        and not BACKUP.stat().st_mode & 0o077,
        "Unexpected backup folder",
    )
    require(
        digest(ARCHIVE) == "45f3c4f5c120892e82109d5ff1472bdf610700ce52f338da6d2cb4887a7c2611"
        and digest(MANIFEST) == "8a0f62686cd532dff3cd7ff6e19a25b6573a81336024ab4eabe8c1e947bca0d2",
        "Backup changed",
    )
    with tarfile.open(ARCHIVE) as ar:
        before = {
            name: ar.extractfile("maixapp/apps/minicpm_go/" + name).read()
            for name in ("pet.py", "pet_lab.py")
        }
    before["app.yaml"] = MANIFEST.read_bytes()
    after = {name: (BUNDLE / name).read_bytes() for name in FILES}
    for name in FILES:
        if name.startswith("buddy_cat"):
            require(after[name] == (SRC / "app" / name).read_bytes(), "Mismatched companion files")
        if name.endswith(".py"):
            compile(after[name], name, "exec")
    with maintenance():
        token = idle()
        previous = {}
        for name in FILES:
            f = GO / name
            require(not f.is_symlink() and (not f.exists() or f.is_file()), "Unexpected path")
            previous[name] = f.read_bytes() if f.exists() else None
            require(previous[name] in (before.get(name), after[name]), "Go was changed: " + name)

        def write(bundle):
            for name in reversed(FILES) if bundle.get("buddy_cat.py") is None else FILES:
                f = GO / name
                data = bundle.get(name)
                if data is None:
                    f.unlink(missing_ok=True)
                else:
                    if not f.is_file() or f.read_bytes() != data:
                        install(f, data)
                    # Hosted applications run with -B. Their bytecode must
                    # be built here or every launch reparses stale modules.
                    if name.endswith(".py"):
                        py_compile.compile(str(f), doraise=True)

        require(idle() == token, "User active")
        try:
            target = before if undo else after
            write(target)
            for name in FILES:
                f = GO / name
                require(
                    (f.read_bytes() if f.is_file() else None) == target.get(name), "Check " + name
                )
        except Exception:
            write(previous)
            raise
        print("Verified Go companion", "original" if undo else "0.15", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] not in (["--install"], ["--undo"]):
        raise SystemExit("--install or --undo")
    apply(sys.argv[1] == "--undo")
