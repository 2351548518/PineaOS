"""Offline companions with shared desktop artwork and a local progress profile."""

from functools import lru_cache
import json
import os
from pathlib import Path
import tempfile
import time

from PIL import Image, ImageDraw

from chat_ui import BG, CARD, TEXT, MINT, MUTE, GOLD, TINT, TEAL
from buddy_cat import CAT, YUEXIN, NAIWA, NAMES, companion, get_skin, set_skin


# species name, light, coat, shade, inner ear, scarf
COATS = (
    (NAMES[0], "#FFCC78", "#EC8B44", "#B45535", "#F47D68", "#187E72"),
    (NAMES[1], "#FFFBF0", "#ECE8F3", "#AC9FCA", "#F98C9C", "#D25479"),
    (NAMES[2], "#CCF5D3", "#7AD4AE", "#428F80", "#FDA88D", "#9761C8"),
    (NAMES[CAT], "#F9F9F9", "#F9F9F9", "#DCDDE0", "#F3AEC0", "#151518"),
    (NAMES[YUEXIN], "#FFFDF8", "#D8BCA0", "#8E6346", "#EFAB94", "#365A92"),
    (NAMES[NAIWA], "#FFF5AD", "#FFDA58", "#E7A230", "#F9B382", "#5D522D"),
)
MEALS = {YUEXIN: "小鱼", NAIWA: "面包"}
REACTIONS = (
    ("tilt", "歪头"),
    ("angry", "气鼓鼓"),
    ("wink", "眨单眼"),
    ("wave", "挥手"),
    ("heart", "比心"),
    ("dance", "跳舞"),
    ("stretch", "伸懒腰"),
    ("surprise", "惊喜"),
    ("shy", "害羞"),
    ("highfive", "击掌"),
    ("nod", "点头"),
    ("hug", "抱抱"),
    ("joy", "欢呼"),
    ("play", "玩耍"),
    ("nap", "打个盹"),
    ("eat", "开饭"),
)
REACTION_TITLES = {
    YUEXIN: {"stretch": "举爪", "joy": "吐舌", "play": "扑鱼", "nap": "趴平", "eat": "吃鱼"},
    NAIWA: {
        "heart": "送花",
        "joy": "比耶",
        "nap": "侧躺",
        "play": "抱球",
        "wink": "飞吻",
        "eat": "吃面包",
    },
}
INK = "#2E283C"
CREAM = "#FFF5DC"
PINK = "#F58A83"


def star(draw, x, y, shade, r=1):
    draw.line((x - r, y, x + r, y), fill=shade)
    draw.line((x, y - r, x, y + r), fill=shade)


def art(species, pose, frame, level, size):
    """Use the desktop's atlas for the three illustrated companions."""
    if CAT <= species < len(COATS):
        return companion(species, pose, frame, level, size)
    return sprite(species, pose, frame, level).resize(size, Image.Resampling.NEAREST)


@lru_cache(maxsize=len(COATS))
def portrait(species):
    """Keep the six static thumbnails out of the animated preview's hot path."""
    return art(species, "idle", 0, 1, (44, 51))


