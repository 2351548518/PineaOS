"""Parse a complete, explicit foreground request into bounded local actions.

No free-form model plan, filenames, paths, coordinates, or shell snippets cross
the UI handoff. A failed parse never returns a valid prefix.
"""

import json
import re
import unicodedata


_LABELS = {
    "camera": "打开相机",
    "snap": "拍照并保存 1 张",
    "photos": "打开相册",
    "read": "读取当前页面状态",
    "view": "只看本次照片",
    "settings": "打开设置",
    "home": "回到桌面",
    "pet": "碰一下宠物",
}
_LEVEL = re.compile(r"brightness:(?:[1-9][0-9]|100)")


def validate_sequence(steps):
    if type(steps) is not list or not 2 <= len(steps) <= 8:
        raise ValueError("连续操作需要 2～8 步")
    before = ""
    shot = album = False
    for i, step in enumerate(steps):
        if type(step) is not str or len(step) > 14:
            raise ValueError("操作格式无效")
        level = _LEVEL.fullmatch(step)
        if step not in _LABELS and not level:
            raise ValueError("不支持这项操作")
        if step == before:
            raise ValueError("重复的操作")
        if step == "snap":
            if before != "camera" or shot:
                raise ValueError("每次只能用相机拍一张")
            shot = True
        if step == "photos":
            if album or not shot or steps[i + 1 : i + 2] != ["view"]:
                raise ValueError("相册只可查看本次新拍的照片")
            album = True
        if step == "view" and before != "photos":
            raise ValueError("请先进入相册")
        if step == "read" and before not in ("settings", "camera", "home"):
            raise ValueError("只能读取刚进入的设置、相机预览或桌面状态")
        if level and before != "settings":
            raise ValueError("请先进入设置")
        if step == "pet" and before != "home":
            raise ValueError("请先回到桌面")
        before = step
    return steps[:]


def describe_sequence(steps):
    return " → ".join(_LABELS.get(s) or ("亮度 " + s[11:] + "%") for s in validate_sequence(steps))


def verify_plan(steps, proposal):
    """A model proposal can veto a mismatch, never add authority to the utterance."""
    expected = validate_sequence(steps)
    if type(proposal) is str:
        if not 1 <= len(proposal) <= 256:
            raise ValueError("动作建议长度无效")
        text = proposal.strip()
        if text.startswith("["):
            try:
                proposal = json.loads(text)
            except ValueError:
                raise ValueError("动作建议格式无效") from None
        else:
            proposal = [part.strip() for part in text.split(",")]
    if isinstance(proposal, list):
        aliases = {"open " + name: name for name in ("camera", "settings", "photos")}
        aliases.update(
            {
                "go home": "home",
                "tap pet": "pet",
                "view photo": "view",
                "take photo": "snap",
                "read screen": "read",
            }
        )
        proposal = [
            (
                s.removeprefix("settings ")
                if s.startswith("settings brightness:")
                else aliases.get(s, s)
            )
            if type(s) is str
            else s
            for s in proposal
        ]
    if validate_sequence(proposal) != expected:
        raise ValueError("动作建议与用户原话不符，整组未执行")
    return expected


