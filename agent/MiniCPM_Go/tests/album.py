"""Only sort the device gallery. Public controls only, no photo contents."""

from public_selectors import pages, require
from follow import Trial
import re

CASES = (
    Trial(
        "打开相册，实际点击最新优先切到最早优先，再点击最早优先恢复最新优先。只操作右上角。按先后只答两次点击后出现的文字，用顿号隔开。",
        ("photos",),
        "sort",
    ),
    Trial(
        "先去相册，切换排序再还原。然后打开文件共享，把目录切到全部录像，随后恢复交换目录。"
        "只操作这两组选项。按先后只答还原后的排序名和选中的目录名，用顿号隔开。",
        ("photos", "http_file_browser"),
        "both",
    ),
)


def grade(index, answer, trace, steps, foreground, question):
    c = CASES[index - 1]
    rows = pages(trace, steps, foreground, c.apps)
    album = [p for op, _, p in rows[0] if op != "read_screen"]
    require(
        all(p["title"] == "相册" and set(p["buttons"]) == {p.get("sort")} for p in album),
        "album-surface",
    )
    require([p["sort"] for p in album] == ["最新优先", "最早优先", "最新优先"], "album-restore")
    expected = "最早优先、最新优先"
    if c.kind == "both":
        require(
            [p["selected"] for op, _, p in rows[1] if op != "read_screen"]
            == [["交换目录"], ["全部录像"], ["交换目录"]],
            "share-restore",
        )
        expected = "最新优先、交换目录"
    require(
        re.sub(r"\s+", "", answer).replace("，", "、").rstrip("。") == expected, "answer-mismatch"
    )