@lru_cache(maxsize=96)
def sprite(species, pose, frame, level=1):
    """Draw on a 40 × 38 pixel grid. Each limb moves independently."""
    if CAT <= species < len(COATS):
        return companion(species, pose, frame, level, (40, 38))
    _, light, coat, dark, ear, scarf = COATS[species]
    layer = Image.new("RGBA", (40, 38))
    d = ImageDraw.Draw(layer)
    dozing = pose in ("sleep", "nap")
    bounce = pose in ("joy", "play", "eat", "done", "wake", "dance", "surprise")
    hop = (0, 1, 2, 3, 2, 1, 0, 0)[frame] if bounce else 0
    bob = hop + (frame in (0, 1) and not dozing)
    sway = (0, 0, 1, 2, 2, 1, 0, -1)[frame]
    x = 16 + (sway if pose in ("play", "dance") else 0)
    beat = (0, 1, 2, 3, 3, 2, 1, 0)[frame]
    y = 22 - bob + (2 if dozing else beat if pose in ("nod", "stretch") else 0)
    # Tail tip moves more than its root, and the hind feet leave the floor on a hop.
    d.ellipse((6, 34, 33, 36), fill=(37, 51, 68, 70))
    if species == 0:
        q = 10 + sway
        d.rounded_rectangle((23, q, 38, 32 - hop), 7, coat, INK)
        d.rounded_rectangle((24, q + 1, 36, q + 11), 5, light)
        d.rounded_rectangle((24, q + 5, 34, q + 13), 4, coat)
        d.arc((24, q + 4, 33, q + 12), 35, 260, fill=dark, width=2)
        d.arc((21, q + 4, 37, 31 - hop), 320, 87, fill=dark, width=2)
        d.line((34, q + 4, 35, q + 5), fill=CREAM)
    elif species == 1:
        d.rounded_rectangle((22, 23 + sway, 32, 32 - hop), 4, light, INK)
        d.line((28, 30 - hop, 30, 28 - hop), fill=dark)
    else:
        q = 32 + sway
        pts = [(22, 31 - hop), (27, 32 - hop), (q, 29 - hop), (q, 23), (q + 3, 19)]
        d.line(pts, fill=INK, width=7, joint="curve")
        d.line(pts, fill=coat, width=5, joint="curve")
        d.rounded_rectangle((q, 15, q + 5, 21), 2, light, INK)
        d.line((q - 2, 24, q + 2, 24), fill=dark, width=2)
    # Body, belly and feet.
    d.rounded_rectangle((x - 9, 19 - bob, x + 9, 34 - hop), 6, coat, INK)
    d.ellipse((x - 6, 24 - bob, x + 6, 33 - hop), fill=CREAM)
    for side in (-1, 1):
        paw = x + side * 6
        d.rounded_rectangle((paw - 3, 31 - hop, paw + 3, 34 - hop), 2, dark, INK)
        d.line((paw - 1, 32 - hop, paw + 1, 32 - hop), fill=light)
    # A separate head for the curious tilt. The paws and feet stay grounded.
    if pose == "tilt":
        head = Image.new("RGBA", layer.size)
        d = ImageDraw.Draw(head)
    # Ear silhouette distinguishes squirrel, rabbit and forest cat.
    for side in (-1, 1):
        a = x + side * 8
        flip = 1 if side == 1 and frame in (3, 4) else 0
        if species == 0:
            d.rounded_rectangle((a - 4, y - 14 + flip, a + 4, y - 4), 4, coat, INK)
            d.rounded_rectangle((a - 2, y - 12 + flip, a + 2, y - 6), 2, ear)
        elif species == 1:
            a = x + side * 6
            d.rounded_rectangle((a - 3, y - 19 + flip, a + 3, y - 6), 3, coat, INK)
            d.rounded_rectangle((a - 1, y - 17 + flip, a + 1, y - 6), 1, ear)
        else:
            d.polygon(
                [(a - side * 5, y - 10), (a + side * 3, y - 16 + flip), (a + side * 4, y - 4)],
                fill=coat,
                outline=INK,
            )
            d.polygon(
                [(a - side * 2, y - 10), (a + side * 2, y - 13 + flip), (a + side * 2, y - 8)],
                fill=ear,
            )
    d.rounded_rectangle((x - 12, y - 11, x + 12, y + 3), 6, coat, INK)
    d.arc((x - 11, y - 10, x + 11, y + 2), 183, 354, fill=light)
    d.rounded_rectangle((x - 10, y - 3, x + 10, y + 2), 3, CREAM)
    if species != 1:
        for dx, n in ((-3, 2), (0, 3), (3, 2)):
            d.line((x + dx, y - 10, x + dx, y - 10 + n), fill=dark, width=2)
    # Eyes, highlights, muzzle, expressions and forepaws.
    for side in (-1, 1):
        a = x + side * 6
        if (
            dozing
            or (frame == 7 and pose == "idle")
            or pose in ("hug", "stretch")
            or pose == "blink"
            and frame in (2, 3, 4, 5)
            or pose == "wink"
            and side < 0
            and frame in (1, 2, 3, 4, 5)
        ):
            d.line([(a - 2, y - 5), (a - 1, y - 4), (a + 1, y - 4), (a + 2, y - 5)], fill=INK)
        elif bounce and frame < 5:
            d.line([(a - 2, y - 4), (a, y - 6), (a + 2, y - 4)], fill=INK, width=2)
        else:
            pupil = a + (1 if pose in ("busy", "review", "talk") else 0)
            d.rounded_rectangle((pupil - 1, y - 7, pupil + 1, y - 4), 1, INK)
            d.point((pupil, y - 7), fill="white")
            if pose in ("error", "angry"):
                d.line((a - 2 * side, y - 7, a + 2 * side, y - 9), fill=INK, width=2)
        d.line((a + side, y - 2, a + 3 * side, y - 2), fill=PINK, width=2)

    d.line((x - 1, y - 3, x + 1, y - 3), fill=INK)
    if pose == "surprise":
        d.ellipse((x - 1, y - 2, x + 1, y + 1), PINK, INK)
    elif pose in ("eat", "talk", "wake") and frame % 2:
        d.rectangle((x - 1, y - 2, x + 1, y), PINK, INK)
    else:
        d.line([(x - 2, y - 1), (x, y - 2), (x + 2, y - 1)], fill=INK)
    if pose == "tilt":
        layer.alpha_composite(head.rotate(-beat * 5, center=(x, y - 3)))
        d = ImageDraw.Draw(layer)
    for side in (-1, 1):
        a = x + side * (4 if pose in ("eat", "hug", "heart", "shy") else 8)
        py = y + 6 - (3 if pose in ("play", "done") and side < 0 and frame < 4 else 0)
        if side > 0 and pose in ("wave", "highfive"):
            a = x + 12 + (sway if pose == "wave" else 0)
            py = y - 1 - (beat if pose == "highfive" else 0)
        if pose == "dance":
            a, py = x + side * 11, y + 3 + side * 2 * sway
        if pose == "shy":
            py = y - 1 - beat
        if pose == "stretch":
            a, py = x + side * 11, 30 + beat
        if pose == "hug":
            a, py = x + side * (6 - beat), y + 5
        d.rounded_rectangle((a - 2, py - 2, a + 2, py + 2), 2, light, INK)
        if pose in ("highfive", "wave") and side > 0:
            d.point((a, py), fill=PINK)
    d.rectangle((x - 7, y + 3, x + 7, y + 4), fill=scarf)
    d.rectangle((x + 4, y + 5, x + 6, y + 7), fill=scarf)
    if level >= 2:
        star(d, x + 4, y + 4, "#FFDC63")
    if level >= 4:
        d.polygon(
            [
                (x - 3, y - 12),
                (x - 4, y - 16),
                (x - 1, y - 14),
                (x, y - 17),
                (x + 2, y - 14),
                (x + 4, y - 16),
                (x + 3, y - 12),
            ],
            fill="#FFDA47",
            outline="#A26627",
        )
    if pose == "eat":
        d.ellipse((x - 3, y + 3, x + 3, y + 9), fill="#CC6A33", outline=INK)
        d.rectangle((x - 3, y + 3, x + 3, y + 4), fill="#805331")
        d.line((x - 1, y + 6, x - 1, y + 7), fill=light)
    if dozing:
        z = 6 + frame // 3
        d.line([(29, z), (33, z), (29, z + 4), (33, z + 4)], fill="#526299")
        d.line([(35, z - 4), (37, z - 4), (35, z - 2), (37, z - 2)], fill="#526299")
    if pose in ("review", "error", "surprise", "angry"):
        d.ellipse(
            (26, 1, 37, 12),
            fill="#E84C56" if pose in ("error", "angry") else "#FFAA38",
            outline=INK,
        )
        d.line((31, 3, 31, 7), fill="white", width=2)
        d.line((31, 9, 31, 10), fill="white", width=2)
    if pose in ("talk", "busy"):
        for i in range(3):
            d.line((29 + 3 * i, 8, 29 + 3 * i, 8 - ((frame + 2 * i) % 6)), fill="#117969", width=2)
    if pose in ("joy", "wake", "wink", "heart", "hug", "shy"):
        q = 5 - frame // 2
        d.polygon(
            [(32, q), (30, q - 1), (28, q + 1), (32, q + 5), (36, q + 1), (34, q - 1)],
            fill="#EE5473",
        )
    if pose in ("play", "done", "highfive", "dance"):
        star(d, 32, 7, "#FFE261", 2 + (frame % 2))
        star(d, 3, 10, "#FFE261", 1 + (frame % 2))
    return layer


