"""PC tool. Verify the exact snapshot before replacing or restoring a named application."""

import argparse, base64, hashlib, json, sys, tarfile
from pathlib import Path
import backup_apps
from assemble import sdk_sources

ROOT = Path(__file__).resolve().parents[3]
ELIGIBLE = [
    "mono_depth_estimation",
    "human_pose",
    "human_pose_classifier",
    "yolo11_seg",
    "yolo_obb",
    "ocr",
    "hand_landmarks",
    "face_landmarks",
    "face_emotion",
    "gesture_classifier",
    "tracker_counter",
    "self_learn_tracker",
    "self_learn_classifier",
    "benchmark",
    "photos",
    "camera",
    "classifier",
    "detector",
    "find_blobs",
    "line_tracking",
    "imu_ahrs",
    "scan_qrcode",
    "desktop_monitor",
    "http_file_browser",
]
NATIVE_MODES = {
    "camera": 0o775,
    "classifier": 0o644,
    "detector": 0o775,
    "find_blobs": 0o644,
    "line_tracking": 0o644,
    "settings": 0o775,
    "photos": 0o775,
    "app_store": 0o775,
    "thermal_camera": 0o644,
    "tof_camera": 0o644,
}
EXTRAS = {
    "desktop_monitor": ["desktop_monitor/" + s + ".py" for s in ("scanner", "i18n", "util")]
    + [
        "desktop_monitor/__pycache__/" + s + ".cpython-313.pyc" for s in ("scanner", "i18n", "util")
    ],
    "http_file_browser": ["index.html", "script.js", "style.css"],
    "classifier": ["build/classifier", "dist/classifier_release/classifier"],
    "human_pose_classifier": ["PoseEstimation.py"],
    "gesture_classifier": ["LinearSVC.py", "__pycache__/LinearSVC.cpython-313.pyc"],
    "benchmark": [
        f"benchmarks/{stem}.py"
        for stem in (
            "__init__",
            "benchmark_base",
            "benchmark_cv",
            "benchmark_display",
            "benchmark_npu",
            "benchmark_stress",
            "stress_run_npu",
            "widgets",
        )
    ]
    + [
        f"benchmarks/__pycache__/{stem}.cpython-313.pyc"
        for stem in (
            "__init__",
            "benchmark_cv",
            "benchmark_display",
            "benchmark_npu",
            "benchmark_stress",
            "widgets",
        )
    ],
}
MAX_HEADER = 256 * 1024
MAX_FILE = 8 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024
CHUNK = 64 * 1024
PIN = "fd09992f8ac02fbd8dd52bff0a955c6c59524a7f6e1204176060844e97401193"
# Only known shipped code may be retired. Keep data, models, icons and registry.
RULES = f"NATIVE_MODES={NATIVE_MODES!r}\nEXTRAS={EXTRAS!r}\nMAX_HEADER={MAX_HEADER}\nMAX_FILE={MAX_FILE}\nMAX_TOTAL={MAX_TOTAL}\nCHUNK={CHUNK}\n"
REMOTE = (
    RULES
    + r"""
import base64,sys,os,json,hashlib,stat
from pathlib import Path
sys.path.insert(0,"tools")
from verify_buddy import maintenance
from activate import idle
from install import install,APP,SRC
from session import SDK_ENTRY,SDK_ROOT,SDK_REPLACED,APPS,sdk_ready,verified,SDK_NATIVE,SDK_EXEC,verified_port
def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(CHUNK),b""):h.update(chunk)
    return h.hexdigest()
def safe(p, directory=False):
    s=p.lstat()
    kind=stat.S_ISDIR if directory else stat.S_ISREG
    return (p.resolve()==p and not s.st_uid and not s.st_mode & 0o022 and kind(s.st_mode)
            and (directory or s.st_nlink==1))
if not __debug__:raise RuntimeError("Verification requires assertions")
assert digest(APP/"session.py")==digest(SRC/"app/session.py")
assert records and set(records)<=SDK_REPLACED
assert mode in ("check","replace","restore")
MARKER=b"restored original\n"
MARKER_SHA=hashlib.sha256(MARKER).hexdigest()

def fingerprint(p):
    if not os.path.lexists(p):return None
    # Permit group-write only for the four exact, stock root:root executables.
    # A 0755 Python shim is never interchangeable with an original executable.
    if p.name in NATIVE_MODES and p==APPS/p.name/p.name:
        s=p.lstat()
        assert p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_nlink==1
        assert s.st_uid==s.st_gid==0 and s.st_size<=MAX_FILE
        value=digest(p)
        if value==SDK_NATIVE[p.name]:assert stat.S_IMODE(s.st_mode)==NATIVE_MODES[p.name]
        else:assert value==SDK_EXEC and stat.S_IMODE(s.st_mode)==0o755
        return value
    assert safe(p),"Unsafe or redirected file"
    return digest(p)

def vetted(name):
    return verified_port(name) if name in NATIVE_MODES else verified(name)

def check_parents(folder,p,log=None):
    parent=folder
    for component in p.relative_to(folder).parts[:-1]:
        parent=parent/component
        if not os.path.lexists(parent):
            if log is None:return
            parent.mkdir(mode=0o755)
            log.append(("directory",parent,None,None))
        assert safe(parent,True)

def check(name,row):
    folder=APPS/name
    assert safe(folder,True)
    # A missing SDK is a reason to restore. Check the pinned launcher directly
    # before consulting deployment state, rather than calling sdk_ready here.
    native=name in NATIVE_MODES
    assert native==(name in SDK_NATIVE)
    entry=name if native else "main.py"
    shim=SDK_EXEC if native else SDK_ENTRY
    assert set(row["files"])=={entry,*EXTRAS.get(name,[])}
    for rel,f in row["files"].items():
        if native:
            assert f["sha"]==SDK_NATIVE[name] and f["mode"]==NATIVE_MODES[name]
        else:assert f["mode"] in (0o644,0o755)
        if mode=="restore":
            assert len(f["raw"])<=MAX_FILE and hashlib.sha256(f["raw"]).hexdigest()==f["sha"]
        p=folder/rel
        check_parents(folder,p)
        current=fingerprint(p)
        if mode=="restore" and rel!=entry:
            assert current in (None,f["sha"]),(name,rel,"unexpected existing helper")
        else:
            assert current==(shim if mode=="restore" else f["sha"]),(name,rel,"unexpected existing file")
    if mode=="restore" and not SDK_ROOT.exists():return None
    release=SDK_ROOT.resolve(strict=True)
    assert release.parent==SDK_ROOT.parent and safe(release,True)
    deployed=release/name
    if mode=="restore" and not os.path.lexists(deployed):return None
    assert safe(deployed,True)
    flag=deployed/"disabled"
    flag_sha=fingerprint(flag)
    assert flag_sha in (None,MARKER_SHA),"Unrecognized disable marker"
    if mode=="restore":return flag
    assert vetted(name)
    assert hashlib.sha256(base64.b64decode(row["entry"],validate=True)).hexdigest()==shim
    assert {name+"/libapp.so","sdk/pinea_runtime.py"}<=set(row["expected"])
    for rel,sha in row["expected"].items():
        assert all(part not in ("","..",".") for part in rel.split("/"))
        assert fingerprint(release/rel)==sha,(rel,"different build")
    assert flag_sha==MARKER_SHA or sdk_ready(name)
    return flag

def change(log,p,expected,raw=None,permissions=0o644):
    # Record intent before install(), which may fail after the atomic rename.
    assert safe(p.parent,True) and fingerprint(p)==expected,"File changed during activation"
    old=None if expected is None else (p.read_bytes(),stat.S_IMODE(p.stat().st_mode))
    if old is not None:assert hashlib.sha256(old[0]).hexdigest()==expected
    after=None if raw is None else hashlib.sha256(raw).hexdigest()
    log.append(("file",p,old,after))
    if raw is None:p.unlink()
    else:install(p,raw,permissions)
    assert fingerprint(p)==after,"File verification failed"

def rollback(log):
    conflicts=0
    for kind,p,old,after in reversed(log):
        try:
            if kind=="directory":
                if safe(p,True) and not any(p.iterdir()):p.rmdir()
                continue
            assert safe(p.parent,True)
            current=fingerprint(p)
            if current!=after:
                # An unrelated file must never be overwritten during recovery.
                before=None if old is None else hashlib.sha256(old[0]).hexdigest()
                if current!=before:conflicts+=1
                continue
            if old is None:p.unlink()
            else:install(p,*old)
        except Exception:
            conflicts+=1
    if conflicts:raise RuntimeError("Incomplete rollback; preserved conflicting files")

def replace(name,row,flag,log):
    base=APPS/name
    native=name in NATIVE_MODES
    rel_entry=name if native else "main.py"
    entry=base/rel_entry
    main=row["files"][rel_entry]
    if mode=="restore":
        for rel,f in row["files"].items():
            if rel==rel_entry:continue
            p=base/rel
            if fingerprint(p)==f["sha"]:continue
            check_parents(base,p,log)
            change(log,p,None,f["raw"],f["mode"])
        change(log,entry,SDK_EXEC if native else SDK_ENTRY,main["raw"],main["mode"])
        if flag is not None and fingerprint(flag) is None:change(log,flag,None,MARKER)
        assert vetted(name) and not sdk_ready(name)
    else:
        change(log,entry,main["sha"],base64.b64decode(row["entry"]),0o755 if native else 0o644)
        if fingerprint(flag) is not None:change(log,flag,MARKER_SHA)
        assert vetted(name) and sdk_ready(name)
        for rel,f in row["files"].items():
            if rel!=rel_entry:change(log,base/rel,f["sha"])
        assert vetted(name) and sdk_ready(name)
if mode=="check":
    for name,row in records.items():check(name,row)
    print("Matched",len(records),"original apps and deployed libraries")
else:
    with maintenance():
        t=idle()
        for name,row in records.items():check(name,row)
        log=[]
        try:
            for name,row in records.items():
                assert t==idle()
                replace(name,row,check(name,row),log)
        except BaseException:
            rollback(log)
            raise
        for name in records:print(mode,name,flush=True)
"""
)

