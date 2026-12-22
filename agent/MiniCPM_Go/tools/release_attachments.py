"""Board-side release, placed in build/desk57 beside pinned artifacts."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import zipfile

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1] / 'tools'))
import release_navigation as previous

r, v = previous.r, previous.v
files = [
    r.A / name
    for name in ('attachments57.py', 'bridge54.py', 'companion54.py', 'app.yaml', 'go-ui53')
]
files.extend([r.D / 'session.py', r.FRONT])
backup = here / 'backup57.zip'
state = here / 'current57.json'
intent = here / 'intent57.json'


def sha(data):
    return hashlib.sha256(data).hexdigest() if data is not None else '-'


def read(p):
    v.secure(p.parent)
    assert not p.is_symlink()
    if not p.exists():
        return None
    assert p.stat().st_uid == 0 and p.stat().st_nlink == 1 and p.is_file()
    b = p.read_bytes()
    if p.suffix == '.py':
        compile(b, p.name, 'exec')
    if p.name in ('frontend21', 'go-ui53'):
        assert b[:6] == b'\x7fELF\x02\x01' and b[18:20] == b'\xb7\0'
    return b


def snapshot():
    return {p.name: sha(read(p)) for p in files}


def store(p, items):
    v.atomic(p, json.dumps(items, sort_keys=True).encode(), 0o600)


def archive():
    assert not any(p.exists() for p in (backup, state, intent))
    v.secure(here)
    old = snapshot()
    assert old['attachments57.py'] == '-' and list(old.values()).count('-') == 1
    with zipfile.ZipFile(backup, 'x', zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        modes = {}
        for p in files:
            modes[p.name] = p.stat().st_mode & 0o777 if p.exists() else 0o644
            if p.exists():
                z.writestr(p.name, read(p))
        z.writestr('manifest.json', json.dumps((old, modes, [str(p) for p in files])))
    assert snapshot() == old
    with zipfile.ZipFile(backup) as z:
        assert z.testzip() is None
    store(state, old)
    print('Backup', sha(read(backup)))


def write(p, b, mode):
    if b is None:
        assert p.name == 'attachments57.py'
        if p.exists():
            previous.remove(p)
    else:
        v.atomic(p, b, mode)


def apply(cmd):
    with zipfile.ZipFile(backup) as z:
        old, modes, paths = json.loads(z.read('manifest.json'))
        assert paths == [str(p) for p in files]
        for p in files:
            if old[p.name] != '-':
                assert sha(z.read(p.name)) == old[p.name]
        prev = json.loads(read(state))
        initial = {p.name: read(p) for p in files}
        before = {k: sha(b) for k, b in initial.items()}
        restoring = cmd == 'restore'
        if restoring:
            planned = json.loads(read(intent)) if intent.exists() else prev
            assert all(before[k] in (prev[k], old[k], planned[k]) for k in before)
        else:
            assert before == prev and not intent.exists()
        if cmd == 'verify':
            assert v.system('is-active', 'pineadesk.service') == 'active'
            print(
                'Verified',
                len(before),
                'files, changed',
                sum(before[k] != old[k] for k in before),
                v.BOARD.read_text().strip(),
            )
            return
        staged = {
            p.name: (
                (z.read(p.name) if old[p.name] != '-' else None)
                if restoring
                else read(here / p.name)
            )
            for p in files
        }
        if not restoring:
            assert all(staged.values())
            assert sha(staged['go-ui53']).encode() in staged['session.py']
        target = {k: sha(b) for k, b in staged.items()}
        changes = [p for p in files if before[p.name] != target[p.name]]
        if before == target and not intent.exists():
            return
        token = previous.ready(
            restoring, {before['frontend21'], prev['frontend21'], old['frontend21']}
        )
        home = str(token[0]) + ' home'
        if not restoring:
            store(intent, target)
        touched = []
        try:
            for p in changes:
                previous.quiet(home)
                assert sha(read(p)) == before[p.name]
                touched.append(p)
                write(p, staged[p.name], modes[p.name])
            assert snapshot() == target
            previous.quiet(home)
            if r.FRONT in changes or restoring:
                r.restart(token)
            assert v.system('is-active', 'pineadesk.service') == 'active'
            assert snapshot() == target
            store(state, target)
            if intent.exists():
                previous.remove(intent)
        except BaseException:
            if not restoring and json.loads(read(state)) == prev:
                for p in reversed(touched):
                    assert sha(read(p)) in (target[p.name], before[p.name])
                    write(p, initial[p.name], modes[p.name])
                assert snapshot() == before
                if r.FRONT in touched:
                    r.restart(token)
                previous.remove(intent)
            raise
        print('Applied', cmd, len(changes))


if __name__ == '__main__':
    assert __debug__ and os.geteuid() == 0
    os.umask(0o077)
    with open(here / 'release.lock', 'a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cmd = sys.argv[1]
        if cmd == 'backup':
            archive()
        elif cmd in ('install', 'restore', 'verify'):
            apply(cmd)
        else:
            raise SystemExit('backup, install, restore, verify')