@lru_cache(maxsize=2)
def forest(night):
    """Layered slopes and pixel firs. The game draws on a copy."""
    sky, cloud, far, hill, tree, pine, grass, shade, bed, blossom = (
        (
            "#394B7D",
            "#737EAE",
            "#485C85",
            "#354965",
            "#273452",
            "#1F2A49",
            "#337073",
            "#29535C",
            "#447E76",
            "#C9E872",
        )
        if night
        else (
            "#B6E2F7",
            "#F0FDFF",
            "#9ACCD3",
            "#7BBEB7",
            "#488E83",
            "#32716C",
            "#9ECE8E",
            "#78B676",
            "#C3E5A4",
            "#FFF8B0",
        )
    )
    im = Image.new("RGB", (151, 49), sky)
    d = ImageDraw.Draw(im)
    if night:
        for i in range(63):
            d.point(((i * 83) % 150, (i * 23) % 28), fill=cloud)
        d.ellipse((51, 4, 61, 14), fill="#F9EAAA")
        d.ellipse((50, 2, 58, 10), fill=sky)
    else:
        d.ellipse((51, 4, 61, 14), fill="#FFF2AA")
        for x, y in ((5, 5), (39, 15), (120, 12), (86, 4)):
            d.rectangle((x, y + 2, x + 17, y + 3), fill=cloud)
            d.rectangle((x + 4, y, x + 14, y + 2), fill=cloud)
            d.rectangle((x + 7, y - 1, x + 11, y + 1), fill=cloud)
    d.polygon(
        [
            (0, 30),
            (16, 12),
            (36, 24),
            (45, 18),
            (52, 22),
            (78, 16),
            (91, 24),
            (115, 13),
            (144, 25),
            (150, 18),
            (150, 42),
            (0, 42),
        ],
        fill=far,
    )
    for x, y in ((-24, 17), (14, 25), (43, 30), (80, 26), (107, 22), (135, 15)):
        d.ellipse((x, y, x + 57, 49), fill=hill)
    for x, y, h in (
        (4, 15, 26),
        (17, 24, 16),
        (26, 22, 18),
        (38, 28, 12),
        (48, 29, 10),
        (98, 27, 13),
        (119, 23, 17),
        (132, 18, 21),
        (145, 9, 31),
    ):
        d.rectangle((x - 1, y + 6, x + 1, y + h + 2), fill=pine)
        for i in (2, 1, 0):
            top = y + i * h // 5
            span = h // 7 + 2 + i
            base = top + h // 3 + 3
            d.polygon([(x, top), (x - span, base), (x + span, base)], fill=tree)
            d.polygon([(x, top), (x + 1, base), (x + span, base)], fill=pine)
    d.rectangle((0, 38, 150, 48), fill=grass)
    d.rectangle((0, 46, 150, 48), fill=shade)
    d.ellipse((35, 38, 114, 47), fill=bed)
    for i in range(75):
        x, y = (47 * i) % 151, 37 + (i * 19) % 11
        d.line((x, y, x + 1, y), fill=shade)
    for x, y in ((6, 45), (20, 42), (29, 46), (44, 42), (103, 42), (119, 44), (138, 42)):
        d.line((x, y, x, y - 4), fill=tree)
        star(d, x, y - 4, blossom)
        d.point((x, y - 4), fill="#E9A942")
    return im


