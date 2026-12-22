"""Build one non-bootable ARM64 engineering artifact in a disposable offline x86 VM."""

import argparse, hashlib, io, re, stat, subprocess, sys, tarfile, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kernel_inputs import BASE, packages, prepare_qemu, msp, pinmux, PINMUX_DIR

PROJECT = BASE.parents[1]
PREV = BASE.parent / "kernel27"
PREFIX = "maix_ax620e_sdk_kernel-140716baac208402ec33bc51b1cf6493949d16d5"
CONFIGS = {
    "stock": (
        BASE.parent / "system27/firmware/kernel.config",
        "11de5af66cca5ac32a2e46d0190e216bb317ee71dae735510a16774dd011f569",
    ),
    "pids": (
        PREV / "pids.merged",
        "ef4afded17f8604dafb05f47cb68eddec5de669c972851fe0da2387b95eb633a",
    ),
    "memory-pids": (
        PREV / "memory-pids.merged",
        "af21591616433d1b76e225ace0176d6a721ebad0c2c1aeda21d566741d45ca95",
    ),
    "memory-pids-cpu": (
        PREV / "memory-pids-cpu.merged",
        "ad47aec3bcfbfdb5616be7b669317cd777eb497d64a20b2731e1c18cd6497e0a",
    ),
}


def checked(path, sha):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(path)
    return data


def data_tar(path):
    with path.open("rb") as src:
        if src.read(8) != b"!<arch>\n":
            raise ValueError(path)
        while head := src.read(60):
            size = int(head[48:58])
            if head.startswith(b"data.tar"):
                content = src.read(size)
                if head.startswith(b"data.tar.zst"):
                    import zstandard

                    content = zstandard.ZstdDecompressor().decompress(
                        content, max_output_size=384 * 1024**2
                    )
                return tarfile.open(fileobj=io.BytesIO(content), mode="r:*")
            src.seek(size + size % 2, 1)
    raise ValueError(path)


class Cpio:
    def __init__(self, out):
        self.out = out
        self.names = set()

    def pad(self, n=4):
        self.out.write(bytes(-self.out.tell() % n))

    def add(self, name, body=b"", mode=0o100644, dev=(0, 0)):
        if not name or name in self.names:
            return
        if name.startswith("/") or ".." in name.split("/"):
            raise ValueError(name)
        if "/" in name:
            self.add(name.rsplit("/", 1)[0], mode=0o40755)
        self.names.add(name)
        raw = name.encode() + b"\0"
        fields = (len(self.names), mode, 0, 0, 1, 1700000000, len(body), 0, 0, *dev, len(raw), 0)
        self.out.write(b"070701" + b"".join(f"{n:08x}".encode() for n in fields) + raw)
        self.pad()
        self.out.write(body)
        self.pad()

    def end(self):
        self.add("TRAILER!!!", mode=0)
        self.pad(512)


def archive(out, inputs, target, workspace):
    fs = Cpio(out)
    for name in "bb dev proc sys tmp vm sbin etc usr/bin usr/sbin bin".split():
        fs.add(name, mode=0o40755)
    fs.add("dev/console", mode=0o20600, dev=(5, 1))
    fs.add("etc/passwd", b"root:x:0:0:root:/:/bin/sh\n")
    fs.add("etc/group", b"root:x:0:\n")
    for path in inputs:
        with data_tar(path) as tf:
            for entry in tf:
                name = entry.name.removeprefix("./")
                if name.startswith("boot/vmlinuz-"):
                    (workspace / "vmlinuz").write_bytes(tf.extractfile(entry).read())
                    continue
                if path.name.startswith("linux-modules"):
                    if name.startswith("boot/config-"):
                        (workspace / "vm.config").write_bytes(tf.extractfile(entry).read())
                    if not re.search(
                        "/virtio(_ring|_pci|_pci_modern_dev|_pci_legacy_dev|_blk)?[.]ko$", name
                    ):
                        continue
                    name = "vm/" + name.split("/")[-1]
                if name.startswith(
                    (
                        "usr/share/doc",
                        "usr/share/locale",
                        "usr/share/man",
                        "usr/share/info",
                        "boot/",
                    )
                ):
                    continue
                if entry.isfile() or entry.islnk():
                    fs.add(name, tf.extractfile(entry).read(), stat.S_IFREG | (entry.mode & 0o777))
                elif entry.issym():
                    fs.add(name, entry.linkname.encode(), 0o120777)
    for name, link in [("bin/sh", "bash"), ("usr/bin/cc", "gcc"), ("usr/bin/awk", "mawk")]:
        fs.add(name, link.encode(), 0o120777)
    fs.add(
        "init", (PROJECT / "tools/kernel_guest.sh").read_bytes().replace(b"\r\n", b"\n"), 0o100755
    )
    if target != "test":
        for k, args in CONFIGS.items():
            fs.add(k + ".config", checked(*args))
        for header in pinmux():
            fs.add("proj/" + PINMUX_DIR + header.name, header.read_bytes())
        for header in msp():
            fs.add("proj/msp/out/arm64_glibc/include/" + header.name, header.read_bytes())
        fs.add("target", target.encode())
        fs.add(
            "probe.c",
            checked(
                PROJECT / "tools/kernel_layout.c",
                "1fdfb3d05dd1e0a35776785e2154b5fa2d6c96cf8172f5d87d53bf34a27be2be",
            ),
        )
        fs.add(
            "sdk.tar.gz",
            checked(
                PREV / (PREFIX + ".tar.gz"),
                "8c934f81f1a143f84921e57995114cce75d8d794ead1a88d5f166309426bfb13",
            ),
        )
        stub = io.BytesIO()
        Cpio(stub).end()
        fs.add("stub.cpio", stub.getvalue())
    fs.end()


