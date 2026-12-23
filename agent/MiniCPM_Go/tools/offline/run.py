"""Run the synthetic ARM64 tests in a networkless, diskless VM on Windows."""

import argparse, sys, subprocess, re, os, hashlib, tempfile, json, tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cross import SUITE, ROOT, LIBS, SERVICE

RUST = ("rust_dispatch", "rust_runtime")
UI = "rust_ui"
SERVICES = ROOT.parents[1] / "services/target"
HARDWARE = {
    name: SERVICES / "aarch64-unknown-linux-gnu/release" / ("pinea-" + name)
    for name in ("camera", "audio", "power")
}
HARDWARE["lease_tests"] = SERVICES / "lease-tests"
from packages import here, BASE, index, package, arm, emulator
from kernel_vm import Cpio, data_tar
from kernel_inputs import verify_qemu


def add_inputs(fs, tmp, names):
    ix = index('main', 'amd64')
    for path, pattern, target in [
        (package(ix, 'amd64', 'busybox-static'), 'bin/busybox', 'bin/busybox'),
        (
            package(ix, 'amd64', 'linux-image-5.15.0-25-generic'),
            'boot/vmlinuz-5.15.0-25-generic',
            None,
        ),
        (emulator(), 'usr/bin/qemu-aarch64-static', 'bin/arm64'),
    ]:
        with data_tar(path) as tf:
            t = tf.getmember('./' + pattern)
            if not t.isfile():
                raise ValueError(pattern)
            body = tf.extractfile(t).read()
            if target:
                fs.add(target, body, 0o100755)
            else:
                (tmp / 'linux').write_bytes(body)
    fs.add('bin/sh', b'busybox', 0o120777)
    libraries = arm()
    if UI in names:
        # Exercise the real FreeType path with a redistributable CJK test
        # font. No board files or personal fonts enter the VM.
        arm_index = index('main', 'arm64')
        libraries.extend(
            package(arm_index, 'arm64', name)
            for name in ('libfreetype6', 'libbz2-1.0', 'libpng16-16')
        )
        with data_tar(package(arm_index, 'arm64', 'fonts-arphic-uming')) as tf:
            font = tf.extractfile('./usr/share/fonts/truetype/arphic/uming.ttc').read()
            fs.add('maixapp/share/font/SourceHanSansCN-Regular.otf', font, 0o100444)
    for path in libraries:
        with data_tar(path) as tf:
            for e in tf:
                name = e.name.split('/')[-1]
                if not re.fullmatch(r'\./(?:usr/)?lib/aarch64-linux-gnu/[^/]+[.]so[.0-9]*', e.name):
                    continue
                if e.isfile():
                    fs.add('lib/' + name, tf.extractfile(e).read(), 0o100755)
                elif e.issym() and '/' not in e.linkname:
                    fs.add('lib/' + name, e.linkname.encode(), 0o120777)
    for lib in LIBS:
        data = (here.parent / 'sys' / lib).read_bytes()
        if data[:4] != b'\x7fELF' or data[18:20] != b'\xb7\0':
            raise ValueError(lib)
        fs.add('lib/' + lib, data, 0o100755)
    hashes = {}
    for name in names:
        src = (
            ROOT / 'build/ui53/ui53-tests' if name == UI else HARDWARE.get(name, here.parent / name)
        )
        if src.resolve() != src:
            raise ValueError('unexpected input alias')
        data = src.read_bytes()
        if data[:4] != b'\x7fELF' or data[18:20] != b'\xb7\0':
            raise ValueError(name)
        hashes[name] = hashlib.sha256(data).hexdigest()
        fs.add('tests/' + name, data, 0o100755)
    return hashes


