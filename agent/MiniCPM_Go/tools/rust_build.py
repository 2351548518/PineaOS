"""Standalone Windows to ARM64 cross-build. Link the static lib with system g++ on the board."""
from pathlib import Path
import os
import hashlib,shutil,subprocess,tarfile,urllib.request,concurrent.futures
ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT/"build"/"toolchain"
TARGET = "aarch64-unknown-linux-gnu"
COMPONENTS = [
    ("rustc-1.100.1-x86_64-pc-windows-msvc","rustc","89d7f3846c892f5c025dfbb8b9a0291895cf51c80441b9e9e4a1139b7218ea6c"),
    ("rust-std-1.100.1-"+TARGET,"rust-std-"+TARGET,"0d3133492cb063e54073458f05dc59d7ec05a944f6942f47854b6aef74b6ec26")
]

def stage(component):
    pkg,part,digest=component
    ready=CACHE/(part+".ready")
    if ready.is_file() and ready.read_text()==digest:
        return
    arc=CACHE/(pkg+".tar.xz")
    if not arc.exists() or hashlib.sha256(arc.read_bytes()).hexdigest()!=digest:
        with urllib.request.urlopen("https://static.rust-lang.org/dist/2026-11-27/"+arc.name,timeout=90) as r, arc.open("wb") as f:
            shutil.copyfileobj(r,f)
    if hashlib.sha256(arc.read_bytes()).hexdigest()!=digest:raise ValueError(pkg+" checksum failed")
    prefix=pkg+"/"+part+"/"
    with tarfile.open(arc,"r:xz") as tar:
        for member in tar:
            if not member.isfile() or not member.name.startswith(prefix):
                continue
            rel=member.name[len(prefix):]
            if not rel.startswith(("bin/","lib/")):
                continue
            dest=(CACHE/rel).resolve()
            if not dest.is_relative_to(CACHE):raise ValueError("invalid member")
            dest.parent.mkdir(exist_ok=True,parents=True)
            with tar.extractfile(member) as src,dest.open("wb") as f:shutil.copyfileobj(src,f)
    ready.write_text(digest)
    print("Verified",pkg,flush=True)

if __name__=="__main__":
    shared=ROOT.parents[1]/"frameworks/PineaSDK/build/toolchain"
    rust=Path(os.environ.get("PINEA_TOOLCHAIN") or shared).resolve()
    if not os.environ.get("PINEA_TOOLCHAIN") and not (rust/"bin/rustc.exe").is_file():
        CACHE.mkdir(parents=True,exist_ok=True)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:list(pool.map(stage,COMPONENTS))
        rust=CACHE
    (ROOT/"build").mkdir(exist_ok=True)
    rustc=rust/"bin/rustc.exe"
    subprocess.run([rustc,"--version"],check=True)
    if (ROOT/"native/runtime.rs").exists():
        subprocess.run([rustc,"--edition=2021","--target",TARGET,"--crate-type=staticlib","-C","opt-level=s",
                        "-C","panic=abort","-C","codegen-units=1","-C","lto=fat","--sysroot",rust,
                        ROOT/"native/runtime.rs","-o",ROOT/"build/libruntime.a"],check=True)
