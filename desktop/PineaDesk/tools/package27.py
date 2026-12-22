"""Rebuild the private no-card validation kit and test it after extraction."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
import tempfile, sys, subprocess, json, hashlib, os, shutil
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"build"/"system27"
SOURCE=ROOT/"build/kernel27"
ARCHIVE=OUT/"PineaCAM-27-offline.zip"

def sha(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def contents():
    files={"README.md":ROOT/"docs/OFFLINE-27.md"}
    def add(p):
        assert p.resolve(strict=True)==p and p.is_file()
        files[p.relative_to(ROOT).as_posix()]=p
    for sub in ("tools/check_offline27.py","tools/restore_kernel27.py","tools/offline27.sh",
                "tools/kernel_audit26.py","docs/RECOVERY-27.md","docs/KERNEL-27.md",
                "tests/test_restore_kernel27.py","native/loop27.h","tests/loop27.c"):
        add(ROOT/sub)
    for path in (ROOT/"tools").glob("kernel27_*"):add(path)
    for name in ("source-index.json","compatibility.json","compatibility-pure.json"):
        add(SOURCE/name)
    for pattern in ("*140716*.tar.gz","*.whl","*.fragment","hostdeps/*"):
        for p in SOURCE.glob(pattern):add(p)
    fw=OUT/"firmware"
    add(fw/"SHA256SUMS")
    for line in (fw/"SHA256SUMS").read_text().splitlines():
        h,name=line.split("  ")
        assert sha(fw/name)==h
        add(fw/name)
    for f in (OUT/"kbuild").rglob("*"):
        if f.is_file() and f.suffix in {".o",".log",".config"}:add(f)
    return files

def main():
    if not __debug__:raise SystemExit(2)
    files=contents()
    sums={n:sha(p) for n,p in sorted(files.items())}
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        d=Path(tmp)
        part=d/"archive.zip"
        with ZipFile(part,"x",compression=ZIP_DEFLATED,compresslevel=5) as z:
            for name,path in files.items():
                z.write(path,name,compress_type=ZIP_STORED if path.suffix in {".gz",".whl",".deb"} else ZIP_DEFLATED)
            z.writestr("SHA256.json",json.dumps(sums,sort_keys=True,indent=2))
        check=d/"check"
        with ZipFile(part) as z:z.extractall(check)
        result=subprocess.run([sys.executable,"-IB","tools/check_offline27.py","--kconfig"],
                             cwd=check,text=True,encoding="utf8",errors="replace",capture_output=True)
        (OUT/"bundle-check.log").write_text(result.stdout+result.stderr,encoding="utf8")
        if result.returncode:
            print((result.stdout+result.stderr)[-1600:])
            raise SystemExit(result.returncode)
        print("PASS unpacked archive, offline recovery and Kconfig replay")
        os.replace(part,ARCHIVE)
    h=sha(ARCHIVE)
    ARCHIVE.with_suffix(".zip.sha256").write_text(h+"  "+ARCHIVE.name+"\n",encoding="ascii")
    print(len(files),ARCHIVE.stat().st_size,h)

if __name__=="__main__":main()
