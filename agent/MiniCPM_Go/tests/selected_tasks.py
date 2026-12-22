"""Compare selected values and counts. One pass, two orders plus a control pair."""

from pairs import Pair
from business import audit, peek, root, VQA, OCR, ART, TTS, TITLES, MODES
import re


def current(a, b):
    return Pair(
        f"先打开{TITLES[a]}，再打开{TITLES[b]}。两边都进入选择模式，"
        "核对当前选中项的名称后退回该应用主页，保留原选择。回到对话，"
        "按访问顺序只答两个选中项的原文，用顿号分隔。",
        (a, b),
        "current",
    )


CASES = (current(OCR, VQA), current(VQA, OCR), current(ART, TTS))


def grade(index, answer, trace, steps, foreground, question):
    c = CASES[index - 1]
    visits = audit(c, trace, steps, foreground, question)
    assert tuple(v[0][1]["app"] for v in visits) == c.apps, "wrong-route-or-repeat"
    expected = []
    for v in visits:
        labels = peek(v)
        mode = root(v[0][1])
        assert mode in labels and len(labels) == len(MODES[v[0][1]["app"]]), "missing-selected"
        expected.append(mode)
    assert re.sub(r"\s+", "", answer).replace("，", "、").rstrip("。") == re.sub(
        r"\s+", "", "、".join(expected)
    ), "answer-mismatch"
