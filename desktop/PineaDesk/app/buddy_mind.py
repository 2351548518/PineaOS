"""Local companion memory. No transcripts, images, identities, or event log.

The desktop is the only writer. The Go game owns pet.json. Only the four
bounded integers from context() may be shared, and only after separate opt-in.
"""

import time
from pathlib import Path
from buddy_io import read, save


# Wire order is shared with MiniCPM Go. Zero denotes a neutral or unknown value.
MOODS = ("平静", "开心", "兴奋", "困倦", "委屈", "好奇")
BONDS = ("初识", "玩伴", "挚友", "默契")
PERIODS = ("", "早晨", "午间", "午后", "傍晚")
FAVORITES = ("", "摸头", "抱抱", "挥手", "击掌", "碰拳", "庆祝")
_INTERACTIONS = {
    "pat": 1,
    "hug": 2,
    "wave": 3,
    "palm": 4,
    "fist": 5,
    "victory": 6,
    "thumb": 0,
    "point": 0,
    "ok": 0,
    "voice": 0,
}

# Two-line tiles. The three columns are a morning greeting, a daytime
# invitation and a winding-down activity, in buddy_cat.NAMES order.
_HELLO = (
    (
        ("wave", "早呀，来捡第一颗松果！"),
        ("tilt", "猜猜松果藏在哪只爪？"),
        ("nod", "一起数数今天的小宝贝？"),
    ),
    (
        ("heart", "早安，送你一朵露珠花。"),
        ("wink", "一起给小花起个名字吧？"),
        ("wave", "月亮升起来就和它招手吧。"),
    ),
    (
        ("stretch", "早啊，先转一转肩膀！"),
        ("dance", "跟我左摇右摆两下吧！"),
        ("nod", "肩膀放松，慢慢呼口气。"),
    ),
    (
        ("tilt", "早呀，我的眼睛先醒了。"),
        ("wink", "比比谁先眨眼，啊我输了。"),
        ("nap", "陪我把哈欠打完吧。"),
    ),
    (
        ("stretch", "早喵，肉垫打卡成功！"),
        ("nap", "摸鱼两分钟，我来放哨。"),
        ("wave", "收工喵，爪子也要下班！"),
    ),
    (
        ("joy", "早呀，两个小耶送给你！"),
        ("heart", "送你一朵暖黄的小花。"),
        ("hug", "一天辛苦啦，抱抱你。"),
    ),
)
_INVITES = (
    None,
    ("shy", "又到摸摸头的时间啦？"),
    ("hug", "还记得我们的抱抱吗？"),
    ("wave", "今天也来挥挥手吧！"),
    ("highfive", "老规矩，隔空击个掌？"),
    ("hug", "爪子准备好啦，碰个拳？"),
    ("dance", "老样子，一起来比耶！"),
)
_FRIENDS = (
    ("heart", "给你留了最大的松果！"),
    ("hug", "给老朋友一个软软的抱抱。"),
    ("highfive", "默契搭档，跟我击个掌！"),
    ("wink", "眨一次眼就算打过招呼。"),
    ("heart", "老搭档，分你半条小鱼。"),
    ("heart", "今天也给你留了一朵花。"),
)
_SCENES = {
    "laptop": ("stretch", "歇一小会儿，松松肩膀。"),
    "keyboard": ("stretch", "一起伸伸手，松松爪子！"),
    "book": ("tilt", "想不想换我讲个故事？"),
    "cup": ("nod", "我举起小杯子，干杯！"),
    "bottle": ("wink", "忙里偷闲，喝口水吧。"),
    "ball": ("joy", "球传给我，我来接！"),
    "plant": ("wave", "和小叶子一起摇一摇？"),
}


def _empty():
    # Only today's vote mask, total distinct days and two fading histograms
    # survive. A thousand taps in one sitting still count as one habit vote.
    return dict(
        count=0, days=0, day=0, mask=0, periods=[0] * 4, favorites=[0] * 6, mood=0, bucket=0
    )


def _integer(n, upper):
    return type(n) is int and 0 <= n <= upper


def _valid(pet):
    if type(pet) is not dict or pet.keys() != _empty().keys():
        return False
    for k, limit in (
        ("count", 10**9),
        ("days", 10**6),
        ("day", 10**7),
        ("mask", 1023),
        ("mood", 5),
        ("bucket", 10**9),
    ):
        if not _integer(pet[k], limit):
            return False
    for k, length in (("periods", 4), ("favorites", 6)):
        hist = pet[k]
        if type(hist) is not list or len(hist) != length or not all(_integer(i, 31) for i in hist):
            return False
    return True