# Source code is fixed. Only a short metadata frame and (on restore only)
# bounded binary file contents travel on stdin. Never interpolate them into
# a shell argument, generated Python source, traceback or progress output.
RECEIVER = (
    RULES
    + r"""
import json,sys,hashlib
def fail(kind,error,tb):
    while tb and tb.tb_next:tb=tb.tb_next
    print("refused",kind.__name__,tb.tb_lineno if tb else 0,flush=True)
sys.excepthook=fail
def receive(size):
    if not 0<=size<=MAX_FILE:raise ValueError("Size")
    data=bytearray()
    while len(data)<size:
        part=sys.stdin.buffer.read(min(CHUNK,size-len(data)))
        if not part:raise EOFError()
        data.extend(part)
    return data
length=int.from_bytes(receive(4),"big")
if not 0<length<=MAX_HEADER:raise ValueError("Metadata")
mode,records=json.loads(receive(length))
if mode=="restore":
    total=0
    for row in records.values():
        for f in row["files"].values():
            size=f.pop("size")
            total+=size
            if total>MAX_TOTAL:raise ValueError("Total")
            raw=receive(size)
            if hashlib.sha256(raw).hexdigest()!=f["sha"]:raise ValueError("Digest")
            f["raw"]=raw
if sys.stdin.buffer.read(1):raise ValueError("Unexpected data")
"""
)


