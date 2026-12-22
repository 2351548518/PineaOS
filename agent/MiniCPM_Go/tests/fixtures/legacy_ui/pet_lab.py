"""Local camera games. No models or multimedia drivers imported by the chat screen."""

import time
from PIL import Image, ImageChops, ImageDraw
from chat_ui import CARD, MINT, MUTE, TEXT, TINT, TEAL, GOLD
from pet import art, COATS, forest, star
import pet_vision, pet_world, pet_peek
from pet_icons import badge

POSE_BY_EVENT = {
    "wave": "wave",
    "raise": "wave",
    "palm": "highfive",
    "fist": "highfive",
    "thumb": "nod",
    "victory": "wink",
    "heart": "heart",
    "cross": "hug",
    "blink": "blink",
    "near": "shy",
    "tilt": "tilt",
    "smile": "heart",
    "spread": "stretch",
    "both": "dance",
}
GAMES = {
    "hand": ("手势玩伴", "挥手、握拳、比耶、点赞"),
    "face": ("表情互动", "微笑、眨眼、歪头或张嘴"),
    "pose": ("姿势挑战", "站远一点，跟着提示摆姿势"),
    "smile": ("笑脸挑战", "面向镜头笑一笑"),
    "peek": ("躲猫猫", "独自入镜，躲起来再回来"),
    **pet_world.MODES,
}
MODELS = {**pet_vision.MODELS, **pet_world.MODELS, **pet_peek.MODELS}
# Permanent medal IDs. Never reuse indices when changing categories.
ORDER = (
    "hand",
    "face",
    "pose",
    "smile",
    "hunt",
    "guess",
    "count",
    "color",
    "track",
    "depth",
    "segment",
    "super",
    "obb",
    "ocr",
    "qr",
    "barcode",
    "tag",
    "world",
    "memory",
    "cat",
    "qr_npu",
    "peek",
)
GROUPS = (
    ("一起玩", ("hand", "face", "pose", "smile", "world", "peek"), "#DBF5EA", "#086752"),
    ("寻宝", ("hunt", "guess", "count", "track", "memory", "cat"), "#FFEACD", "#8F480D"),
    ("魔镜", ("depth", "segment", "super", "obb", "color"), "#E8E4FF", "#6043A7"),
    ("识读", ("ocr", "qr", "qr_npu", "barcode", "tag"), "#DFECFF", "#265793"),
)
PAGE = "探索乐园"


def model_label(model):
    return model.removesuffix(".mud") if model else "板载图像算法"


