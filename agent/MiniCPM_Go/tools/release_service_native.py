"""Pinned ARM64 service and UI update. Refuse busy boards and unknown releases."""

from pathlib import Path
import json, os, re, sys, tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_service_isolation as v

APP = Path("/maixapp/apps/minicpm_go")
BIN = v.LIVE.parent
OLD = {
    "minicpm-go": "4eba1cf4d785d2c38a138598589ee40f314974e57e840d15439b8b25feb81de2",
    "panel.py": "c5b4ca126e2c6b9c062dbd5de3304a8b1f9e889e414a8432e170ab5de336a16c",
    "chat_ui.py": "0bd67355f36643b812284efeb2bca09e69ac1a56af64c0ffb3c4e7d7b49fb619",
}
NEW = {
    "minicpm-go": "ca08c1d805022dbdc2649be18148e19a45c1bfc83fbad530c972a50266d936c7",
    "panel.py": "ae9edf8d9944d22872e44f555c0d2f9ab8855bdf14e95cc680036a4ceed99589",
    "chat_ui.py": "066e7d4d15e34508c4b02e2b1b8718219bd5fb418b06f556526f546361a23b22",
    "go-agent": "efaf53be89e5de7e69f53ebdc3c339d723e11f139a234a03ac23ec58df039baa",
    "go-terminal": "0eea732eff498c1d96b0fa89e90725c5c080afd530701f201bee24219b044fac",
    "goctl": "3db67a4c200fed0202b9f1e84d694a1ae6c0da6f4d35a9362a1367696dafc3a4",
}
UNIT = "d019ec3e0d24c84deacb413e7242b99d2c95df4fa244dae53d6c5601a2ace890"
FIRST = {**NEW, "go-agent": "eb8f8913717fe50e4cd18f1e6e83fdfd0066a70bf550300c8864d070cf31dd65"}


def live(name):
    return (APP if name.endswith(".py") else BIN) / name


def check(path, digest):
    v.secure(path.parent)
    if path.name.endswith(".py"):
        raw = v.secure(path).read_bytes()
        compile(raw, str(path), "exec")
    else:
        raw = v.executable(path)
    assert v.sha(raw) == digest, path
    return raw


def sources(expected, locate):
    return {n: check(locate(n), digest) for n, digest in expected.items()}


def disallow_pending():
    # Earlier workers cannot consume suspended or future v48 tasks.
    cmd = """import sqlite3
db=sqlite3.connect('file:go.db?mode=ro',uri=True)
row=db.execute("SELECT 1 FROM jobs WHERE verify IN (4,5) AND state IN ('paused','queued','running') LIMIT 1").fetchone()
db.close()
raise SystemExit(int(row is not None))"""
    user = v.pwd.getpwnam("minicpm-go")
    proc = v.subprocess.run(
        [sys.executable, "-IB", "-c", cmd],
        cwd=v.DATA,
        user=user.pw_uid,
        group=user.pw_gid,
        extra_groups=[],
        timeout=5,
        umask=0o077,
    )
    assert not proc.returncode, "finish or cancel native tasks first"


def main(args):
    if not __debug__ or os.geteuid():
        raise SystemExit(1)
    os.umask(0o077)
    patch = len(args) == 2 and args[0] == "--idle-patch-agent"
    reverse = len(args) == 2 and args[0] in (
        "--check-restore",
        "--idle-restore",
        "--idle-patch-agent",
    )
    assert reverse or args in (["--check"], ["--idle-install"])
    assert v.sha(v.secure(Path("/etc/systemd/system/minicpm-go.service")).read_bytes()) == UNIT
    assert (
        v.property_of("WorkingDirectory") == str(v.DATA) and v.property_of("User") == "minicpm-go"
    )
    v.secure(v.BACKUP)
    if reverse:
        assert re.fullmatch(r"native48-[a-z0-9_]{8}", args[1])
        folder = v.secure(v.BACKUP / args[1])
        manifest = json.loads(v.secure(folder / "release.json").read_text())
        assert manifest in [dict(before=OLD, after=s) for s in (FIRST, NEW)]
        current = FIRST if v.sha(v.executable(live("go-agent"))) == FIRST["go-agent"] else NEW
        src = sources(current, live)
        dest = sources(OLD, lambda n: folder / n)
        if patch:
            assert current == FIRST and manifest["after"] == FIRST
            raw = check(v.ROOT / "native/go-agent", NEW["go-agent"])
            assert (
                v.sha(v.executable(BIN / "go-plugin"))
                == "c945798f1300ec37c9fc65f69c717727a97976931241980769b854b8ec4ae134"
            )
            pid = v.healthy(NEW["minicpm-go"])
            token = v.idle()
            disallow_pending()
            v.atomic(folder / "go-agent-first", src["go-agent"], 0o600)

            def patch_guard():
                assert v.idle() == token and v.healthy(NEW["minicpm-go"]) == pid
                assert sources(FIRST, live) == src

            try:
                v.atomic(live("go-agent"), raw, 0o755, patch_guard)
                sources(NEW, live)
                assert v.healthy(NEW["minicpm-go"]) == pid
            except BaseException:
                if v.sha(v.executable(live("go-agent"))) == NEW["go-agent"]:
                    v.atomic(live("go-agent"), src["go-agent"], 0o755)
                raise
            v.atomic(folder / "agent-patch.json", json.dumps(NEW).encode(), 0o600)
            print("agent updated, pid unchanged", pid)
            return
    else:
        src = sources(OLD, live)
        for n in NEW.keys() - OLD.keys():
            assert not os.path.lexists(live(n))
        dest = sources(NEW, lambda n: v.ROOT / ("app" if n.endswith(".py") else "native") / n)
    oldpid = v.healthy(v.sha(src["minicpm-go"]))
    print("hashes + health verified", oldpid, flush=True)
    if args[0].startswith("--check"):
        return
    token = v.idle()
    disallow_pending()
    if not reverse:
        folder = Path(tempfile.mkdtemp(prefix="native48-", dir=v.BACKUP))
        for n, data in src.items():
            v.atomic(folder / n, data, 0o600)
        v.atomic(folder / "release.json", json.dumps(dict(before=OLD, after=NEW)).encode(), 0o600)
        assert sources(OLD, lambda n: folder / n) == src
        print("backup", folder, flush=True)

    def guard():
        assert v.idle() == token and v.healthy(v.sha(src["minicpm-go"])) == oldpid

    def change(n, raw):
        if raw is not None:
            v.atomic(live(n), raw, 0o644 if n.endswith(".py") else 0o755)
        elif n in NEW and n not in OLD:
            check(live(n), NEW[n])
            live(n).unlink()

    written = []
    try:
        for n in NEW:
            if n == "minicpm-go":
                continue
            guard()
            change(n, dest.get(n))
            written.append(n)
        guard()
        v.swap(src["minicpm-go"], dest["minicpm-go"])
    except BaseException:
        for n in reversed(written):
            change(n, src.get(n))
        raise
    assert sources(OLD if reverse else NEW, live) == dest
    print("release verified", folder.name)


if __name__ == "__main__":
    main(sys.argv[1:])