def archive(tmp, names):
    with (tmp / 'root.cpio').open('wb') as f:
        fs = Cpio(f)
        for name in 'bin dev proc sys etc lib tests run'.split():
            fs.add(name, mode=0o40755)
        fs.add('tmp', mode=0o41777)
        fs.add('dev/console', mode=0o20600, dev=(5, 1))
        fs.add(
            'etc/passwd', b'root:x:0:0:root:/:/bin/sh\nnobody:x:65534:65534:nobody:/tmp:/bin/sh\n'
        )
        fs.add('etc/group', b'root:x:0:\nnobody:x:65534:\n')
        fs.add('etc/shadow', b'root:*:1:0:99999:7:::\nnobody:*:1:0:99999:7:::\n', 0o100600)
        if os.getenv('APPS70') == '1':
            # Exercise the compiled catalog against independent project IDs.
            # C++ formatting and the order of the catalog must not affect this fixture.
            apps = ROOT.parents[1] / 'apps'
            ids = []
            for project in sorted(apps.glob('*/project.toml')):
                app_id = tomllib.loads(project.read_text(encoding='utf-8'))['project']['id']
                if app_id != project.parent.name:
                    raise ValueError('mismatched app directory')
                ids.append(app_id)
            ids.append('minicpm_go')
            if (
                len(ids) != 52
                or len(set(ids)) != 52
                or not all(re.fullmatch(r'[a-z0-9_]+', k) for k in ids)
            ):
                raise ValueError('invalid test catalog')
            fs.add('maixapp/apps/app.info', ''.join(f'[{k}]\nexec={k}\n' for k in ids).encode())
            fs.add('opt/pineacam/apps16', b'test-release', 0o120777)
            for k in ids:
                fs.add('maixapp/apps/' + k + '/' + k, b'', 0o100444)
                if k != 'minicpm_go':
                    fs.add('opt/pineacam/test-release/' + k + '/libapp.so', b'fixture', 0o100444)
            print('APPS70 simulated metadata', len(ids), flush=True)
        executables = [*names, "worker53"]
        if "rust_runtime" in names:
            executables.append(SERVICE)
        if "lease_tests" in names:
            executables.extend(k for k in HARDWARE if k != "lease_tests")
        hashes = add_inputs(fs, tmp, executables)
        fs.add(
            'init',
            b"""#!/bin/sh
export PATH=/bin
B=/bin/busybox
$B mount -t proc proc /proc
$B mount -t sysfs sysfs /sys
$B mount -t devtmpfs devtmpfs /dev
$B mkdir -p /dev/pts
$B mount -t devpts devpts /dev/pts || exit 95
$B chmod 1777 /tmp
ulimit -c 0
echo 'START70'
$B su -s /bin/sh -c '/run-suite' nobody
echo RESULT70 $?
$B poweroff -f
""",
            0o100755,
        )
        fs.add(
            'run-suite',
            (
                """#!/bin/sh
set -eu
[ "$(/bin/busybox id -u)" = 65534 ] || exit 99
echo 'UID70 65534'
export LANG=C.UTF-8 LD_LIBRARY_PATH=/lib HOME=/tmp
cd /tmp
status=0
/bin/busybox timeout 10 /bin/arm64 -cpu cortex-a53 /tests/worker53 || status=$?
[ "$status" = 64 ] || exit 98
echo 'AGENT70 ELF loaded, no job'
if [ -x /tests/native_service ]; then
    /bin/busybox mkdir /tmp/test-service
    status=0
    (cd /tmp/test-service && /bin/busybox timeout 15 /bin/arm64 -cpu cortex-a53 /tests/native_service) >service.log 2>&1 || status=$?
    [ "$status" = 1 ] || exit 97
    /bin/busybox grep -q "MiniCPM Go:" service.log || exit 96
    echo 'SERVICE70 C++ service entered Rust runtime and rejected missing credentials'
fi
if [ -x /tests/lease_tests ]; then
    for name in camera audio power; do
        status=0
        /bin/busybox timeout 10 /bin/arm64 -cpu cortex-a53 "/tests/$name" >service.log 2>&1 || status=$?
        [ "$status" = 1 ] || exit 95
        /bin/busybox grep -q 'expected one systemd socket' service.log || exit 94
        echo "HARDWARE70 $name rejected missing activation"
    done
fi
if [ -e /maixapp/apps/app.info ] && [ -x /tests/environment ]; then
    /bin/busybox timeout 15 /bin/arm64 -cpu cortex-a53 /tests/environment --live
fi
rc=0
for test in """
                + ' '.join(names)
                + """; do
  echo RUN70 "$test"
  result=0
  /bin/busybox timeout 60 /bin/arm64 """
                + ("-strace " if os.getenv("DEBUG70") else "")
                + """-cpu cortex-a53 /tests/"$test" || result=$?
  echo STATUS70 "$test" "$result"
  [ "$result" = 0 ] || rc=1
done
exit "$rc"
"""
            ).encode(),
            0o100755,
        )
        fs.end()
    return hashes


