"""Compile public desktop assets and verify the flat device layouts."""

import argparse
import ast
from pathlib import Path
import re
import tomllib
import wave

ROOT = Path(__file__).resolve().parents[2]


def local(name):
    path = ROOT / name
    if Path(name).is_absolute() or path.resolve() != path or not path.is_relative_to(ROOT):
        raise ValueError("Not a repository path")
    return path


def read(name):
    return tomllib.loads(local(name).read_text("utf8"))


def palette(item):
    path = local(item["output"])
    table = read(item["path"])["colors"]
    if (
        len(table) != item["rows"]
        or any(len(row) != item["cols"] for row in table)
        or any(not re.fullmatch("#[0-9A-F]{6}", c) for row in table for c in row)
    ):
        raise ValueError("Invalid color table: " + item["path"])
    src = path.read_bytes()
    (node,) = [
        n.value
        for n in ast.parse(src).body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == item["variable"]
    ]
    colors = tuple(map(tuple, table))
    if ast.literal_eval(node) == colors:
        return path, src
    lines = src.splitlines(keepends=True)
    compiled = "(\n" + "".join("    " + repr(row) + ",\n" for row in colors) + ")"
    return path, (
        b"".join(lines[: node.lineno - 1])
        + lines[node.lineno - 1][: node.col_offset]
        + compiled.encode()
        + lines[node.end_lineno - 1][node.end_col_offset :]
        + b"".join(lines[node.end_lineno :])
    )


def build(check):
    manifest = read("assets/manifest.toml")
    if manifest["schema"] != 1:
        raise ValueError("Unsupported asset schema")
    outputs = [
        (local(path), local(row["path"]).read_bytes())
        for row in manifest["source"]
        for path in row["outputs"]
    ]
    outputs.extend(palette(item) for item in manifest["palette"])
    if len(dict(outputs)) != len(outputs):
        raise ValueError("Duplicate asset output")
    for dest, data in outputs:
        if not dest.exists() or dest.read_bytes() != data:
            if check:
                raise ValueError(f"Stale asset: {dest.relative_to(ROOT)}")
            dest.write_bytes(data)
    print("Public asset bindings verified:", len(outputs))


def private_audio():
    spec = read("assets/sounds/voice.toml")
    path = local(spec["path"])
    if path.exists():
        with wave.open(str(path)) as voice:
            if (voice.getnchannels(), voice.getsampwidth(), voice.getframerate()) != (
                spec["channels"],
                spec["sample_width"],
                spec["sample_rate"],
            ) or not voice.getnframes():
                raise ValueError("Incompatible local reference voice")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail on drift, write nothing")
    parser.add_argument("--local-audio", action="store_true", help="Check local WAV header only")
    args = parser.parse_args()
    build(args.check)
    if args.local_audio:
        private_audio()
