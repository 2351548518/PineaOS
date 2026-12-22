"""Board-only. Fixed program files, never profiles, pairing keys or user data."""

from pathlib import Path
import os, sys, time, hashlib, zipfile, json, subprocess, tempfile, fcntl, shutil

here = Path(__file__).resolve().parent
os.chdir(here)
sys.path.insert(0, str(here.parents[1] / 'tools'))
import release55 as prev

sdk = Path('/opt/pineacam/apps16')
desk = Path('/maixapp/apps/pinea_desk')
go = Path('/maixapp/apps/minicpm_go')
bt = Path('/opt/pineacam/bluetooth')
arm = here / 'audio/usr/lib/aarch64-linux-gnu'
etc = Path('/etc/systemd/system')
apps = 'settings app_store map_voxcpm_cam2 map_vision_cam2 picoclaw map_ocr_cam2 modelbest_update speech image_generation local_vlm local_chat maixhub map_omni_cam2'.split()
ui = {sdk / a / 'libapp.so': here / 'stage' / a for a in apps}
ui.update(
    {
        sdk / 'settings/settings_wireless.py': here / 'stage/settings_wireless.py',
        desk / 'bt_pointer.py': here / 'stage/bt_pointer.py',
        desk / 'main.py': here / 'stage/main.py',
        desk / 'session.py': here / 'stage/session.py',
        go / 'go-ui53': here / 'stage/go-ui53',
        go / 'app.yaml': here / 'stage/app.yaml',
        prev.r.FRONT: here / 'stage/frontend21',
    }
)
services = ['pinea-bt.service', 'pinea-bt.socket', 'pinea-bluealsa.service']
system = {etc / n: here / n for n in services}
system.update(
    {
        bt / 'pinea-bt': here / 'pinea-bt',
        bt / 'bluealsa': here / 'audio/usr/bin/bluealsa',
        Path('/etc/dbus-1/system.d/pinea-bluealsa.conf'): here
        / 'audio/etc/dbus-1/system.d/bluealsa.conf',
        Path('/etc/alsa/conf.d/20-pinea-bluealsa.conf'): here
        / 'audio/etc/alsa/conf.d/20-bluealsa.conf',
        Path('/etc/alsa/conf.d/98-pinea-bt.conf'): here / '98-pinea-bt.conf',
    }
)
for name in ['libsbc.so.1', 'libbluetooth.so.3', 'libldacBT_abr.so.2', 'libldacBT_enc.so.2']:
    system[bt / 'lib' / name] = arm / name
for name in ['libasound_module_pcm_bluealsa.so', 'libasound_module_ctl_bluealsa.so']:
    system[bt / 'lib' / name] = arm / 'alsa-lib' / name
for name in [
    'libsbc1',
    'libbluetooth3',
    'libldacbt-abr2',
    'libldacbt-enc2',
    'bluez-alsa-utils',
    'libasound2-plugin-bluez',
]:
    file = here / 'audio/usr/share/doc' / name / 'copyright'
    if file.exists():
        system[bt / 'licenses' / name] = file

backup = here / 'backup56.zip'
state = here / 'current.json'
paths = {**ui, **system}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def read(p):
    assert not p.is_symlink(), p
    if not p.exists():
        return '-'
    assert p.is_file() and p.stat().st_nlink == 1 and p.stat().st_uid == 0, p
    return sha(p.read_bytes())


def snapshot():
    return {str(p): read(p) for p in paths}


