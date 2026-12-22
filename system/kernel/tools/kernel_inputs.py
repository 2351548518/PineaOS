"""Pin host tools in build/kernel29. Do not install anything on Windows."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse, hashlib, lzma, re, shutil, subprocess, tempfile, urllib.request

BASE = Path(__file__).resolve().parents[1] / "build" / "kernel29"
JAMMY = "c14060cd8c6d625874dfcb9523a35a395bf4865c28b6b6a82569ef326fe92dc6"
QEMU = "ce9e978ccf715a9cb987c7097ce7e99eb60567af771672eb215895943e89e3e0fa86dafa21394cd4dcfcb9b3f796515c43daa3dd1bef8983917bcc0466a6d2c8"
UBUNTU = ["https://mirrors.tuna.tsinghua.edu.cn/ubuntu/", "https://archive.ubuntu.com/ubuntu/"]
PACKAGES = """linux-image-5.15.0-25-generic linux-modules-5.15.0-25-generic busybox-static
gzip bash libtinfo6 libreadline8 bc bison flex m4 libsigsegv2 libfl2
binutils binutils-common binutils-x86-64-linux-gnu binutils-aarch64-linux-gnu libctf-nobfd0 libctf0 libbinutils
gcc gcc-11 cpp cpp-11 libgcc-11-dev gcc-aarch64-linux-gnu gcc-11-aarch64-linux-gnu
cpp-aarch64-linux-gnu cpp-11-aarch64-linux-gnu libgcc-11-dev-arm64-cross
libc6 libc6-dev libgcc-s1 libcrypt1 libcrypt-dev linux-libc-dev libstdc++6
libelf1 libelf-dev libssl3 libssl-dev zlib1g-dev zlib1g libgmp10 libisl23 libmpc3 libmpfr6 libzstd1
libpcre3 perl-base make libpcre2-8-0 xz-utils liblzma5 tar libacl1 libselinux1 libattr1
coreutils grep sed mawk findutils kmod libkmod2 libcap2""".split()


def obtain(urls, path, check, limit=32 * 1024 * 1024, offline=False):
    if path.is_symlink() or path.resolve() != path or not path.is_relative_to(BASE):
        raise ValueError(path)
    alg = "sha512" if len(check) == 128 else "sha256"

    def valid(p):
        with p.open("rb") as handle:
            return (
                p.stat().st_size <= limit and hashlib.file_digest(handle, alg).hexdigest() == check
            )

    if path.exists():
        if not valid(path):
            raise ValueError("Cached file changed " + path.name)
        return path
    if offline:
        raise FileNotFoundError(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    for url in urls * 2:
        try:
            with urllib.request.urlopen(url, timeout=90) as response:
                if not response.geturl().startswith("https://") or response.status != 200:
                    raise ValueError("Origin changed")
                with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                    p = Path(tmp) / "tmp"
                    with p.open("xb") as output:
                        while chunk := response.read(1024 * 1024):
                            if output.tell() + len(chunk) > limit:
                                raise ValueError("Size exceeded")
                            output.write(chunk)
                    if not valid(p):
                        raise ValueError("Digest mismatch")
                    p.rename(path)
                    return path
        except Exception as e:
            print(path.name, e, flush=True)
    raise RuntimeError("Missing verified package " + path.name)


def packages(offline=True):
    rel = obtain(
        [url + "dists/jammy/InRelease" for url in UBUNTU],
        BASE / "InRelease",
        JAMMY,
        offline=offline,
    )
    h = re.search(
        rb"^ ([0-9a-f]{64}) +(\d+) main/binary-amd64/Packages.xz$", rel.read_bytes(), re.M
    )
    index = obtain(
        [url + "dists/jammy/main/binary-amd64/Packages.xz" for url in UBUNTU],
        BASE / "main.xz",
        h[1].decode(),
        int(h[2]),
        offline,
    )
    items = {}
    for txt in lzma.decompress(index.read_bytes()).decode().split("\n\n"):
        name = txt.split("\n", 1)[0][9:]
        if name not in PACKAGES:
            continue
        info = dict(
            line.split(": ", 1)
            for line in txt.splitlines()
            if ": " in line and not line.startswith(" ")
        )
        if not re.fullmatch(r"pool/main/[a-z0-9]+/[\w.+-]+/[\w.+~-]+\.deb", info["Filename"]):
            raise ValueError(info["Filename"])
        items[name] = info
    if set(items) != set(PACKAGES):
        raise ValueError(set(PACKAGES) - set(items))

    def get(name):
        entry = items[name]
        return obtain(
            [url + entry["Filename"] for url in UBUNTU],
            BASE / "debs" / (name + ".deb"),
            entry["SHA256"],
            int(entry["Size"]),
            offline,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(get, PACKAGES))


def qemu(offline=True):
    return obtain(
        [
            "https://qemu.weilnetz.de/w64/" + folder + "qemu-w64-setup-20261218.exe"
            for folder in ("", "2026/")
        ],
        BASE / "qemu.nsis",
        QEMU,
        240 * 1024**2,
        offline,
    )


MSP_BASE = "https://raw.githubusercontent.com/sipeed/maix_ax620e_sdk_msp/4ac69f9b79cb26f7f5db03106d8165fadfcd5411/out/arm64_glibc/include/"
MSP_HEADERS = {
    "ax_global_type.h": "db16ab50282544aa8e4c5e7c55bd6713b0c4dc1921f8ff3d5aeaca85abce2488",
    "ax_gzipd_api.h": "55d40bc4ecb9b75e6bdb07fa07f5f9ecd6099af624b608f3cba41064d58f6c9d",
    "ax_base_type.h": "1ade71f0acfdbaf7e8856479c272a5fc4aa747c61b6c0bc23c127c3da238ed2c",
}


def msp(offline=True):
    return [
        obtain([MSP_BASE + k], BASE / "msp" / k, sha, 256 * 1024, offline)
        for k, sha in MSP_HEADERS.items()
    ]


PINMUX_DIR = "build/projects/AX630C_emmc_arm64_k419_sipeed_maixcam2/pinmux/"
PINMUX_BASE = (
    "https://raw.githubusercontent.com/sipeed/maix_ax620e_sdk/56359e1b1c8462b38937dafbf668cb759f9a7f85/"
    + PINMUX_DIR
)
PINMUX_HEADERS = {
    "AX630C_EVB_pinmux.h": "a3ae486fcf312b2142e89285a14d161a63fefcd90f45c9b030c86a7b9fcdcf5f",
    "AX630C_DEMO_pinmux.h": "8cb369dd9447c4a56377342ec8f2346b85ed7b7c80dbe9067ad1706d6c2166f6",
    "AX620Q_DEMO_pinmux.h": "5d69418cad486c5cb277f1a0346f7b5bea14d8015902657a2681a33dfab1cb70",
    "AX620Q_EVB_pinmux.h": "4206372c197dfb4f63db8bacbef013a974cabc7708f290b14b7027cda863588c",
}


def pinmux(offline=True):
    return [
        obtain([PINMUX_BASE + k], BASE / "pinmux" / k, sha, 256 * 1024, offline)
        for k, sha in PINMUX_HEADERS.items()
    ]


QEMU_TREE = "bc855f5e38dba4e0bea8879cab3a3f5a1849a27548e941800055272c9a2b78c6"


def verify_qemu(directory):
    h = hashlib.sha256()
    if directory.resolve() != directory:
        raise ValueError("QEMU directory is a link")
    for p in sorted(directory.rglob("*"), key=lambda x: x.relative_to(directory).as_posix()):
        if p.resolve() != p:
            raise ValueError("QEMU dependency is a link")
        if p.is_file():
            h.update(
                p.relative_to(directory).as_posix().encode()
                + b"\0"
                + hashlib.sha256(p.read_bytes()).digest()
            )
    if h.hexdigest() != QEMU_TREE:
        raise ValueError("Unexpected QEMU file set, DLL, ROM or executable")
    return directory / "qemu-system-x86_64.exe"


def prepare_qemu(offline, sevenzip=None):
    archive = qemu(offline)
    dest = BASE / "qemu"
    if not dest.exists():
        tool = sevenzip or shutil.which("7z.exe")
        if not tool or not Path(tool).is_file():
            raise FileNotFoundError("Please specify an existing 7-Zip executable using --sevenzip")
        with tempfile.TemporaryDirectory(dir=BASE) as tmp:
            root = Path(tmp) / "qemu"
            subprocess.run(
                [
                    str(Path(tool).resolve()),
                    "x",
                    "-tNsis",
                    "-o" + str(root),
                    "-y",
                    str(archive),
                    "qemu-system-x86_64.exe",
                    "*.dll",
                    r"share\*.bin",
                    r"share\*.rom",
                ],
                stdin=subprocess.DEVNULL,
                check=True,
                cwd=tmp,
                timeout=150,
            )
            verify_qemu(root)
            root.rename(dest)
    return verify_qemu(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch", action="store_true", help="Allow HTTPS downloads of pinned public inputs only"
    )
    parser.add_argument("--sevenzip", type=Path)
    args = parser.parse_args()
    BASE.mkdir(exist_ok=True, parents=True)
    print(prepare_qemu(not args.fetch, args.sevenzip))
    print(len(pinmux(not args.fetch)), "pinmux headers verified")
    print(len(msp(not args.fetch)), "MSP headers verified")
    print(len(packages(not args.fetch)), "host archives verified")
