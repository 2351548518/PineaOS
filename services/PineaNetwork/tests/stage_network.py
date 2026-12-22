"""Board-only rollback rehearsal. No service operations, sensor access or live file writes."""

import os, sys, tempfile
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import release_network_idle as release


def run():
    assert __debug__ and os.geteuid() == 0
    # Read only the approved application binaries and modules into the fixture.
    original = release.snapshot("apps")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp)
        locations = {p: folder / p.relative_to("/") for p in original}
        targets = {locations[p]: name for p, name in release.FILES.items()}
        for p, data in original.items():
            dest = locations[p]
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            dest.chmod(release.mode(p))

        def valid(plan, forward):
            assert (
                release.hashes(release.snapshot("apps")) == plan["after" if forward else "before"]
            )

        def safe_write(p, *args, **kwargs):
            assert folder in p.resolve().parents
            return atomic(p, *args, **kwargs)

        def healthy(hash):
            assert release.v.sha(release.v.LIVE.read_bytes()) == hash

        atomic = release.v.atomic
        with (
            patch.multiple(
                release,
                FILES=targets,
                ARCHIVE=folder / "backup.zip",
                PIN=folder / "backup.sha256",
                verify=valid,
            ),
            patch.multiple(
                release.r,
                A=locations[release.r.A / "go-ui53"].parent,
                D=locations[release.r.D / "session.py"].parent,
                FRONT=locations[release.r.FRONT],
                restart=lambda token: None,
            ),
            patch.multiple(
                release.v,
                LIVE=locations[release.v.LIVE],
                healthy=healthy,
                restart=healthy,
                atomic=safe_write,
                system=lambda *args: None,
                idle=lambda: "1 home",
            ),
            patch.multiple(release.old, ready=lambda *args: (1, 0), quiet=lambda home: None),
        ):
            release.backup("apps")
            plan, _ = release.info()
            release.switch(False)
            valid(plan, True)
            release.switch(True)
            valid(plan, False)
            # Simulate interruption after the first rename.
            p = next(iter(targets))
            data = release.staged("apps")[p]
            safe_write(p, data, release.mode(p))
            release.switch(True)
            valid(plan, False)
            safe_write(p, b"unrelated", release.mode(p))
            try:
                release.switch(True)
            except AssertionError:
                pass
            else:
                raise AssertionError("unrelated edit not detected")
            assert p.read_bytes() == b"unrelated"
    assert original == release.snapshot("apps")
    print("rehearsal passed: install, restore, interrupted rename, unrelated edit refused")


if __name__ == "__main__":
    run()