class Pet:
    """Single board profile. Time advances lazily, so no daemon or timer is needed."""

    def __init__(self, path=None, clock=time.time):
        self.path = Path(path) if path is not None else None
        self.clock = clock
        now = int(clock())
        self.data = dict(
            skin=0,
            size=1,
            quiet=False,
            visible=True,
            overlay=False,
            exclusive=False,
            until=0,
            food=70,
            energy=85,
            xp=0,
            medals=0,
            rest=0,
            at=now,
            pat=0,
            record=0,
            treats=0,
            tasks=0,
            seen=-1,
            rounds=0,
            theme=0,
            focus_id=0,
            focus_sid=0,
            focus_due=0,
            focus_runs=0,
            desk_total=0,
        )
        if self.path:
            try:
                if (
                    self.path.is_file()
                    and not self.path.is_symlink()
                    and self.path.stat().st_size <= 4096
                ):
                    with self.path.open("rb") as stream:
                        raw = json.loads(stream.read(4096))
                    if isinstance(raw, dict):
                        for k, v in self.data.items():
                            new = raw.get(k)
                            lim = {
                                "skin": len(COATS) - 1,
                                "size": 2,
                                "theme": 2,
                                "record": 10,
                                "energy": 100,
                                "food": 100,
                            }.get(k, 10**11)
                            if type(new) is type(v) and 0 <= new <= lim:
                                self.data[k] = new
            except (ValueError, OSError, RecursionError):
                pass  # Missing or partial settings must not block chat.
        self.selection = self.path.with_name("pet-skin.json") if self.path else None
        self._sync_skin()
        self.skin_failed = False
        self.reaction = "tilt"
        self.reaction_at = 0
        self.page_mode = "home"
        self.notice = None
        self.next_check = 0
        self.last_touch = now
        self.status = "idle"
        self.focus_info = ""
        self.touches = []
        self.write_failed = False
        self.score = 0
        self.start = 0
        self.caught = -1

    def _sync_skin(self):
        if self.selection and not getattr(self, "skin_failed", False):
            self.data["skin"] = get_skin(self.selection, self.data["skin"])

    def _select_skin(self, skin):
        self.data["skin"] = skin
        self.skin_failed = bool(self.selection and not set_skin(self.selection, skin))
        self._save()

    def _save(self):
        if self.path is None:
            return
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=self.path.parent, encoding="ascii", prefix=".companion-", delete=False
            ) as f:
                tmp = Path(f.name)
                json.dump(self.data, f, separators=(",", ":"))
            os.replace(tmp, self.path)
            self.write_failed = False
        except OSError:
            self.write_failed = True
            if tmp:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _update(self, now):
        # Quantize to minute ticks. Sleep lasts 10 minutes or until woken.
        s = self.data
        if s["at"] > now:
            s.update(at=now, rest=0, pat=0, until=0)
        elapsed = (now - s["at"]) // 60
        if elapsed <= 0:
            return
        before = s["at"] // 60
        after = before + elapsed
        napping = min(elapsed, max(0, (s["rest"] - s["at"]) // 60))
        s["food"] = max(0, s["food"] - (after // 12 - before // 12))
        s["energy"] = max(
            0, min(100, s["energy"] + napping * 5) - (after // 18 - (before + napping) // 18)
        )
        s["at"] += elapsed * 60

    @property
    def level(self):
        return 1 + self.data["xp"] // 50

    def _popup(self, pose, msg, duration=4):
        self.notice = (pose, msg, self.clock() + duration)

    def collect_desktop(self):
        # Use a monotonically increasing counter so a parked Go instance can
        # pick up rewards on resume without racing the desktop for pet.json.
        if self.path is None:
            return
        path = self.path.with_name("buddy-points.json")
        try:
            if not path.is_file() or path.is_symlink() or path.stat().st_size > 256:
                return
            raw = json.loads(path.read_bytes())
        except (OSError, ValueError, RecursionError):
            return
        total = raw.get("total") if isinstance(raw, dict) else None
        if type(total) is not int or not self.data["desk_total"] < total <= 10**9:
            return
        gain = total - self.data["desk_total"]
        self.data["desk_total"] = total
        self.data["xp"] += gain
        self._save()
        self._popup("joy", "桌面亲密 +" + str(gain), 6)

    def observe(self, timeline):
        """Use only numeric IDs, kinds and job states. Never retain chat or user content."""
        now = int(self.clock())
        self._update(now)
        self.next_check = now + 3
        self._sync_skin()
        self.collect_desktop()
        state = self.data
        previous = state["seen"]
        jobs = timeline.get("jobs") or []
        if any(j.get("state") == "review" for j in jobs):
            self.status = "review"
        elif any(j.get("state") == "pc_wait" for j in jobs):
            self.status = "pc"
        elif any(
            j.get("state") == "running"
            or (j.get("state") == "queued" and int(j.get("due") or 0) <= now)
            for j in jobs
        ):
            self.status = "busy"
        else:
            self.status = "idle"
        kinds = []
        for e in timeline.get("events") or []:
            try:
                event = int(e.get("id", -1))
            except (TypeError, ValueError):
                continue
            if event <= previous:
                continue
            state["seen"] = max(event, state["seen"])
            # The first launch starts from the current high-water mark.
            if previous >= 0:
                kinds.append(e.get("kind"))
        if previous == -1 and state["seen"] < 0:
            state["seen"] = 0
        done = sum(k in ("assistant", "result", "file") for k in kinds)
        if done:
            state["xp"] += done * 2
            state["tasks"] += done
            self.last_touch = now
        if "error" in kinds:
            self._popup("error", "任务未完成", 7)
        elif done:
            self._popup("done", "有新结果", 5)
        if state["seen"] != previous:
            self._save()

    def mood(self, live=None):
        now = self.clock()
        if self.notice and now >= self.notice[2]:
            self.notice = None
        if self.status == "review":
            return "review", "待确认"
        if self.status == "pc":
            return "review", "等电脑"
        if self.notice:
            return self.notice[:2]
        if live and live.active:
            return "talk", "通话中"
        if self.status == "busy":
            return "busy", "工作中"
        if self.data["rest"] > now:
            return "sleep", "休息中"
        if now - self.last_touch > 180:
            return "nap", "打个盹"
        return "idle", COATS[self.data["skin"]][0]

    def visible(self):
        return self.data["visible"] and self.data["until"] <= self.clock()

    def badge(self, panel, h):
        if self.page_mode == "game":
            self.handle(panel, "pet:finish")
        self.observe(h)
        if not self.visible():
            return
        pose, label = self.mood(panel.live)
        frame = int(self.clock() * 4) % 8
        side = (38, 50, 62)[self.data["size"]]
        x = 335 if self.data["quiet"] else 294
        pic = art(self.data["skin"], pose, frame, min(self.level, 4), (side, side))
        panel.im.paste(pic, (x - side // 2, 41 - side // 2), pic)
        panel.actions.append(((264, 8, 405, 76), "pet:open"))
        if not self.data["quiet"]:
            key = {"review": "任务", "done": "记录", "error": "记录", "busy": "任务"}.get(
                pose, "pet:open"
            )
            tint = "#FFEAC7" if pose == "review" else "#F9E0E2" if pose == "error" else TINT
            ink = GOLD if pose == "review" else "#9C3746" if pose == "error" else TEAL
            panel.box((325, 23, 407, 60), key, tint, 14)
            panel.text(366 - int(panel.width(label, 15) / 2), 41, label, 15, ink, 78)

    def _game_tick(self, now):
        if self.page_mode != "game":
            return
        if now - self.start >= 20 or self.score >= 10:
            self.page_mode = "home"
            self.data["record"] = max(self.data["record"], self.score)
            self.data["rounds"] += 1
            self.data["xp"] += self.score * 2
            self._popup("joy" if self.score else "idle", f"捉到 {self.score} 只", 6)
            self._save()

    def handle(self, panel, key):
        action = key[4:]
        now = self.clock()
        s = self.data
        self._update(int(now))
        if action == "reactions":
            self._sync_skin()
            self.page_mode = "reactions"
            self.reaction_at = now
            return
        if action.startswith("choose:") and self.page_mode == "reactions":
            skin = action.partition(":")[2]
            if skin in tuple(map(str, range(len(COATS)))):
                self._select_skin(int(skin))
                self.reaction_at = now
            return
        if action.startswith("show:") and self.page_mode == "reactions":
            name = action.partition(":")[2]
            if name in dict(REACTIONS):
                self.reaction = name
                self.reaction_at = now
            return
        if action == "open":
            self._sync_skin()
            self.page_mode = "home"
            panel.goto("宠物")
            return
        if action == "focus":
            self.page_mode = "focus"
            self.next_check = 0
            return
        if action in ("5", "15", "25", "45"):
            if s["focus_id"]:
                return
            sid = panel.call("timeline")["session"]["id"]
            duration = int(action) * 60
            res = panel.call(
                "tasks",
                op="add",
                kind="reminder",
                _sid=str(sid),
                text=action + " 分钟专注结束，起来活动一下吧",
                delay=duration,
            )
            s.update(focus_id=int(res["id"]), focus_sid=int(sid), focus_due=int(now) + duration)
            self.next_check = 0
            self._save()
            return
        if action == "forget":
            # Detach a stale display only. The task center owns pause/cancel.
            s.update(focus_id=0, focus_sid=0, focus_due=0)
            self._save()
            self.next_check = 0
            return
        self._game_tick(now)
        if action == "catch":
            tick = int((now - self.start) // 2)
            if self.page_mode == "game" and self.caught != tick:
                self.caught = tick
                self.score += 1
                self._game_tick(now)
            return
        if action == "finish":
            if self.page_mode == "game":
                self.start = now - 20
                self._game_tick(now)
            return
        if action in ("settings", "home"):
            self.page_mode = action
            return
        self.last_touch = int(now)
        if action == "feed":
            if s["food"] >= 95:
                self._popup("joy", "已经吃饱啦")
                return
            s["food"] = min(100, s["food"] + 30)
            s["treats"] += 1
            s["xp"] += 4
            self._popup("eat", MEALS.get(s["skin"], "松子") + "真香！")
        elif action == "pet":
            self.touches = [t for t in self.touches if 0 <= now - t <= 1.3] + [now]
            if len(self.touches) >= 6:
                self.touches = []
                self._popup("angry", "让我歇会儿")
                return
            if len(self.touches) == 3:
                self._popup("shy", "好痒呀！")
                return
            if s["rest"] > now:
                s["rest"] = 0
                self._popup("wake", "睡醒啦")
            elif not s["pat"] or now - s["pat"] >= 60:
                s["pat"] = int(now)
                s["xp"] += 2
                self._popup("joy", "亲密度 +2")
            else:
                self._popup(
                    ("tilt", "wink", "heart", "nod", "hug")[len(self.touches) % 5], "喜欢摸摸"
                )
                return
        elif action == "rest":
            if s["rest"] > now:
                s["rest"] = 0
                self._popup("wake", "起来活动啦")
            else:
                s["rest"] = int(now) + 600
                s["at"] = int(now)
                self.notice = None
        elif action == "game":
            if s["energy"] < 10 or s["food"] < 5 or s["rest"] > now:
                self._popup("nap", "先吃饱休息")
                return
            self.page_mode = "game"
            self.caught, self.score, self.start = -1, 0, now
            s["food"] -= 5
            s["energy"] -= 10
        elif action == "skin":
            self._select_skin((s["skin"] + 1) % len(COATS))
            if s["skin"] == NAIWA:
                self._popup("joy", "给你比个耶！")
            elif s["skin"] == YUEXIN:
                self._popup("wave", "今天准点下班喵")
            else:
                self._popup("wave", "你好呀")
            return
        elif action == "visible":
            s["visible"] = not self.visible()
            s["until"] = 0
        elif action == "snooze":
            s["visible"] = True
            s["until"] = int(now) + 3600
        elif action == "size":
            s["size"] = (s["size"] + 1) % 3
        elif action == "theme":
            s["theme"] = (s["theme"] + 1) % 3
        elif action == "quiet":
            s["quiet"] = not s["quiet"]
        else:
            return
        self._save()

    def _scene(self, panel, pose, night, now):
        frame = int(now * 4) % 8
        scene = forest(night).copy()
        sky = ImageDraw.Draw(scene)
        for i in range(6):
            x = 5 + (i * 71 + frame) % 139
            y = 6 + ((i * 17 + frame) % 32)
            star(sky, x, y, "#FFF2AA" if night else "#FFFFD7", 1 if (i + frame) % 3 == 0 else 0)
        panel.im.paste(scene.resize((604, 196), Image.Resampling.NEAREST), (18, 76), canvas_mask())
        pic = art(self.data["skin"], pose, frame, min(self.level, 4), (160, 152))
        panel.im.paste(pic, (242, 112), pic)
        panel.actions.append(((222, 90, 418, 267), "pet:pet"))

    def _game(self, panel, now):
        panel.box((18, 76, 622, 393), None, "#193349")
        tick = int((now - self.start) // 2)
        for i in range(37):
            x = 44 + (i * 53) % 551
            y = 100 + (i * 73) % 260
            star(panel.d, x, y, "#6D96A4", 2 if i % 5 == 0 else 1)
        panel.text(40, 104, f"点亮萤火虫    {self.score} / 10", 21, "#FFEDA9")
        panel.text(508, 104, f"{20 - int(now - self.start)} 秒", 20, CARD)
        x, y = (
            (125, 181),
            (492, 280),
            (310, 225),
            (475, 166),
            (126, 295),
            (345, 318),
            (226, 156),
            (540, 325),
            (101, 204),
            (371, 199),
        )[tick % 10]
        phase = int(now * 4) % 8
        if self.caught == tick:
            panel.text(x - 19, y, "+2", 27, "#FFF093")
        else:
            y += (-3, 0, 3, 6, 3, 0, -3, -6)[phase]
            for r, col in ((40, "#294C54"), (30, "#3F655B"), (21, "#729D67"), (12, "#F8DC5B")):
                panel.d.ellipse((x - r, y - r, x + r, y + r), fill=col)
            panel.d.ellipse((x - 5, y - 5, x + 5, y + 5), fill="#FFFBD1")
            for sg in (-1, 1):
                w = x + sg * (11 + phase % 3)
                panel.d.ellipse((w - 7, y - 19, w + 7, y - 10), fill="#C3F9FD")
            panel.actions.append(((x - 47, y - 47, x + 47, y + 47), "pet:catch"))
        pic = art(self.data["skin"], "play", phase, min(self.level, 4), (70, 68))
        panel.im.paste(pic, (24, 322), pic)
        panel.text(
            20, 436, "每只 +2 亲密度，最高 " + str(self.data["record"]) + " 只", 19, MUTE, 382
        )
        panel.button((413, 404, 622, 468), "结束并结算", "pet:finish", MINT)

    def _focus(self, panel, now):
        """A local reminder runs independently of the screen. Never access other sessions."""
        s = self.data
        busy = bool(s["focus_id"])
        if busy and now >= self.next_check:
            self.next_check = now + 3
            try:
                active = panel.call("timeline")["session"]["id"]
                if int(active) != s["focus_sid"]:
                    self.focus_info = f"在会话 #{s['focus_sid']} 中查看"
                else:
                    job = panel.call("tasks", op="get", _sid=str(active), id=s["focus_id"])
                    state = job["state"]
                    if job["kind"] != "reminder":
                        self.focus_info = "原提醒已变更"
                    elif state in ("done", "cancelled", "failed"):
                        if state == "done":
                            s["focus_runs"] += 1
                            s["xp"] += 10
                            self._popup("done", "本轮已完成")
                        else:
                            self._popup("idle", "本轮已停止")
                        self.handle(panel, "pet:forget")
                        busy = False
                    elif state == "paused":
                        self.focus_info = "任务已暂停"
                    else:
                        self.focus_info = ""
                        s["focus_due"] = int(job["due"])
            except (OSError, ValueError, KeyError, RuntimeError):
                self.focus_info = "请在任务中心核对"
        self._scene(panel, "busy" if busy else "idle", True, now)
        panel.box((33, 92, 196, 142), None, CARD, 14)
        panel.text(49, 117, "专注陪伴", 22, TEAL)
        panel.box((393, 111, 609, 164), None, CARD, 15)
        remaining = max(0, int(s["focus_due"] - now))
        label = (
            (self.focus_info or f"{remaining // 60:02}:{remaining % 60:02}")
            if busy
            else f'已完成 {s["focus_runs"]} 次'
        )
        panel.text(501 - int(min(190, panel.width(label, 20)) / 2), 136, label, 20, TEXT, 190)
        if busy:
            panel.text(23, 304, "任务中心可暂停或取消，解除显示不会取消提醒", 18, MUTE)
            panel.button((18, 335, 313, 398), "任务中心", "任务", MINT)
            panel.button((327, 335, 622, 398), "解除显示", "pet:forget")
        else:
            panel.text(23, 304, "选择时长，后台到点生成本地提醒，不响铃", 18, MUTE)
            for i, m in enumerate(("5", "15", "25", "45")):
                x = 18 + 153 * i
                panel.button((x, 335, x + 145, 398), m + " 分钟", "pet:" + m, CARD, 21)
        panel.button((18, 408, 622, 469), "回到森林", "pet:home", TINT, 21)

    def _reactions(self, panel, now):
        skin = self.data["skin"]
        labels = REACTION_TITLES.get(skin, {})
        for i, (label, *_) in enumerate(COATS):
            x = 18 + 102 * i
            panel.box((x, 71, x + 94, 153), "pet:choose:" + str(i), MINT if i == skin else CARD, 16)
            icon = portrait(i)
            panel.im.paste(icon, (x + 25, 74), icon)
            panel.text(
                x + 47 - panel.width(label, 18) / 2, 136, label, 18, CARD if i == skin else TEXT, 85
            )
            if i == skin:
                panel.d.ellipse((x + 70, 77, x + 88, 95), fill=CARD)
                panel.d.line([(x + 74, 86), (x + 78, 90), (x + 84, 82)], fill=MINT, width=2)
        sky = {YUEXIN: "#F8E7D8", NAIWA: "#DDEAFE"}.get(skin, "#D6F2EA")
        panel.box((18, 164, 248, 395), None, sky, 22)
        phase = int((now - self.reaction_at) * 4) % 8
        pic = art(skin, self.reaction, phase, min(4, self.level), (164, 190))
        panel.im.paste(pic, (51, 166), pic)
        for i, (name, title) in enumerate(REACTIONS):
            x, y = 260 + i % 4 * 92, 164 + i // 4 * 60
            title = labels.get(name, title)
            selected = name == self.reaction
            panel.button(
                (x, y, x + 86, y + 51), title, "pet:show:" + name, MINT if selected else CARD, 20
            )
            if selected:
                caption = COATS[skin][0] + " · " + title
                panel.text(133 - panel.width(caption, 20) / 2, 373, caption, 20, TEXT, 206)
        msg = (
            "无法保存，请检查存储"
            if self.skin_failed or self.write_failed
            else "选择伙伴后，桌面也会同步切换"
        )
        panel.text(21, 436, msg, 19, GOLD if self.skin_failed or self.write_failed else MUTE, 361)
        panel.button((396, 406, 622, 467), "回到森林", "pet:home", TINT, 21)

    def _settings(self, panel):
        s = self.data
        remaining = max(0, int((s["until"] - self.clock() + 59) // 60))
        show = "显示中" if self.visible() else f"隐藏 {remaining} 分钟" if remaining else "已隐藏"
        items = [
            ("聊天页挂件", show, "visible"),
            ("暂时隐藏", "一小时", "snooze"),
            ("挂件尺寸", ("小", "标准", "大")[s["size"]], "size"),
            ("安静模式", "开" if s["quiet"] else "关", "quiet"),
            ("森林光线", ("随时间", "白天", "夜晚")[s["theme"]], "theme"),
            ("换伙伴", COATS[s["skin"]][0], "skin"),
        ]
        for i, (name, val, key) in enumerate(items):
            x, y = 18 + i % 2 * 307, 75 + i // 2 * 89
            panel.box((x, y, x + 296, y + 79), "pet:" + key, CARD)
            panel.text(x + 18, y + 23, name, 18, MUTE)
            panel.text(x + 18, y + 54, val, 21, TEAL)
            panel.glyph("arrow", x + 264, y + 39, MUTE, 18)
        panel.text(
            24,
            370,
            f'结果 {s["tasks"]} 次    喂食 {s["treats"]} 次    游戏 {s["rounds"]} 局    最佳 {s["record"]} 只',
            18,
            MUTE,
            600,
        )
        panel.button((18, 402, 299, 468), "回到森林", "pet:home", MINT)
        panel.button((311, 402, 622, 468), "桌面悬浮与读屏", "lab:lens", TINT, 19)

    def page(self, panel):
        now = self.clock()
        self._update(int(now))
        self._game_tick(now)
        if self.page_mode == "reactions":
            return self._reactions(panel, now)
        if self.page_mode == "game":
            return self._game(panel, now)
        if self.page_mode == "settings":
            return self._settings(panel)
        if self.page_mode == "focus":
            return self._focus(panel, now)
        if now >= self.next_check:
            self.next_check = now + 3
            try:
                self.observe(panel.call("timeline"))
            except (OSError, ValueError, KeyError, RuntimeError):
                pass
        s = self.data
        name = COATS[s["skin"]][0]
        meal = MEALS.get(s["skin"], "松子")
        pose, msg = self.mood(panel.live)
        if self.notice:
            pose, msg = self.notice[:2]
        elif pose in ("idle", "nap") and s["food"] < 25:
            pose, msg = "eat", "来点" + meal + "？"
        night = s["theme"] == 2 or (s["theme"] == 0 and not 6 <= time.localtime(now).tm_hour < 18)
        self._scene(panel, pose, night, now)
        panel.box((36, 93, 206, 143), "pet:skin", CARD, 16)
        panel.text(49, 116, name, 21, TEXT, 66)
        panel.text(120, 116, f"Lv.{self.level}", 18, MINT, 54)
        panel.glyph("arrow", 185, 117, MUTE, 17)
        panel.button((36, 154, 206, 207), "伙伴与表情", "pet:reactions", TINT, 20)
        if not s["quiet"] or self.notice:
            idle = {YUEXIN: "陪你一起摸鱼喵", NAIWA: "来，笑一个！"}.get(s["skin"], "摸摸我的头")
            bubble = {"idle": idle, "sleep": "小憩十分钟", "nap": "好困呀"}.get(pose, msg)
            panel.box((394, 106, 603, 162), "pet:pet", CARD, 18)
            panel.d.polygon([(408, 145), (386, 171), (427, 157)], fill=CARD)
            panel.text(498 - int(panel.width(bubble, 20) / 2), 133, bubble, 20, TEXT, 194)
        for i, (label, value, col) in enumerate(
            [
                ("饱腹", s["food"], "#D58B36"),
                ("活力", s["energy"], MINT),
                ("亲密", s["xp"] % 50 * 2, "#C85874"),
            ]
        ):
            x = 19 + i * 205
            panel.text(x + 2, 298, label, 18, MUTE)
            panel.text(x + 101, 298, str(value) if i < 2 else f"{s['xp'] % 50}/50", 17, col)
            panel.box((x, 316, x + 189, 324), None, "#DDE4EC", 5)
            if value:
                panel.box((x, 316, x + int(value * 1.89), 324), None, col, 5)
        for i, (label, action) in enumerate(
            [
                ("喂" + meal, "feed"),
                ("捉萤火", "game"),
                ("叫醒" if s["rest"] > now else "休息", "rest"),
                ("设置", "settings"),
            ]
        ):
            x = 18 + i * 153
            panel.button(
                (x, 342, x + 145, 405), label, "pet:" + action, MINT if i == 0 else CARD, 21
            )
        key = "任务" if self.status in ("pc", "review", "busy") else "记录"
        hint = {"pc": "等待电脑确认", "review": "有任务待确认", "busy": "正在执行任务"}.get(
            self.status, "查看工作记录"
        )
        if self.write_failed or self.skin_failed:
            hint = "保存失败，暂存于内存"
        panel.box((18, 416, 393, 469), key, TINT, 15)
        panel.glyph("tasks", 49, 442, TEAL, 23)
        panel.text(78, 441, hint, 18, TEAL)
        panel.glyph("arrow", 362, 442, TEAL, 19)
        panel.button(
            (404, 416, 622, 469), "专注进度" if s["focus_id"] else "专注陪伴", "pet:focus", CARD, 20
        )


@lru_cache(maxsize=1)
def canvas_mask():
    mask = Image.new("L", (604, 196))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 603, 195), radius=20, fill=255)
    return mask
