"""One predeclared reverse-order contrast for each missed pair in D."""

from pairs import Pair, modes, sensors
import pairs
import business as menu

CASES = (
    modes(menu.VQA, menu.OCR),
    Pair(
        "先去触控板，只点速度按钮，循环切换直到第一次恢复原档。接着打开系统设置进入声音页，"
        "读出标题后退回设置主页。做完回到对话，依次只答最终速度档位、声音页标题，用顿号分隔。",
        ("mouse", menu.S),
        "speed",
    ),
    sensors("yoloworld", "yolo11_seg", "YOLO-World", "实例分割", False),
)


def grade(index, answer, trace, steps, foreground, question):
    return pairs.evaluate(CASES[index - 1], answer, trace, steps, foreground, question)