def pack(names, restore=False):
    if not names or len(set(names)) != len(names) or not set(names) <= set(ELIGIBLE):
        raise ValueError("Not accepted")
    manifest = backup_apps.DEST / "manifest.json"
    archive = backup_apps.DEST / backup_apps.NAME
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != PIN:
        raise RuntimeError("Unknown snapshot")
    meta = backup_apps.verify(archive, manifest)
    data = {}
    total = 0
    if not restore:
        sdk = {
            "sdk/" + p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sdk_sources(ROOT / "frameworks/PineaSDK/app")
        }
    with tarfile.open(archive, "r:gz") as ar:
        for name in names:
            row = data[name] = dict(files={}, expected={})
            if not restore:
                row["entry"] = base64.b64encode(
                    (ROOT / "apps" / name / "app/main.py").read_bytes()
                ).decode()
            for rel in [name if name in NATIVE_MODES else "main.py", *EXTRAS.get(name, [])]:
                path = "maixapp/apps/" + name + "/" + rel
                it = ar.getmember(path)
                total += it.size
                if (
                    not it.isfile()
                    or it.issparse()
                    or it.uid
                    or it.gid
                    or it.size > MAX_FILE
                    or total > MAX_TOTAL
                    or it.mode != NATIVE_MODES.get(name, 0o644)
                ):
                    raise ValueError("Unexpected snapshot program")
                f = row["files"][rel] = dict(sha=meta["files"][path], mode=it.mode)
                if restore:
                    with ar.extractfile(it) as stream:
                        raw = stream.read(MAX_FILE + 1)
                    if len(raw) != it.size or hashlib.sha256(raw).hexdigest() != f["sha"]:
                        raise ValueError("Unexpected program digest")
                    f["raw"] = raw
            if not restore:
                row["expected"].update(sdk)
                files = [
                    ROOT / "apps" / name / "build/libapp.so",
                    *(ROOT / "apps" / name / "app").glob("*_adapter.py"),
                ]
                if name == "settings":
                    files.append(ROOT / "apps" / name / "app/settings_wireless.py")
                for p in files:
                    row["expected"][name + "/" + p.name] = hashlib.sha256(
                        p.read_bytes()
                    ).hexdigest()
    return data


