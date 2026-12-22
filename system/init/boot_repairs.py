"""Match four optional Ubuntu units to this board, without touching a working NIC."""

import os, sys, re, subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
# A paired service kit stores install.py next to this script.
TOOLS = HERE if (HERE / "install.py").is_file() else HERE.parents[1] / "desktop/PineaDesk/tools"
sys.path.insert(0, str(TOOLS))
from install import install, require, digest, BACKUP

SYSTEM = Path('/etc/systemd/system')
ISC = ('isc-dhcp-server', 'isc-dhcp-server6')
DISPATCH = 'networkd-dispatcher'
TEE = 'tee-supplicant'
DROP = {
    DISPATCH: """[Unit]
After=systemd-networkd.service
ConditionPathExists=/run/systemd/netif/state
[Service]
ExecStart=
ExecStart=/usr/bin/python3.10 -s /usr/bin/networkd-dispatcher $networkd_dispatcher_args
""",
    TEE: """[Unit]
After=systemd-udev-trigger.service
ConditionPathExistsGlob=/dev/teepriv[0-9]*
""",
}


def file(name):
    return SYSTEM / (name + '.service.d') / '80-pineadesk-hardware.conf'


def ctl(*args, ok=(0,)):
    ret = subprocess.run(['systemctl', *args], timeout=16, text=True, stdout=subprocess.PIPE)
    require(ret.returncode in ok, 'systemctl command failed: ' + args[0])
    return ret.stdout.strip()


def usb():
    result = set()
    for f in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            args = f.read_bytes().split(b'\0')
            if os.path.basename(args[0]) == b'udhcpd':
                for name in ('usb0', 'usb1'):
                    if os.fsencode('/etc/udhcpd.' + name + '.conf') in args:
                        result.add(name)
        except OSError:
            pass
    require(result == {'usb0', 'usb1'}, 'USB DHCP not verified')


def check():
    require(os.getuid() == 0, 'root only')
    require(
        digest(BACKUP / 'before-0.13.0.tar.gz')
        == '0e3c9b3abc655a13edb95b339b36ae11d0b6597e98b6c3a98369434b9c99e33e',
        'Backup changed',
    )
    usb()
    for conf in ('/etc/dhcp/dhcpd.conf', '/etc/dhcp/dhcpd6.conf'):
        text = Path(conf).read_text()
        require(
            not re.search(
                r'(?mi)^\s*(?:include|subnet6?|host|pool|shared-network|range6?)\b', text
            ),
            'Custom DHCP server in use',
        )
    require(not any(Path('/etc/ltsp').glob('dhcp*.conf')), 'LTSP enabled')
    require(ctl('is-active', 'systemd-networkd', ok=(3,)) == 'inactive', 'networkd state changed')
    require(not any(Path('/dev').glob('teepriv*')), 'TEE hardware now available')
    subprocess.run(
        [
            '/usr/bin/python3.10',
            '-s',
            '-c',
            'from gi.repository import GLib; import dbus,dbus.mainloop.glib',
        ],
        check=True,
    )
    subprocess.run(
        ['/usr/bin/python3.10', '-s', '/usr/bin/networkd-dispatcher', '--help'],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    for name in (*ISC, *DROP):
        require(ctl('is-active', name, ok=(3,)) in ('failed', 'inactive'), 'Service changed')
        require(ctl('is-enabled', name) == 'enabled', 'Unexpected original state')
    for name in DROP:
        path = file(name)
        require(path.resolve() == path and not path.exists(), 'Drop-in exists')


def undo():
    # Validate the whole set before removing any file on a paired system.
    pending = []
    for name, body in DROP.items():
        path = file(name)
        if path.exists() or path.is_symlink():
            require(
                path.resolve() == path and path.is_file() and path.read_text() == body,
                'Modified drop-in',
            )
            pending.append(path)
    for path in pending:
        path.unlink()
    ctl('daemon-reload')
    ctl('enable', *ISC)


def run():
    check()
    try:
        for name, body in DROP.items():
            path = file(name)
            path.parent.mkdir(mode=0o755, exist_ok=True)
            install(path, body.encode())
        ctl('daemon-reload')
        ctl('disable', *ISC)
        for name in (*ISC, *DROP):
            if ctl('is-active', name, ok=(3,)) == 'failed':
                ctl('reset-failed', name)
        for name in DROP:
            ctl('start', name)
            require(
                ctl('show', name, '-p', 'ConditionResult', '--value') == 'no',
                'Absent device should skip',
            )
        usb()
        for name in (*ISC, *DROP):
            print(name, ctl('is-enabled', name, ok=(0, 1)), ctl('is-active', name, ok=(3,)))
    except BaseException:
        undo()
        raise


if __name__ == '__main__':
    if sys.argv[1:] == ['--apply']:
        run()
    elif sys.argv[1:] == ['--undo']:
        undo()
    else:
        raise SystemExit('use --apply or --undo')
