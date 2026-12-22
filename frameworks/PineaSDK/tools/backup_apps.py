"""Verified snapshot of application files. Does not read personal MAP keys or shared media."""

import os, sys, json, tarfile, hashlib
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DEST = (
    Path(os.environ.get("PINEA_BACKUP_ROOT") or BASE.parents[2] / "_backups").resolve()
    / "pre-rust-016"
)
NAME = "pineacam-apps-1.1.12.tar.gz"
REMOTE = r"""
import os,tempfile,subprocess,hashlib,json
from pathlib import Path
os.umask(0o077)
folder=Path(tempfile.mkdtemp(prefix='pineacam-snapshot-',dir='/root'))
src=['maixapp/apps']+['maixapp/modelbest/'+a for a in ('boot.py','current','previous','releases','updater')]
os.chdir('/')
files={}
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def index(p):
    if p.is_symlink():files[str(p)]='link:'+os.readlink(p)
    elif p.is_dir():
        files[str(p)]='dir'
        for f in p.iterdir():index(f)
    elif p.is_file():files[str(p)]=digest(p)
    else:raise RuntimeError("Special file in app directories")
for s in src:index(Path(s))
archive=folder/'apps.tar.gz'
with archive.open('xb') as out:
    env=os.environ.copy()
    env['GZIP']='-1'
    subprocess.run(['nice','-n','12','tar','--numeric-owner','--xattrs','--acls','--hard-dereference','-czf','-',*src],stdout=out,check=True,env=env)
data=dict(root=str(folder),sha256=digest(archive),length=archive.stat().st_size,files=files)
(folder/'manifest.json').write_text(json.dumps(data,sort_keys=True))
print(str(folder))
"""


def digest(f):
    h = hashlib.sha256()
    for chunk in iter(lambda: f.read(1048576), b""):
        h.update(chunk)
    return h.hexdigest()


def verify(archive, manifest):
    data = json.loads(manifest.read_bytes())
    with archive.open('rb') as f:
        if digest(f) != data['sha256'] or archive.stat().st_size != data['length']:
            raise ValueError('Archive mismatch')
    actual = {}
    with tarfile.open(archive, 'r|gz') as ar:
        for m in ar:
            if m.name in actual or not m.name.startswith('maixapp/') or '..' in m.name.split('/'):
                raise ValueError('Invalid path')
            if m.isfile():
                actual[m.name] = digest(ar.extractfile(m))
            elif m.issym():
                actual[m.name] = 'link:' + m.linkname
            elif m.isdir():
                actual[m.name] = 'dir'
            else:
                raise ValueError('Unexpected entry')
    if actual != data['files']:
        raise ValueError("Entry mismatch, do not deploy")
    apps = [
        k
        for k, v in actual.items()
        if v == 'dir' and k.startswith('maixapp/apps/') and k.count('/') == 2
    ]
    if len(apps) < 53:
        raise ValueError("Incomplete")
    print(
        "Verified",
        len(actual),
        "entries",
        len(apps),
        "app directories",
        data['length'],
        "bytes SHA256",
        data['sha256'],
        flush=True,
    )
    return data


def take(tr):
    import paramiko, re

    DEST.mkdir(mode=0o700, parents=True, exist_ok=True)
    archive = DEST / NAME
    manifest = DEST / 'manifest.json'
    if archive.is_file():
        return verify(archive, manifest)
    if manifest.exists():
        remote = json.loads(manifest.read_bytes())['root']
        if not re.fullmatch('/root/pineacam-snapshot-[a-z0-9_]+', remote):
            raise ValueError('Unexpected temporary directory')
    else:
        with tr.open_session() as c:
            c.settimeout(300)
            c.exec_command("python3 -I -B -")
            c.sendall(REMOTE.encode())
            c.shutdown_write()
            remote = c.makefile().read().decode().strip()
            if c.recv_exit_status() or not re.fullmatch(
                '/root/pineacam-snapshot-[a-z0-9_]+', remote
            ):
                raise RuntimeError("Board snapshot failed")
    partial = archive.with_suffix('.part')
    with paramiko.SFTPClient.from_transport(tr) as s:
        s.get_channel().settimeout(140)
        s.get(remote + '/manifest.json', str(manifest))
        print("Transferring", json.loads(manifest.read_bytes())["length"], flush=True)
        s.get(remote + '/apps.tar.gz', str(partial))
        data = verify(partial, manifest)
        partial.replace(archive)
        (DEST / 'sha256.txt').write_text(data['sha256'] + '  ' + NAME + '\n', encoding='ascii')
        s.remove(remote + '/apps.tar.gz')
        s.remove(remote + '/manifest.json')
        s.rmdir(remote)
    return data


if __name__ == '__main__':
    if sys.argv[1:] == ['--verify']:
        verify(DEST / NAME, DEST / 'manifest.json')
    elif sys.argv[1:] == ['--take']:
        sys.path.insert(0, str(BASE.parents[1] / 'agent/MiniCPM_Go' / 'tools'))
        import board

        with board.connect() as tr:
            take(tr)
    else:
        raise SystemExit('--take or --verify')
