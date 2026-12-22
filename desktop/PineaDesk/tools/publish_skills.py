"""Package the exact same version of the skill documents for UI and worker."""

import os, sys, json, re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_foreground_chain as prior
from publish_foreground_chain import CHANGES, release, SDK, base, digest, healthy, SERVICE, pair

WORK = release.SRC / "qa47"
release.TAG = "skills47-"
release.service.SRC = WORK
release.STAGE = WORK / "native"
release.PROJECTS = WORK
for dst, src in list(CHANGES.items()):
    if src.is_relative_to(prior.WORK):
        CHANGES[dst] = WORK / src.relative_to(prior.WORK)
names = ("board-status/readings", "workspace/files", "screen/navigation")
bundles = [
    SERVICE / "skills" / name / rel
    for spec in names
    for name, ref in (spec.split("/"),)
    for rel in ("SKILL.md", "references/" + ref + ".md")
]
release.EXTRA += tuple(bundles)
for dst in bundles:
    CHANGES[dst] = WORK / "mgo" / dst.relative_to(SERVICE)


def slot(f):
    if f in bundles:
        return "-".join(f.relative_to(SERVICE).parts)
    return prior.slot(f)


release.slot = slot


def check(install):
    base.prior.board()
    pins = json.loads(release.secure(Path(__file__).with_name("pins_skills.json")).read_bytes())
    baseline = json.loads(
        release.secure(Path(__file__).with_name("pins_foreground_chain.json")).read_bytes()
    )["new"]
    old, new = pins["old"], pins["new"]
    assert old == {**baseline, **{slot(f): None for f in bundles}}
    assert not any(f.is_symlink() for f in CHANGES)
    current = {slot(f): digest(release.secure(f)) if f.exists() else None for f in CHANGES}
    staged = {slot(f): digest(release.secure(src)) for f, src in CHANGES.items()}
    assert len(current) == len(CHANGES) and current in ([old] if install else [old, new])
    assert new == staged, sorted(k for k in new if staged.get(k) != new[k])
    assert (
        digest(release.secure(SERVICE / "minicpm-go"))
        == "4eba1cf4d785d2c38a138598589ee40f314974e57e840d15439b8b25feb81de2"
    )
    for name in release.service.FILES:
        p = release.APP / name
        assert digest(release.secure(WORK / "app" / name)) == digest(CHANGES.get(p, p))
    target, draft = release.preflight()
    assert target == SDK and draft == CHANGES[SDK / release.RUNTIME]
    release.secure(SERVICE)
    for path in sorted(
        {p for f in bundles for p in f.parents if p.is_relative_to(SERVICE) and p != SERVICE}
    ):
        assert not path.is_symlink()
        if install and not path.exists():
            path.mkdir(mode=0o755)
        if path.exists():
            release.secure(path)
    print(
        "Verified release",
        len(new),
        "delta",
        sorted(k for k in new if current[k] != new[k]),
        flush=True,
    )
    return current


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    args = sys.argv[1:]
    if args == ["--check"]:
        check(False)
    elif args == ["--idle-install"]:
        before = check(True)
        release.healthy = healthy
        release.replace(SDK, SDK, CHANGES, CHANGES, before, True)
    elif len(args) == 2 and args[0] in ("--check-restore", "--idle-restore"):
        base.prior.board()
        assert re.fullmatch(r"skills47-[a-z0-9_]{8}", args[1])
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
