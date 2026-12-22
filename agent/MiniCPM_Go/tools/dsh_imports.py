"""Build navigable source and test references offline, without executing dsh-Go code."""

import csv
import posixpath
import re
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

project = Path(__file__).resolve().parents[1]
repo = project.parents[2] / "reference" / "dsh-Go"
output = project / "docs" / "dsh-source"
with (output / "inventory.tsv").open(encoding="utf-8-sig") as fh:
    data = {row["path"]: row for row in csv.DictReader(fh, delimiter="\t")}
packages = {}
for name in data:
    if name.endswith("/pubspec.yaml"):
        match = re.search(r"^name:\s+(\w+)", (repo / name).read_text("utf-8"), re.M)
        if match:
            packages[match[1]] = name.rsplit("/", 1)[0] + "/lib/"
sources = {}
jvm = {}
counts = defaultdict(Counter)
refs = defaultdict(set)
rx = {
    "dart": re.compile(r"""^\s*(?:import|export|part(?:\s+of)?)\s+['"]([^'"]+)['"]""", re.M),
    "js": re.compile(r"""(?:\bfrom\s*|\b(?:import|require)\s*\(?\s*)['"](\.[^'"\n]+)['"]"""),
    "jvm": re.compile(r"""^\s*import\s+([\w.]+)""", re.M),
    "c": re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.M),
    "python": re.compile(r"^\s*(?:from|import)\s+([\w.]+)", re.M),
}
languages = {
    ext: key
    for key, group in {
        "dart": "dart",
        "js": "js ts mjs tsx cjs jsx ets",
        "jvm": "java kt kts",
        "c": "c cpp cc hpp h mm",
        "python": "py",
    }.items()
    for ext in group.split()
}


def area(name):
    parts = name.split("/")
    k = 3 if name.startswith(("app/lib/", "app/test/", "runtime/bridge/")) else 2
    return "/".join(parts[: max(1, min(k, len(parts) - 1))])


for name, row in data.items():
    if row["category"] not in ("code", "generated", "test"):
        continue
    body = (repo / name).read_bytes()
    if sha256(body).hexdigest() != row["sha256"]:
        raise SystemExit("Rebuild inventory for changed file " + name)
    text = body.decode("utf-8-sig")
    language = languages.get(name.rsplit(".", 1)[-1])
    if language == "jvm":
        match = re.search(r"^package\s+([\w.]+)", text, re.M)
        if match:
            jvm[match[1] + "." + Path(name).stem] = name
    sources[name] = (language, text)
    counts[area(name)][row["category"]] += 1
    counts[area(name)]["lines"] += int(row["lines"])


def resolve(name, language, spec):
    if language == "jvm":
        while "." in spec:
            if spec in jvm:
                return jvm[spec]
            spec = spec.rsplit(".", 1)[0]
    elif spec.startswith("package:"):
        package, _, suffix = spec[8:].partition("/")
        return packages.get(package, "~") + suffix
    elif language == "python":
        return posixpath.join(posixpath.dirname(name), spec.replace(".", "/") + ".py")
    else:
        raw = posixpath.normpath(posixpath.join(posixpath.dirname(name), spec))
        for suffix in ("", ".js", ".mjs", ".ts", ".tsx", "/index.js", "/index.ts"):
            if raw + suffix in sources:
                return raw + suffix


edges = 0
regions = defaultdict(Counter)
with (output / "imports.tsv").open("w", encoding="utf-8-sig", newline="") as fh:
    writer = csv.writer(fh, delimiter="\t")
    writer.writerow(("from", "line", "to", "type"))
    for name, (language, text) in sources.items():
        if language not in rx:
            continue
        line, cursor = 1, 0
        for match in rx[language].finditer(text):
            dest = resolve(name, language, match[1])
            if dest not in sources or dest == name:
                continue
            line += text.count("\n", cursor, match.start(1))
            cursor = match.start(1)
            writer.writerow((name, line, dest, language))
            refs[dest].add(name)
            edges += 1
            if area(name) != area(dest):
                regions[area(name)][area(dest)] += 1
report = [
    "# dsh-Go 目录与引用关系",
    "",
    "对照 [文件索引](inventory.tsv) 和 [引用明细](imports.tsv)。每条明细可从第一列文件的第二列行号跳到第三列文件。目录链接指向电脑上的参考仓库。",
    "",
    f"本次复核 {len(sources):,} 个源码、测试与生成文件的内容摘要，识别 {edges:,} 处库内显式引用。按目录分组，行数含测试、生成文件和注释。依赖按引用处数列出前三项。",
    "",
    "只统计可在本库解析到文件的字面引用，含 Dart 的 part 和 export。Java/Kotlin 仅匹配已知同名文件，Python 仅检查同级路径。运行时注入、频道协议、补丁、平台隐式绑定和第三方包需另查。空白不代表没有依赖。引用也不等于函数调用。",
    "",
    "| 目录 | 源码 | 测试 | 生成 | 行数 | 主要引用目录 |",
    "|---|---:|---:|---:|---:|---|",
]
for module, count in sorted(counts.items()):
    uses = "、".join(f"{target} ({n})" for target, n in regions[module].most_common(3))
    report.append(
        f"| [{module}](../../../../../reference/dsh-Go/{module}) | {count['code']} | {count['test']} | {count['generated']} | {count['lines']} | {uses} |"
    )
report += [
    "",
    "## 被不同文件直接引用较多的接口",
    "",
    "| 路径 | 引用它的文件 | 其中为测试 |",
    "|---|---:|---:|",
]
for dest in sorted(refs, key=lambda k: -len(refs[k]))[:40]:
    n = sum(data[p]["category"] == "test" for p in refs[dest])
    report.append(f"| [{dest}](../../../../../reference/dsh-Go/{dest}) | {len(refs[dest])} | {n} |")
(output / "areas.md").write_text("\n".join(report) + "\n", "utf-8")
print("files", len(sources), "references", edges, "groups", len(counts))
