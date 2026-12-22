"""Validate and export ONE data-only skill, with a board-side import rehearsal."""

import argparse
import io
from pathlib import Path
import tempfile
import zipfile

from layout import activate

activate()
import skill_packages as packages
import agent_context as context


def pack(folder, destination):
    folder = Path(folder).absolute()
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("需要一个实际技能目录")
    name = packages._name(folder.name)
    if name in context.agent_skills.BUILTINS:
        raise ValueError("此名称由内置技能保留，请为自定义技能使用新名称")
    data = {}
    for src in folder.rglob("*"):
        rel = src.relative_to(folder).as_posix()
        stat = src.lstat()
        if src.is_symlink() or getattr(stat, "st_file_attributes", 0) & 1024:
            raise ValueError("不支持链接")
        if src.is_dir():
            if not packages._ref(rel + "/index.md"):
                raise ValueError("只允许 references/ 子目录")
            continue
        if rel != "SKILL.md" and not packages._ref(rel):
            raise ValueError("仅支持 SKILL.md 和 references/ 中的文本，请移除 " + rel)
        data[rel] = packages._read(folder, rel)
        if len(data) > 25 or sum(map(len, data.values())) > 512 * 1024:
            raise ValueError("技能包过大")
    if "SKILL.md" not in data:
        raise ValueError("缺少 SKILL.md")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in sorted(data):
            z.writestr(name + "/" + rel, data[rel])
    raw = buffer.getvalue()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        packages.import_zip(root, "1", raw)
        verdict = context.agent_skills.local_command(root, "1", "启用技能 " + name, ui=root)
        if not verdict.startswith("已启用"):
            raise ValueError(verdict)
        doc = packages.load(root, "1", name)
        if len(doc["references"]) != len(data) - 1:
            raise ValueError("引用文件未全部通过校验")
        for ref in doc["references"]:
            packages.read_reference(root, "1", name, ref)
    out = Path(destination)
    if out.suffix.lower() != ".zip" or out.resolve().is_relative_to(folder.resolve()):
        raise ValueError("请在技能目录之外指定 .zip 文件")
    out.parent.mkdir(exist_ok=True, parents=True)
    with out.open("xb") as fp:
        fp.write(raw)
    return len(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("zip", type=Path)
    args = parser.parse_args()
    try:
        print("导出并验证", pack(args.folder, args.zip), "个文件", args.zip)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