_OPEN = r"(?:打开|开启|启动|进入|切换到|切到|点开|前往|去|到|开)(?:一下|下)?"
_CAMERA = r"(?:照相机|摄像机|摄像头|相机)"
_PHOTOS = r"(?:相册|图库|相簿)"
_SETTINGS = r"(?:(?:系统|手机|板子|设备)的?)?设置(?:页面|界面)?"
_LIGHT = r"(?:显示屏|显示|屏幕|屏幕显示|背光)?(?:的)?亮度"
_READ = r"(?:查看|读取|查询|看一看|看看|看)(?:一下|下)?(?:(?:当前|现在)的?)?"
_CHANGE = r"(?:调节|调整|设置|调|设定|改|设)(?:一下|下)?"
_NUMBER = r"(?:百分之)?(?:[0-9]{1,3}|一百|[一二三四五六七八九]?十[一二三四五六七八九]?)(?:%)?"
_LIGHT_CMD = re.compile(
    r"(?:把|将)?(?:(?P<prefix>"
    + _CHANGE
    + r")"
    + _LIGHT
    + "|"
    + _LIGHT
    + r"(?P<suffix>"
    + _CHANGE
    + r")?)"
    r"(?:(?:,?(?:调|设置|设|改)?(?:为|到|至|成))?(?P<value>" + _NUMBER + r"))?"
)
_PREFIX = re.compile(r"(?:你好|麻烦你|麻烦|请你|请|帮我|帮忙|给我|现在|直接|我要|我想|先)")
_JOIN = re.compile(
    r"(?:拍完之后|拍完后|完成之后|完成后|好了以后|之后|以后|接下来|接着|随后|然后|最后|并且|再|并|后|和|[，,、。;；])"
)
_END = re.compile(r"(?:一下|吧|啦|呀|啊)?[。.!！]*")
# Ordered, anchored tokens. No splitting on negation or searching for a
# command anywhere inside quoted text, questions, explanations or captions.
_RULES = [
    (name, re.compile(pattern))
    for name, pattern in (
        ("camera", r"(?:" + _OPEN + r"|使用|用)" + _CAMERA + r"(?:应用|软件|app)?"),
        ("settings", _OPEN + _SETTINGS + r"(?:应用|软件|app)?"),
        ("display", r"(?:进入|打开|点开)(?:显示设置|显示页面|显示选项|显示页|显示)"),
        ("read_settings", _READ + r"(?:" + _LIGHT + r"|设置(?:页面)?的?状态)"),
        ("read_camera", _READ + r"(?:相机的?)?预览的?状态"),
        ("read_home", _READ + r"(?:主)?桌面的?状态"),
        ("read", _READ + r"(?:页面|屏幕|界面)?的?状态"),
        ("preview", r"(?:预览画面|预览|看一下画面|看看画面)(?:一下|下)?"),
        ("photos", _OPEN + _PHOTOS + r"(?:应用|软件|app)?(?:里|中)?"),
        (
            "home",
            r"(?:上滑)?(?:回到|返回到|退回到|退回|回|返回|切换到|切回|进入)(?:系统|主|手机|松果)?(?:桌面|主屏幕|主界面|首页)",
        ),
        (
            "pet",
            r"(?:摸一摸|碰一碰|点一点|戳一戳|摸摸|碰碰|轻触|触摸|点击|摸|碰|点|戳)(?:一下|下)?"
            r"(?:桌面(?:上)?的?|上面的|我的|小)?(?:小)?(?:宠物|桌宠)",
        ),
        (
            "snap",
            r"(?:拍摄|拍|照)(?:一张|张|一幅|个|一次)?(?:照片|相片|图片|照|相)|(?:拍摄|拍|照)一张",
        ),
        (
            "view",
            r"(?:查看|看一看|看看|看|预览|浏览|展示|显示|打开)(?:一下|下)?"
            r"(?:刚刚拍摄的|刚刚拍的|刚才拍摄的|刚才拍的|刚拍摄的|刚拍的|新拍的|这张|刚才那张|刚刚的|这次的|本次的|拍好的|拍摄的|拍的)?"
            r"(?:这张|那张)?(?:照片|相片|图片)",
        ),
    )
]


def _percent(value):
    if value is None:
        raise ValueError("请指定目标亮度")
    if value.startswith("百分之") and value.endswith("%"):
        raise ValueError
    word = value.removeprefix("百分之").removesuffix("%")
    if word == "一百":
        n = 100
    elif "十" in word:
        left, right = word.split("十")
        digits = "零一二三四五六七八九"
        n = (digits.index(left) if left else 1) * 10 + (digits.index(right) if right else 0)
    else:
        if word.startswith("0"):
            raise ValueError
        n = int(word)
    if not 10 <= n <= 100:
        raise ValueError
    return n


def _read(text):
    steps = []
    pos = 0
    while pos < len(text):
        if steps and _END.fullmatch(text, pos):
            break
        start = pos
        if steps:
            while m := _JOIN.match(text, pos):
                pos = m.end()
        while m := _PREFIX.match(text, pos):
            pos = m.end()
            if text[pos : pos + 1] in (",", "，"):
                pos += 1
        previous = steps[-1] if steps else None
        if m := _LIGHT_CMD.match(text, pos):
            if not any(m.groups()):
                return  # "亮度" alone is not an instruction.
            level = _percent(m["value"])
            if previous != "settings":
                steps.append("settings")
            steps.append("brightness:" + str(level))
        else:
            for action, rule in _RULES:
                m = rule.match(text, pos)
                if m:
                    break
            else:
                return
            if action == "preview" and previous == "camera":
                pass
            elif action == "display" and previous == "settings":
                pass
            elif action.startswith("read_"):
                target = action[5:]
                if previous is None and target in ("home", "settings"):
                    steps.append(target)
                elif previous != target:
                    return
                steps.append("read")
            elif action == "snap":
                if previous != "camera":
                    steps.append("camera")
                steps.append("snap")
            elif action == "pet":
                if previous != "home":
                    steps.append("home")
                steps.append("pet")
            elif action == "view":
                if previous != "photos":
                    steps.append("photos")
                steps.append("view")
            elif action in ("display", "preview"):
                return
            else:
                steps.append(action)
        pos = m.end()
        if pos <= start or len(steps) > 8:
            return
    if "photos" in steps:
        after = steps.index("photos") + 1
        if steps[after : after + 1] != ["view"]:
            steps.insert(after, "view")
    return validate_sequence(steps)


def parse_sequence(text):
    """Return None for noncommands, unknown suffixes and unsupported combinations."""
    if type(text) is not str or not 1 <= len(text) <= 220 or "\n" in text or "\r" in text:
        return
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold())
    try:
        return _read(text)
    except ValueError:
        return None
