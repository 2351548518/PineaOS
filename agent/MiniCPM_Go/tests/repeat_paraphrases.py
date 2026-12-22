"""Frozen paraphrases of fresh68. Same ordered tasks, budgets and oracle.

Run python -IB tests/repeat_paraphrases.py for an offline contract check. This suite
measures wording sensitivity, not performance on unseen action sequences.
"""

from dataclasses import replace
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
for name, expected in (
    ("fresh_acceptance.py", "cb50fa1d0a665dcc55fce06e40530f4d454d6ee8a59e57bcfaaea88b92a1f8ea"),
    ("transfer_ui.py", "4993a9aa0190e4ca5d5b3dda222f4ea38dfd11b205f271c9aef1d2daa760bb88"),
):
    if hashlib.sha256((HERE / name).read_bytes()).hexdigest() != expected:
        raise RuntimeError("changed reference grader")

from fresh_acceptance import CASES as ORIGINAL, grade

PROMPTS = (
    "帮我比一比哪款应用的模式多。按文档识别、灵感画室的顺序进去，每款都打开选择模式，"
    "数清所有选项再退出菜单，当前选中的也计入，保留原来的选择。回到聊天只写模式更多的那款应用的名字。",
    "本地聊天现在用的什么模式？先在它的首页看一眼就好。接着打开桌面监视器，"
    "依次点切换设备和返回本机，看一下回到本机时的标题。回来只答模式名、返回后的页面标题，中间用顿号。",
    "请先问我想查第几项，等我回复后再打开本地视觉大模型，进入选择模式，"
    "查到对应名称就关掉列表，保持原选项。回到对话只告诉我这个名称。",
    "请打开桌面监视器，点一下切换设备。新页面的标题是什么？看清楚后点返回本机，"
    "回到对话只写刚才切换设备后看到的标题。",
    "去视觉问答里打开选择模式，从上往下读出第一个和第三个选项的名称。"
    "保留当前选择，退出列表。回到聊天只按这个顺序写两个名称，中间加顿号。",
)

if len(PROMPTS) != len(ORIGINAL):
    raise RuntimeError("changed case count")
CASES = tuple(replace(case, prompt=prompt) for case, prompt in zip(ORIGINAL, PROMPTS))


def self_test():
    from board_acceptance import select
    import fresh_acceptance

    assert grade is fresh_acceptance.grade
    assert len(set(PROMPTS)) == len(CASES) == 5
    assert not set(PROMPTS).intersection(c.prompt for c in ORIGINAL)
    current = select(sys.modules[__name__], None, None)
    baseline = select(fresh_acceptance, None, None)
    assert current[0] == baseline[0] and current[2] == baseline[2]
    for index, (a, b) in enumerate(zip(ORIGINAL, CASES), 1):
        assert replace(b, prompt=a.prompt) == a
        try:
            grade(index, "已完成", "", [], [], "")
        except AssertionError as exc:
            assert str(exc) == ("wrong-clarification" if a.question else "foreground-mismatch")
        else:
            raise AssertionError("empty trace accepted")
    print("PASS 5 distinct paraphrases, matching contracts, 5 empty receipts rejected")


if __name__ == "__main__":
    self_test()