def frames(mode, rows):
    metadata = {}
    blocks = []
    total = 0
    for name, row in rows.items():
        fields = metadata[name] = dict(row, files={})
        for rel, info in row["files"].items():
            header = fields["files"][rel] = {k: info[k] for k in ("sha", "mode")}
            if mode == "restore":
                raw = info["raw"]
                total += len(raw)
                if len(raw) > MAX_FILE or total > MAX_TOTAL:
                    raise ValueError("Too much data")
                header["size"] = len(raw)
                blocks.append(raw)
    header = json.dumps([mode, metadata], separators=(",", ":")).encode("ascii")
    if len(header) > MAX_HEADER:
        raise ValueError("Too much metadata")
    yield len(header).to_bytes(4, "big")
    for block in [header, *blocks]:
        for i in range(0, len(block), CHUNK):
            yield block[i : i + CHUNK]


def execute(transport, mode, names, desk):
    import shlex, re

    if mode not in ("check", "restore", "replace"):
        raise ValueError
    rows = pack(names, mode == "restore")
    transfer = frames(mode, rows)
    prefix = next(transfer)
    with transport.open_session() as channel:
        channel.settimeout(90)
        channel.set_combine_stderr(True)
        channel.exec_command(
            "cd " + shlex.quote(desk) + " && python3 -I -B -c " + shlex.quote(RECEIVER + REMOTE)
        )
        channel.sendall(prefix)
        for block in transfer:
            channel.sendall(block)
        channel.shutdown_write()
        status = channel.makefile("rb").read(4097)
        if len(status) > 4096:
            raise RuntimeError("Unexpected board reply")
        if channel.recv_exit_status():
            match = re.search(rb"(?m)^refused ([A-Za-z]{1,48}) ([0-9]{1,5})$", status)
            where = " at step " + match[2].decode("ascii") if match else ""
            raise RuntimeError("Board rejected operation" + where)
        # Report only local, approved IDs. No board log text goes to the console.
        print(mode, "verified", *rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["check", "replace", "restore"])
    p.add_argument("apps", nargs="+", choices=ELIGIBLE)
    p.add_argument("--desk", default="/root/pinea-v016-72e9/desk")
    opts = p.parse_args()
    sys.path.insert(0, str(ROOT / "agent/MiniCPM_Go/tools"))
    import board

    with board.connect() as tr:
        execute(tr, opts.mode, opts.apps, opts.desk)
