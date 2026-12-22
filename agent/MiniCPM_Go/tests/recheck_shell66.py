"""Re-run the locked generalization set in a separate, post-analysis batch."""
from pathlib import Path
import hashlib
import os
import sys

HERE = Path(__file__).resolve().parent
PIN = "58b801a283a25e65c78993135daa580888c249c078ba958096ea64c7d4e49470"


def main():
    if not (__debug__ and sys.flags.isolated and sys.flags.dont_write_bytecode and
            sys.platform=="linux" and os.getuid()==0 and
            sys.argv[1:] in (["--paid","--batch","b"], ["--paid","--batch","c"])):
        raise SystemExit("board-only")
    assert hashlib.sha256((HERE/"generalize66.py").read_bytes()).hexdigest() == PIN
    sys.path.insert(0,str(HERE))
    import generalize66 as suite
    import fcntl
    import json
    os.umask(0o077)
    batch=sys.argv[-1]
    root=HERE.parent/"generalize66"
    folder=root/batch
    for p in (root,folder):
        p.mkdir(mode=0o700,exist_ok=True)
        assert not p.is_symlink() and p.stat().st_uid==0 and p.stat().st_mode & 0o077 == 0
    with (root/"lock").open("a") as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        suite.paid(folder,batch)
        rows=suite.results(folder,batch)
        assert len(rows)==len(suite.CASES)
        passed=sum(row["outcome"]=="ok" for row in rows)
        print(json.dumps(dict(batch=batch,passed=passed,attempted=len(rows),
            posts_known=sum(row.get("posts",0) for row in rows),
            outcomes=[row["outcome"] for row in rows])))
        return int(passed!=len(rows))


if __name__=="__main__":
    sys.exit(main())