def _vote(pet, key, i, offset):
    if not i:
        return
    bit = 1 << (offset + i - 1)
    if pet["mask"] & bit:
        return
    pet["mask"] |= bit
    hist = pet[key]
    if max(hist) >= 31:
        hist[:] = [n // 2 for n in hist]
    hist[i - 1] += 1


def _leader(hist):
    n = max(hist)
    return hist.index(n) + 1 if n >= 2 and hist.count(n) == 1 else 0


def _period(hour):
    if hour < 7 or hour >= 22:
        return 0
    return 1 if hour < 11 else 2 if hour < 14 else 3 if hour < 18 else 4


def _bond(pet):
    n, days = pet["count"], pet["days"]
    if n >= 50 and days >= 7:
        return 3
    if n >= 15 and days >= 3:
        return 2
    return int(n >= 4)


class Mind:
    """Observe on accepted interactions. Poll proactive() only on a free desktop."""

    def __init__(self, base, clock=time.monotonic, wall=time.time):
        self.clock, self.wall = clock, wall
        self.base = Path(base)
        self.path = self.base / "buddy-mind.json"
        raw = read(self.path)
        valid = (
            type(raw) is dict
            and type(raw.get("v")) is int
            and raw["v"] == 1
            and type(raw.get("pets")) is list
            and len(raw["pets"]) == len(_HELLO)
            and all(_valid(item) for item in raw["pets"])
        )
        self.pets = raw["pets"] if valid else [_empty() for _ in _HELLO]
        # Do not overwrite an unreadable, unrecognized or newer memory file.
        self.writable = valid or raw == {}
        self.dirty = False
        self._write_at = float("inf")
        now, wall_now = clock(), wall()
        self._mood_at = []
        for p in self.pets:
            age = int(wall_now // 300) - p["bucket"]
            self._mood_at.append(now - age * 300 if 0 <= age <= 3 else float("-inf"))
        self._last_event = [("", float("-inf")) for _ in _HELLO]
        self._next = now + 180
        self.skin = None
        self.select(0)

    def select(self, skin):
        """Also called on returning home, when Go progress may have changed."""
        selected = skin if _integer(skin, len(self.pets) - 1) else 0
        if self.skin != selected:
            # A deliberate change of companion is contact, but cannot bypass
            # the desktop-wide cooldown or carry a previous pet's wording.
            self._unanswered = self._turn = 0
            self._last_line = ""
            self.skin = selected
        self.clear_scene()
        self._taps = 0
        self._tap_at = float("-inf")
        self._next = max(self._next, self.clock() + 180)
        go = read(self.base / "pet.json")
        if type(go) is not dict:
            go = {"quiet": True}
        self._quiet = go.get("quiet", False) is not False or go.get("visible", True) is not True

        def number(key, default=0, limit=10**11):
            value = go.get(key, default)
            return value if _integer(value, limit) else default

        self._until = number("until")
        self._rest = number("rest")
        self._level = 1 + number("xp") // 50
        self._energy = number("energy", 85, 100)

    def clear_scene(self):
        self._scene = None
        self._scene_until = 0.0

    def observe(self, event):
        """Collect numeric votes. Faces, expressions and objects never earn points."""
        if type(event) is not str:
            return
        now = self.clock()
        if event in _SCENES:
            self._scene = _SCENES[event]
            self._scene_until = now + 120
            self._next = max(self._next, now + 30)
            return
        if event not in _INTERACTIONS:
            return
        self._unanswered = 0
        self._next = max(self._next, now + 60)
        if event == "pat":
            self._taps = self._taps + 1 if now - self._tap_at < 1.2 else 1
            self._tap_at = now
        else:
            self._taps = 0
        p = self.pets[self.skin]
        # This models the pet's own state, never the human's emotions.
        mood = (
            4
            if self._taps >= 4
            else 5
            if event == "point"
            else 2
            if event in ("victory", "palm", "fist")
            else 1
        )
        prev, then = self._last_event[self.skin]
        accepted = now - then >= (8 if event == prev else 2)
        if not accepted and p["mood"] == mood:
            return
        epoch = self.wall()
        p["mood"] = mood
        p["bucket"] = int(epoch // 300) if epoch >= 1600000000 else 0
        self._mood_at[self.skin] = now
        if accepted:
            self._last_event[self.skin] = (event, now)
            p["count"] = min(p["count"] + 1, 10**9)
            if epoch >= 1600000000:
                local = time.localtime(epoch)
                day = local.tm_year * 512 + local.tm_yday
                if day > p["day"]:
                    p.update(day=day, mask=0, days=min(p["days"] + 1, 10**6))
                if day == p["day"]:
                    _vote(p, "periods", _period(local.tm_hour), 0)
                    _vote(p, "favorites", _INTERACTIONS[event], 4)
        if not self.dirty:
            self.dirty = True
            self._write_at = now + 60

    def flush(self):
        """Coalesce edits and never write idle decay to the card."""
        if not self.dirty:
            return True
        self._write_at = self.clock() + 300
        if not self.writable:
            return False
        try:
            save(self.path, dict(v=1, pets=self.pets))
        except OSError:
            return False
        self.dirty = False
        self._write_at = float("inf")
        return True

    def forget(self):
        """Forget only this pet. A failed save must not report a successful reset."""
        old = self.pets[self.skin]
        self.pets[self.skin] = _empty()
        dirty = self.dirty
        self.dirty = True
        if not self.flush():
            self.pets[self.skin] = old
            self.dirty = dirty
            if not dirty:
                self._write_at = float("inf")
            return False
        self._last_event[self.skin] = ("", float("-inf"))
        self._mood_at[self.skin] = float("-inf")
        self._turn = self._unanswered = 0
        self._last_line = ""
        self.select(self.skin)
        return True

    def _state(self):
        p = self.pets[self.skin]
        now = self.clock()
        epoch = self.wall()
        slot = _period(time.localtime(epoch).tm_hour) if epoch >= 1600000000 else 0
        quiet = self._quiet or not slot or epoch < max(self._rest, self._until)
        age = now - self._mood_at[self.skin]
        mood = p["mood"]
        if 0 <= age < 900 and mood in (1, 2):
            mood = 2 if mood == 2 and age < 180 else 1
        elif mood == 4 and 0 <= age < 90:
            mood = 4
        elif (mood == 5 and 0 <= age < 240) or now < self._scene_until:
            mood = 5
        else:
            mood = 3 if not slot or epoch < self._rest or self._energy < 15 else 0
        return (
            slot,
            quiet,
            dict(
                mood=mood,
                bond=_bond(p),
                period=_leader(p["periods"]),
                favorite=_leader(p["favorites"]),
            ),
        )

    def context(self):
        """Optional opt-in wire format. Never include counts, timestamps or labels."""
        return self._state()[2]

    def summary(self):
        _, quiet, ctx = self._state()
        p = self.pets[self.skin]
        period = PERIODS[ctx["period"]]
        favorite = FAVORITES[ctx["favorite"]]
        habit = (
            (period or "爱") + favorite if favorite else period + "常来" if period else "还在熟悉"
        )
        return dict(
            mood=MOODS[ctx["mood"]],
            bond=BONDS[ctx["bond"]],
            level=self._level,
            count=p["count"],
            habit=habit,
            days=p["days"],
            quiet=quiet,
        )

    def proactive(self):
        """Return a single local suggestion. No queue, RPC, sensor or audio access."""
        now = self.clock()
        if now >= self._write_at:
            self.flush()
        if now < self._next or self._unanswered >= 2:
            return
        if now - self._next > 600:  # returning from suspend, never catch up
            self._next = now + 180
            return
        slot, quiet, ctx = self._state()
        if quiet:
            self._next = now + 300
            return
        self._next = now + 900
        self._unanswered += 1
        self._turn += 1
        hello = _HELLO[self.skin][0 if slot == 1 else 2 if slot == 4 else 1]
        idea = hello
        if self._scene and now < self._scene_until:
            idea = self._scene
        elif ctx["mood"] == 4:
            idea = ("shy", "下次请轻轻摸摸我呀。")
        elif ctx["mood"] == 3:
            idea = ("nap", "我去打个小盹儿啦。")
        elif ctx["favorite"] and ctx["period"] in (0, slot) and self._turn % 2:
            idea = _INVITES[ctx["favorite"]]
        elif ctx["bond"] and self._turn % 2 == 0:
            idea = _FRIENDS[self.skin]
        elif ctx["mood"] == 2:
            idea = ("dance", "再陪我跳两下吧！")
        if idea[1] == self._last_line:
            idea = hello if idea != hello else ("stretch", "陪我伸个懒腰吧！")
        self._last_line = idea[1]
        self.clear_scene()
        return ("proactive", *idea)