class Lab:
    def __init__(self):
        self.feed = None
        self.group = 0
        self.stage = "menu"
        self.mode = "hand"
        self.variant = 0
        self.raw = None
        self.row = {}
        self.notice = ""
        self.score = 0
        self.now = self.deadline = self.flash = 0
        self.guides = True
        self.frames = 0
        self.rate = 0

    @property
    def model(self):
        return (MODELS[self.mode] or (None,))[self.variant]

    def start(self, ui, source=None):
        if ui.page != PAGE or self.stage != "ready" or self.feed:
            return
        if ui.background_seconds or (ui.live and ui.live.active):
            raise ValueError("请先结束语音，再开启镜头")
        if source is None:
            from pet_local import Feed

            source = Feed
        self.feed = source(self.mode, self.model)
        self.stage = "live"
        self.painted = None
        self.score = self.frames = self.rate = 0
        self.flash = self.deadline = 0
        self.now = time.monotonic()
        self.notice = ""
        self.row = {}

    def finish(self, ui, reason=""):
        if self.feed is None:
            return
        feed, self.feed = self.feed, None
        self.raw = None
        self.row = {}
        self.stage = "result"
        self.notice = reason
        feed.close()
        if self.score:
            s = ui.pet.data
            s["xp"] += self.score
            s["medals"] |= 1 << ORDER.index(self.mode)
            ui.pet._save()
            if ui.pet.write_failed:
                self.notice = "保存失败，奖励仅本次有效"

    def tick(self, ui, now):
        if self.feed is None:
            return False
        self.now = now
        if ui.page != PAGE or (self.deadline and now >= self.deadline):
            self.finish(ui)
            return True
        try:
            pair = self.feed.poll(now)
        except (ValueError, OSError, RuntimeError, KeyError) as exc:
            self.finish(ui, str(exc)[:26] if isinstance(exc, ValueError) else "镜头已关闭，请重试")
            return True
        if not pair:
            return False
        if not self.deadline:
            self.deadline = now + 90
            self.sample = now
        self.row, self.raw = pair
        self.frames += 1
        if now - self.sample >= 1.5:
            self.rate = round(self.frames / (now - self.sample), 1)
            self.frames = 0
            self.sample = now
        # Engines suppress repeated observations. Distinct wins may arrive during one flash.
        if self.row.get("score") and self.score < 12:
            self.score += 1
            self.flash = now + 0.8
            if self.mode == "peek" and self.score == 3:
                self.finish(ui, "三轮都找到啦，本轮记忆已清除。")
        return True

    def handle(self, ui, key):
        if key == "首页":
            self.finish(ui)
            ui.goto("首页")
        elif key == "back":
            if self.feed:
                self.finish(ui)
            elif self.stage == "menu":
                ui.goto("宠物")
            else:
                self.stage = "menu"
        elif key == "garden:run":
            return key
        elif key == "garden:lines":
            self.guides = not self.guides
        elif key == "garden:stop":
            self.finish(ui)
        elif key == "garden:select":
            self.stage = "menu"
        elif key == "garden:again":
            self.stage = "ready"
        elif key == "garden:variant":
            self.variant = (self.variant + 1) % len(MODELS[self.mode])
        elif isinstance(key, str) and key.startswith("garden:tab:"):
            self.group = int(key.rsplit(":", 1)[1])
        elif isinstance(key, str) and key.startswith("garden:pick:"):
            self.mode = key.rsplit(":", 1)[1]
            self.variant = 0
            self.stage = "ready"

    def draw(self, p):
        if self.stage == "menu":
            return self.menu(p)
        if self.stage == "live":
            return self.live(p)
        return self.card(p)

    def menu(self, p):
        medals = p.pet.data["medals"]
        p.text(184, 34, f"图鉴  {medals.bit_count()} / {len(GAMES)}", 18, TEAL, 185)
        for i, (name, _, _, _) in enumerate(GROUPS):
            x = 18 + 153 * i
            p.button(
                (x, 72, x + 145, 121),
                name,
                "garden:tab:" + str(i),
                MINT if i == self.group else CARD,
                20,
            )
        _, keys, tint, _ = GROUPS[self.group]
        for i, key in enumerate(k for k in keys if k in GAMES):
            x, y = 18 + (i % 2) * 306, 135 + (i // 2) * 96
            name, hint = GAMES[key]
            done = medals & (1 << ORDER.index(key))
            p.box((x, y, x + 296, y + 86), "garden:pick:" + key, CARD)
            p.box((x + 12, y + 12, x + 56, y + 51), None, tint, 12)
            pic = badge(key)
            p.im.paste(pic, (x + 16, y + 13), pic)
            p.text(x + 68, y + 30, name, 22, TEXT, 195)
            if done:
                star(p.d, x + 265, y + 29, "#E68C23", 9)
            else:
                p.glyph("arrow", x + 268, y + 31, MUTE, 16)
            p.text(x + 16, y + 65, hint, 17, MUTE, 267)
        p.text(23, 448, "离线玩法  ·  选好再开镜头，完成挑战点亮图鉴", 18, TEAL, 600)

    def buddy(self, p, x, y, pose, n=100):
        pic = art(p.pet.data["skin"], pose, int(self.now * 5) % 8, min(4, p.pet.level), (n, n))
        p.im.paste(pic, (x - n // 2, y - n // 2), pic)

    def card(self, p):
        name, hint = GAMES[self.mode]
        result = self.stage == "result"
        p.box((18, 76, 622, 249), None, "#163F42", 21)
        sky = forest(True).resize((600, 200), Image.Resampling.NEAREST)
        # Blend the miniature forest into the right edge of the card.
        strip = sky.crop((340, 27, 600, 199))
        ramp = Image.linear_gradient("L").rotate(90).resize(strip.size)
        mask = Image.new("L", (604, 174))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, 603, 173), 21, 255)
        fade = ImageChops.multiply(mask.crop((344, 2, 604, 174)), ramp)
        p.im.paste(strip, (362, 78), fade)
        self.buddy(p, 495, 155, "joy" if result and self.score else "play", 132)
        p.text(42, 116, name, 28, "#FDFFE9", 350)
        p.text(
            42,
            164,
            f"亲密度 +{self.score}   ·   镜头已关闭" if result else hint,
            20,
            "#BDEFE3",
            365,
        )
        p.text(
            42,
            211,
            ("图鉴已点亮" if self.score else "换个角度试试")
            if result
            else (
                "最多 90 秒   ·   找到三次就结束"
                if self.mode == "peek"
                else "每轮 90 秒   ·   最多 +12 亲密度"
            ),
            17,
            "#FFE19B",
            340,
        )
        if result:
            p.text(
                26,
                295,
                self.notice or "这次的探索已结束，随时可以再来。",
                21,
                GOLD if self.notice else TEAL,
                584,
            )
            p.text(26, 345, "画面已释放，仅保留亲密度和图鉴进度。", 18, MUTE, 584)
        else:
            variants = MODELS[self.mode]
            many = len(variants) > 1
            p.box((18, 264, 622, 325), "garden:variant" if many else None, CARD)
            p.text(35, 294, model_label(self.model), 19, TEAL, 370)
            if many:
                p.text(428, 294, f"切换型号  {self.variant + 1} / {len(variants)}", 18, GOLD, 186)
            if self.mode == "peek":
                p.text(22, 346, "仅本人参与，本轮在内存中比对一张脸，结束即清除。", 17, TEAL, 602)
                p.text(22, 374, "不保存、不上传。仅供游戏，照片也可能触发。", 17, MUTE, 600)
            else:
                p.text(24, 361, "只在板上处理，不保存、不上传。返回即关镜头。", 18, MUTE, 594)
        p.button((18, 397, 221, 466), "换个玩法", "garden:select", CARD, 22)
        p.button(
            (233, 397, 622, 466),
            "再来一轮"
            if result
            else "同意本轮人脸比对并开镜头"
            if self.mode == "peek"
            else "开启镜头，一起玩",
            "garden:again" if result else "garden:run",
            MINT,
            22,
        )

    def seconds(self):
        return max(0, int(self.deadline - self.now + 0.99)) if self.deadline else 90

    def stamp(self, p):
        # Never cache a frame. Reuse the current canvas and its hit targets only.
        return (
            self.seconds(),
            self.guides,
            self.score,
            self.raw is not None,
            self.rate,
            self.row.get("title"),
            self.row.get("detail"),
            p.background_seconds,
            p.banner,
            id(p.im),
        )

    def refresh(self, p):
        if (
            self.stage != "live"
            or self.raw is None
            or p.banner
            or not self.painted
            or self.painted != self.stamp(p)
        ):
            return False
        p.d.rectangle((383, 121, 605, 268), fill="#DBF5EA")
        self.animate(p)
        return True

    def animate(self, p):
        r = self.row
        if self.raw is not None:
            p.d.rectangle((18, 76, 341, 319), fill="#15383C")
            p.im.paste(Image.frombytes("RGB", (320, 240), self.raw), (20, 78))
            if self.guides:

                def point(x, y):
                    return 20 + (
                        (639 - x if self.mode in pet_vision.MODES or self.mode == "peek" else x)
                        // 2
                    ), 78 + y // 2

                if r.get("box"):
                    a, b, c, d = r["box"]
                    x1, y1 = point(a, b)
                    x2, y2 = point(c, d)
                    p.d.rectangle((min(x1, x2), y1, max(x1, x2), y2), outline="#8FFFD3", width=2)
                pts = r.get("points", ())
                if self.mode in ("obb", "qr", "qr_npu", "barcode", "tag", "ocr") and len(pts) == 4:
                    p.d.line([point(*v) for v in pts + [pts[0]]], fill="#FFC959", width=2)
                for pt in pts:
                    x, y = point(*pt)
                    p.d.ellipse((x - 2, y - 2, x + 2, y + 2), fill="#FFDA67", outline="#1E634F")
        else:
            p.text(96, 195, "正在准备镜头…", 21, CARD)
        self.buddy(p, 490, 195, POSE_BY_EVENT.get(r.get("event"), r.get("action", "busy")), 143)
        if self.now < self.flash:
            for x, y in ((396, 168), (569, 152), (561, 237)):
                star(p.d, x, y, "#DC8135", 7)

    def live(self, p):
        self.painted = None
        r = self.row
        p.text(185, 34, f"本地镜头  ·  {self.seconds()}s", 18, TEAL, 197)
        p.box((14, 72, 346, 324), None, "#15383C", 10)
        p.box((356, 72, 624, 324), None, "#DBF5EA")
        p.text(374, 100, COATS[p.pet.data["skin"]][0], 19, TEAL, 95)
        p.text(477, 100, f"亲密度 +{self.score}", 18, GOLD, 139)
        self.animate(p)
        title = r.get("title", GAMES[self.mode][0])
        p.text(490 - min(244, p.width(title, 22)) / 2, 291, title, 22, TEXT, 244)
        p.text(21, 357, r.get("detail", GAMES[self.mode][1]), 20, TEXT, 436)
        if self.rate:
            p.text(462, 357, f"{self.rate:g} fps  ·  {r.get('ms', 0)} ms", 16, MUTE, 164)
        p.button(
            (18, 397, 233, 466), "隐藏标记" if self.guides else "显示标记", "garden:lines", TINT, 20
        )
        p.button((245, 397, 622, 466), "关闭镜头并结算", "garden:stop", MINT, 22)
        self.painted = self.stamp(p)
