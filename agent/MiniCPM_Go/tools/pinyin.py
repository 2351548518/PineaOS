"""Build a compact single-character keypad index using Windows' ICU. No network."""

import ctypes as c
from collections import defaultdict
import re
import unicodedata
from pathlib import Path


def convert():
    lib = c.CDLL("icu.dll")
    i = c.c_int32
    status = i(0)
    lib.utrans_openU.restype = c.c_void_p
    lib.utrans_openU.argtypes = [c.c_wchar_p, i, i, c.c_wchar_p, i, c.c_void_p, c.POINTER(i)]
    transform = lib.utrans_openU("Han-Latin", -1, 0, None, 0, None, c.byref(status))
    if not transform or status.value > 0:
        raise RuntimeError(status.value)
    lib.utrans_transUChars.argtypes = [
        c.c_void_p,
        c.c_wchar_p,
        c.POINTER(i),
        i,
        i,
        c.POINTER(i),
        c.POINTER(i),
    ]
    table = defaultdict(list)
    priority = "的了是我你他她它有在就和这都一上也很好到说去会想要看帮写请做发给加打开关下新建项目文件记笔测试状态查询分析任务应用时间内存储松果开发板运行相机拍照片识别文字代码工作区语音助手回答什么多少为今天明后提醒分钟清单电阻"
    charset = bytes(
        b for high in range(176, 248) for low in range(161, 255) for b in (high, low)
    ).decode("gb2312", "ignore")
    for char in dict.fromkeys(priority + charset):
        buf = c.create_unicode_buffer(char, 32)
        n = i(1)
        end = i(1)
        lib.utrans_transUChars(transform, buf, c.byref(n), 32, 0, c.byref(end), c.byref(status))
        pinyin = (
            unicodedata.normalize("NFD", buf.value.lower())
            .replace("u\u0308", "v")
            .encode("ascii", "ignore")
            .decode()
        )
        if re.fullmatch("[a-z]+", pinyin):
            table[pinyin].append(char)
    lib.utrans_close(c.c_void_p(transform))
    assert "我" in table["wo"] and "板" in table["ban"]
    from layout import source_path

    dest = source_path(Path(__file__).resolve().parents[1], "app/pinyin.txt")
    for key, letter in (("tiao", "调"), ("chang", "长")):
        if letter not in table[key]:
            table[key].append(letter)
    dest.write_text(
        "".join(k + " " + "".join(v) + "\n" for k, v in sorted(table.items())), encoding="utf8"
    )
    print(len(table), "syllables", sum(map(len, table.values())), "characters")


if __name__ == "__main__":
    convert()
