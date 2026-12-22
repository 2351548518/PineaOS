"""Reproducible PC-only compatibility probes for the pinned dsh-Go checkout.

Market catalogues and two third-party tarballs are data only. Never load them
as code. Only the reviewed MIT examples below can enter a Node process.
"""

import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]
import node_pack as pack
import node_plugins as n

PINS = {
    "weather": "1627c10c5757db9725fb54526f25bd22aaca3e7608ba04d73e74526e6695d295",
    "readaloud": "514eb2858237bbe822dcbed90123b54b62cfa39c20f518c7bca040c91aae6361",
    "overlay": "580a6b3990639b6954e43b34800b2dc8fb47f27a02d6d91ba2efdb8119052965",
}


def market(repo):
    rows = {}
    for p in sorted((repo / "market/plugins").glob("*.json")):
        r = json.loads(p.read_text("utf8"))
        rows[r["name"]] = r
    print("Metadata only", len(rows), dict(Counter(r["category"] for r in rows.values())))
    for p in sorted((repo / "market/test/fixtures").glob("*.tgz")):
        reference = json.loads(p.with_suffix(".json").read_text("utf8"))
        digest = "sha512-" + base64.b64encode(hashlib.sha512(p.read_bytes()).digest()).decode()
        if digest != reference["integrity"]:
            raise ValueError("Archive fixture changed")
        with tarfile.open(p, "r:gz") as t:
            m = t.getmember("package/package.json")
            if not m.isfile() or m.size > 131072:
                raise ValueError("Unexpected package manifest")
            pkg = json.load(t.extractfile(m))
        print(
            "Manifest only",
            pkg["name"],
            pkg["version"],
            "catalog",
            rows[pkg["name"]]["version"],
            pkg["dsh"]["client"]["platform"],
            "native",
            bool(pkg.get("dshGo")),
            "dependencies",
            list(pkg.get("dependencies", {})),
        )


def probe(key, req):
    folder = pack.DEFAULT / "examples/plugins" / ("dsh-go-example-" + key)
    files = {
        name: f.read_text("utf8")
        for name, f in pack.files(folder)
        if name in ("LICENSE", "package.json") or name.startswith("lib/")
    }
    spec = n.decode(n.encode(dict(format=n.FORM, files=files)))
    if n.ident(spec) != PINS[key]:
        raise ValueError("Review upstream example before running it")
    prefix = "globalThis.fetch=()=>{throw Error('network disabled')};"
    if key == "weather":
        prefix = """
        globalThis.fetch = async url => {
          const h = new URL(url).hostname;
          if(h === 'geocoding-api.open-meteo.com')return {ok:true,json:async()=>({results:[{name:'demo',latitude:1,longitude:2}]})}
          if(h === 'api.open-meteo.com')return {ok:true,json:async()=>({daily:{time:['2026-01-02'],temperature_2m_max:[22],temperature_2m_min:[15],weather_code:[2],precipitation_probability_max:[10]}})}
          throw Error('network disabled')
        };
        """
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        n.stage(root, spec, req)
        proc = subprocess.run(
            [
                shutil.which("node"),
                "--permission",
                "--allow-fs-read=" + str(root),
                "--no-addons",
                "--no-warnings",
                "--input-type=module",
                "-e",
                prefix + "await import('./node_host.mjs')",
            ],
            check=True,
            capture_output=True,
            cwd=root,
            timeout=8,
        )
    return n.parse(proc.stdout.decode())


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Checks require assertions")
    market(pack.DEFAULT)
    res = probe(
        "weather", dict(kind="tool", id="weather_forecast", text='{"city":"demo","days":1}')
    )
    assert res["result"]["days"][0]["high"] == 22 and res["card"]["dsh-go/view"]
    print("Weather - offline fake response, validated tool and card")
    res = probe("readaloud", dict(kind="message.actions", id="read", text="local fixture"))
    assert res.get("error") == "unsupported", res
    print("Readaloud - missing media rejected before invoking hardware")
    assert probe("overlay", dict(kind="list"))["menu"] == []
    print("Web overlay - no native actions. No web code loaded")
