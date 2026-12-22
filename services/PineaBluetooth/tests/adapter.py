"""Hardware test for an idle, powered controller. Does not pair, log peers or play."""

from pathlib import Path
import socket, time, subprocess


def status(cmd='status'):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(2)
        s.connect('/run/pinea-bt/control')
        s.sendall((cmd + '\n').encode())
        s.shutdown(socket.SHUT_WR)
        with s.makefile('rb') as io:
            lines = io.read().decode().splitlines()
    fields = lines[0].split('\t')
    assert fields[0] == 'S' and len(fields) == 7
    return fields, sum(row.startswith('D\t') for row in lines)


def adv():
    return int(
        subprocess.check_output(
            [
                'busctl',
                'get-property',
                'org.bluez',
                '/org/bluez/hci0',
                'org.bluez.LEAdvertisingManager1',
                'ActiveInstances',
            ]
        ).split()[1]
    )


def pairable():
    return (
        subprocess.check_output(
            [
                'busctl',
                'get-property',
                'org.bluez',
                '/org/bluez/hci0',
                'org.bluez.Adapter1',
                'Pairable',
            ]
        ).split()[1]
        == b'true'
    )


def check():
    home = Path('/run/pineadesk/state').read_text()
    assert home.strip().endswith(' home')

    def tick():
        time.sleep(0.43)
        assert Path('/run/pineadesk/state').read_text() == home
        return status()

    status()
    for i in range(4):
        fields, _ = tick()
        if fields[1] == '1' and fields[5] == '1':
            break
    print('preflight: power, scan, visible, playback', fields[1:4], fields[5], flush=True)
    assert fields[1:4] == ['1', '0', '0'] and fields[5] == '1'
    initial = adv()
    assert initial == 0 and not pairable()
    active = False
    found = 0
    try:
        status('scan 1')
        for _ in range(14):
            f, count = tick()
            active |= f[2] == '1'
            found = max(found, count)
    finally:
        status('scan 0')
    print('scan active', active, 'entries', found, flush=True)
    assert active
    for _ in range(3):
        f, count = tick()
    assert f[2] == '0'
    try:
        status('visible 1')
        for _ in range(8):
            f, count = tick()
            if f[3] == '1' and adv() > initial:
                break
        print('visible', f[3], 'advertisements', adv(), 'status', f[4], flush=True)
        assert f[3] == '1' and adv() > initial and pairable()
    finally:
        status('visible 0')
    for _ in range(4):
        f, count = tick()
    assert f[1:4] == ['1', '0', '0'] and adv() == initial and not pairable()
    print('PASS search, NUS registration + discoverability, restore')


if __name__ == '__main__':
    check()