def main(args):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hardware",
        action="store_true",
        help="Verify resource leases and non-activated service behavior",
    )
    parser.add_argument(
        "--rust",
        action="store_true",
        help="Also exercise the Rust runtime, scheduler and C++ service",
    )
    parser.add_argument(
        '--ui', action='store_true', help='Exercise the Rust frontend without hardware'
    )
    parser.add_argument("tests", nargs="*", help="Explicit C++ test names (default: all)")
    options = parser.parse_args(args)
    names = options.tests or list(SUITE)
    if not set(names) <= set(SUITE):
        raise ValueError('not an offline test')
    if options.rust:
        names.extend(RUST)
    if options.ui:
        names.append(UI)
    if options.hardware:
        names.append("lease_tests")
    if not here.is_dir() or not (BASE / 'InRelease').is_file():
        raise SystemExit('Missing local QEMU cache. See tools/offline/README.md.')
    if len(names) != len(set(names)) or len(names) > 48:
        raise ValueError('duplicate or too many tests')
    for t in names:
        if not re.fullmatch(r'[A-Za-z_][a-zA-Z0-9_]{1,70}', t):
            raise ValueError('bad name')
        if t in RUST or t in HARDWARE or t == UI:
            continue
        if not any(
            (ROOT / folder / (t + '.cpp')).is_file() for folder in ['native/agent/tests', 'tests']
        ):
            raise ValueError('not a test ' + t)
    exe = verify_qemu(BASE / 'qemu')
    with tempfile.TemporaryDirectory(dir=here, prefix='vm-') as ws:
        tmp = Path(ws)
        stamp = tmp.name
        hashes = archive(tmp, names)
        log = here / (stamp + '.log')
        (here / (stamp + '.json')).write_text(json.dumps(hashes, indent=2), encoding='ascii')
        print('AIRGAP', log, flush=True)
        args = [
            str(exe),
            '-no-user-config',
            '-display',
            'none',
            '-monitor',
            'none',
            '-vga',
            'none',
            '-nic',
            'none',
            '-serial',
            'stdio',
            '-L',
            str(exe.parent / 'share'),
            '-no-reboot',
            '-accel',
            os.getenv('ACCEL70', 'whpx'),
            '-smp',
            '2',
            '-m',
            '1200',
            '-kernel',
            'linux',
            '-initrd',
            'root.cpio',
            '-append',
            'console=ttyS0 loglevel=3 panic=1',
        ]
        with log.open('wb') as out:
            proc = subprocess.run(
                args,
                cwd=tmp,
                stdout=out,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS,
                timeout=70 + 62 * len(names),
            )
        txt = log.read_text(encoding='utf8', errors='replace')
        print(txt[-4200:])
        if (
            proc.returncode
            or 'UID70 65534' not in txt
            or 'RESULT70 0' not in txt
            or re.findall(r'^STATUS70 (\w+) 0$', txt, re.M) != names
        ):
            return 1
        print('PASS70', len(names))
        return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