def execute(target, accel, workspace):
    exe = prepare_qemu(offline=True)
    inputs = packages(offline=True)
    serial = workspace / (target + ".log")
    raw = workspace / (target + ".raw")
    with (workspace / "root.cpio").open("xb") as out:
        archive(out, inputs, target, workspace)
    with raw.open("xb") as f:
        f.truncate(128 * 1024 * 1024)
    test = target == "test"
    args = [
        str(exe),
        "-no-user-config",
        "-display",
        "none",
        "-monitor",
        "none",
        "-vga",
        "none",
        "-nic",
        "none",
        "-serial",
        "stdio",
        "-L",
        str(exe.parent / "share"),
        "-no-reboot",
        "-accel",
        accel,
        "-smp",
        ("2" if test else "8"),
        "-m",
        ("2048" if test else "8192"),
        "-kernel",
        "vmlinuz",
        "-initrd",
        "root.cpio",
        "-append",
        "console=ttyS0 loglevel=3 panic=1 k29.test=" + str(int(test)),
        "-drive",
        "file=" + raw.name + ",format=raw,if=virtio",
    ]
    print("Starting isolated VM", serial, flush=True)
    with serial.open("wb") as out:
        proc = subprocess.run(
            args,
            cwd=workspace,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS,
            timeout=75 if test else 2400,
        )
    text = serial.read_text(errors="replace")
    print(text[-1600:])
    if proc.returncode or "K29 DONE=0" not in text:
        serial.replace(BASE / (target + ".failed.log"))
        with tarfile.open(raw, mode="r:") as tf:
            for item in tf:
                if (
                    item.name in {"build.log", "./build.log"}
                    and item.isfile()
                    and item.size < 8 * 1024**2
                ):
                    log = workspace / "failed.log"
                    log.write_bytes(tf.extractfile(item).read())
                    log.replace(BASE / (target + ".failed-build.log"))
        raise SystemExit(1)
    if test:
        with tarfile.open(raw, mode="r:") as tf:
            if tf.extractfile("test.o").read(20)[18:20] != b"\xb7\x00":
                raise ValueError("Smoke test did not produce ARM64")
    else:
        from kernel_check import check_archive

        try:
            check_archive(raw)
        except Exception:
            raw.replace(BASE / (target + ".rejected.raw"))
            serial.replace(BASE / (target + ".rejected.log"))
            raise
    raw.replace(BASE / raw.name)
    serial.replace(BASE / serial.name)


def run(target, accel):
    import msvcrt

    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        with (BASE / "vm.lock").open("a+b") as lock:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            execute(target, accel, Path(tmp))
    if target != "test":
        subprocess.run(
            [sys.executable, "-IB", str(PROJECT / "tools/kernel_check.py"), target], check=True
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=["test", *CONFIGS])
    parser.add_argument(
        "--accel", choices=["whpx", "whpx,kernel-irqchip=off", "tcg,thread=multi"], default="whpx"
    )
    cli = parser.parse_args()
    run(cli.target, cli.accel)
