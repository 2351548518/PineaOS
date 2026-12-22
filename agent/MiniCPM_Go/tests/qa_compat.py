"""Offline regression for three local corpora. Print counts, never skill contents.

Run with python -B tools/layout.py run tests/qa_compat.py
"""

from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import agent_context as api
import skill_packages as packages

REFERENCE = Path(__file__).resolve().parents[4] / "reference"
CORPORA = (
    ("dsh-Go assets", REFERENCE / "dsh-Go/app/assets", "skills"),
    ("dsh-Go agents", REFERENCE / "dsh-Go", ".agents/skills"),
    ("DeepSeek Harness", REFERENCE / "deepseek-harness", ".agents/skills"),
)


def read_pages(sid, name):
    pieces = []
    offset = 0
    while True:
        page = api.model_tool(sid, "go_skill", dict(op="load", name=name, offset=offset))
        if page["name"] != name or page["offset"] != offset or not page["text"]:
            raise AssertionError("Invalid page")
        pieces.append(page["text"])
        if "next_offset" not in page:
            return "".join(pieces), len(pieces)
        offset += len(page["text"])
        if offset != page["next_offset"] or offset > 65536:
            raise AssertionError("Invalid next_offset")


def visible(sid):
    return {row["name"] for row in api.model_tool(sid, "go_skill", {"op": "list"})["skills"]}


def check(root, folder):
    if not (root / folder).is_dir():
        raise FileNotFoundError(root / folder)
    manifests = sorted((root / folder).glob("*/SKILL.md"))
    names = {item.parent.name for item in manifests}
    rows = [row for row in packages.discover(root, "1") if row["name"] in names]
    counts = Counter(
        disk=len(names),
        discovered=len(rows),
        loaded=0,
        enabled=0,
        blocked=0,
        manual_only=0,
        model_exact=0,
        pages=0,
        reference_files=0,
        references_read=0,
    )
    for item in manifests:
        counts["reference_files"] += sum(
            f.is_file() for f in (item.parent / "references").rglob("*")
        )
    for i in range(0, len(rows), 10):
        # Original repositories remain read-only. Only the private SQLite DB
        # and the separate model-visible snapshots go to this temporary root.
        with (
            TemporaryDirectory() as tmp,
            patch.object(api, "DATA", Path(tmp)),
            patch.object(api, "UI", root),
        ):
            sid = "1"
            batch = rows[i : i + 10]
            if visible(sid) & names:
                raise AssertionError("Unapproved skill was visible")
            expected = {}
            for row in batch:
                name = row["name"]
                package = packages.load(root, sid, name)
                counts["loaded"] += 1
                for ref in package["references"]:
                    packages.read_reference(root, sid, name, ref)
                    counts["references_read"] += 1
                response = api.local_command(sid, "启用技能 " + name)
                if not response or not response.startswith("已启用"):
                    counts["blocked"] += 1
                    continue
                counts["enabled"] += 1
                if package["user_invocable"]:
                    picked = api.slash(sid, "/" + name)
                    if not picked["text"]:
                        raise AssertionError("Empty manual skill")
                    counts["manual_loaded"] += 1
                if package["disable_model_invocation"]:
                    counts["manual_only"] += 1
                else:
                    expected[name] = package["text"]
            if visible(sid) & names != set(expected):
                raise AssertionError("Visibility mismatch")
            for row in batch:
                name = row["name"]
                if name not in expected:
                    try:
                        read_pages(sid, name)
                    except ValueError:
                        continue
                    raise AssertionError("Inactive or manual-only skill exposed")
                text, pages = read_pages(sid, name)
                if text != expected[name]:
                    raise AssertionError("Paging changed skill text")
                counts["model_exact"] += 1
                counts["pages"] += pages
    return counts


if __name__ == "__main__":
    results = {label: check(root, folder) for label, root, folder in CORPORA}
    total = Counter()
    for counts in results.values():
        total.update(counts)
    print(json.dumps({**results, "total": total}, indent=2))