def save(p, data, mode):
    p.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    assert not p.parent.is_symlink() and not p.is_symlink()
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        os.fchmod(f.fileno(), mode)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, p)
    fd = os.open(p.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def record(s):
    save(state, json.dumps(s).encode(), 0o600)


def archive():
    assert not backup.exists() and not state.exists()
    s = snapshot()
    assert all(s[str(p)] == '-' for p in system)
    with zipfile.ZipFile(backup, 'x', zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        modes = {}
        for p in paths:
            if s[str(p)] != '-':
                z.write(p, str(p)[1:])
                modes[str(p)] = p.stat().st_mode & 0o777
        z.writestr('manifest.json', json.dumps([s, modes]))
    os.chmod(backup, 0o600)
    with zipfile.ZipFile(backup) as z:
        assert z.testzip() is None
    record(s)
    print("backup", sha(backup.read_bytes()), len(s))


def unit(*args, check=True):
    return subprocess.run(['systemctl', *args], timeout=25, check=check)


def toggle(on):
    unit('daemon-reload')
    unit('reload', 'dbus.service')
    if on:
        unit('enable', '--now', 'pinea-bluealsa.service', 'pinea-bt.socket')
        unit('is-active', 'pinea-bluealsa.service', 'pinea-bt.socket')


def apply(group, restoring):
    items = system if group == 'system' else ui
    with zipfile.ZipFile(backup) as z:
        old, modes = json.loads(z.read('manifest.json'))
        previous = json.loads(state.read_text())
        assert set(old) == set(previous) == set(map(str, paths))
        original = snapshot()
        if not restoring:
            assert original == previous, "unexpected file changes"
        else:
            intent = (
                json.loads(Path('intent.json').read_text()) if Path('intent.json').exists() else {}
            )
            assert all(v in (old[k], previous[k], intent.get(k)) for k, v in original.items())
        selected = {}
        for p, src in items.items():
            k = str(p)
            mode = modes.get(
                k,
                0o755
                if p.name in ('pinea-bt', 'bluealsa', 'libapp.so', 'go-ui53', 'frontend21')
                else 0o644,
            )
            if restoring:
                data = z.read(k[1:]) if old[k] != '-' else None
                assert (sha(data) if data else '-') == old[k]
            else:
                assert src.is_file() and src.stat().st_size > 0
                data = src.read_bytes()
            if (sha(data) if data else '-') != original[k]:
                selected[p] = (data, mode)
        if not selected:
            return
        token = prev.ready(False, []) if group == 'ui' else None
        home = prev.v.idle()
        prev.quiet(home)
        if group == 'system' and restoring:
            unit('disable', '--now', 'pinea-bt.socket', 'pinea-bluealsa.service', check=False)
            unit('stop', 'pinea-bt.service', check=False)
        intent = original.copy()
        for p, (data, mode) in selected.items():
            intent[str(p)] = sha(data) if data else '-'
        save(Path('intent.json'), json.dumps(intent).encode(), 0o600)
        prior = {}
        try:
            for p, (data, mode) in selected.items():
                prev.quiet(home)
                assert read(p) == original[str(p)]
                prior[p] = (
                    (p.read_bytes(), p.stat().st_mode & 0o777) if p.exists() else (None, None)
                )
                if data is None:
                    p.unlink()
                else:
                    save(p, data, mode)
            assert snapshot() == intent
            if group == 'ui':
                prev.r.restart(token)
            else:
                toggle(not restoring)
            record(intent)
            Path('intent.json').unlink()
            print(group, 'restored' if restoring else 'updated', len(selected))
        except BaseException:
            if group == 'system' and not restoring:
                unit('disable', '--now', 'pinea-bt.socket', 'pinea-bluealsa.service', check=False)
                unit('stop', 'pinea-bt.service', check=False)
            for p, (data, mode) in reversed(list(prior.items())):
                if data is None:
                    p.unlink(missing_ok=True)
                else:
                    save(p, data, mode)
            if group == 'system':
                toggle(restoring)
            elif prev.v.BOARD.read_text().strip() in (home, ''):
                unit('restart', 'pineadesk.service')
            raise


if __name__ == '__main__':
    assert __debug__ and os.geteuid() == 0
    with open('lock56', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cmd = sys.argv[1]
        if cmd == 'backup':
            archive()
        elif cmd == 'verify':
            assert snapshot() == json.loads(state.read_text())
            print('verified', len(paths), prev.v.BOARD.read_text().strip())
        elif cmd in ('system', 'ui', 'restore-system', 'restore-ui'):
            apply(cmd.split('-')[-1], cmd.startswith('restore-'))
        else:
            raise SystemExit('invalid mode')
