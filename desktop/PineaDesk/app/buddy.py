"""Desktop-only companion. Perception, replies and display have separate lifetimes."""

import random
import time
from buddy_cat import NAMES, YUEXIN, NAIWA, get_skin
from buddy_io import (
    Camera,
    Reply,
    Voice,
    Budget,
    MediaBusy,
    MediaLease,
    UI,
    STATE,
    BUSY,
    read,
    save,
)
from buddy_io import LIVE_SECONDS, CALL_POSES, VOICE_ERRORS, voice_notice
from buddy_mind import Mind
from pacing import snapshot

HANDS = {"wave", "palm", "thumb", "victory", "point", "ok", "fist"}
GESTURES = HANDS | {"smile"}
WAVE_HOLD = 1.10  # A reversal is fleeting. Keep its label readable between frames.
WAVE_GAP = 1.45
REACTION = {
    "face": "wave",
    "smile": "wink",
    "wave": "wave",
    "palm": "highfive",
    "thumb": "heart",
    "victory": "dance",
    "point": "tilt",
    "ok": "nod",
    "fist": "hug",
    "cup": "nod",
    "bottle": "nod",
    "book": "tilt",
    "phone": "surprise",
    "laptop": "stretch",
    "keyboard": "dance",
    "mouse": "tilt",
    "clock": "wink",
    "banana": "tilt",
    "apple": "heart",
    "dog": "surprise",
    "cat": "wave",
    "plant": "stretch",
    "ball": "dance",
    "scissors": "surprise",
    "umbrella": "shy",
}
PATS = (
    ("tilt", "摸摸头，来击个掌？"),
    ("angry", "哼，胡须都揉乱啦！"),
    ("wink", "眨一下，这是暗号。"),
    ("heart", "送你一颗小心心！"),
    ("dance", "一二，一二，跳起来！"),
    ("hug", "给你一个抱抱！"),
    ("shy", "耳朵有点热。"),
    ("stretch", "一起伸个懒腰吧！"),
    ("surprise", "咦，你发现我啦！"),
    ("wave", "来，挥挥小爪！"),
)
PET_PATS = {
    YUEXIN: (
        ("stretch", "举爪！今天准点下班。"),
        ("joy", "叮！小鱼干到账啦。"),
        ("nap", "趴一会儿，替我看着鱼。"),
        ("play", "抓到今天的加餐啦！"),
        ("highfive", "肉垫盖章，批准休息。"),
        ("dance", "下班舞，跟我跳！"),
        ("shy", "耳朵都被你摸热啦。"),
        ("eat", "这一口，算加班费。"),
        ("wink", "悄悄分你一条鱼。"),
        ("sleep", "再睡五分钟，喵。"),
    ),
    NAIWA: (
        ("joy", "耶！两只手都给你比。"),
        ("heart", "今天的花，送给你。"),
        ("nap", "躺好啦，陪你歇一会儿。"),
        ("hug", "给你一个软乎乎的抱抱！"),
        ("wave", "圆滚滚地来报到！"),
        ("shy", "我把笑藏起来啦。"),
        ("dance", "左摇一下，右摇一下。"),
        ("tilt", "嗯？在叫我呀？"),
        ("surprise", "咦，你又找到我啦！"),
        ("sleep", "安静一会儿，晚安。"),
    ),
}
SKIN_KEYS = tuple("skin" + str(i) for i in range(len(NAMES)))
GESTURE_TIME = 1.05
LOCAL = {
    "face": "嗨，来碰个拳吧！",
    "smile": "嘻嘻，我也笑了！",
    "wave": "小爪子也挥起来啦！",
    "palm": "啪！隔空击掌成功！",
    "thumb": "被夸得尾巴翘起来啦！",
    "victory": "耶！和你一起庆祝！",
    "point": "你指哪儿？我也想看看。",
    "ok": "好哒，小爪也比个圈！",
    "fist": "咚！碰拳成功。",
    "cup": "碰杯！我喝一口松露茶。",
    "bottle": "补水时间到，一起喝一口？",
    "book": "翻一页吧，我陪你读。",
    "phone": "口袋里的小窗亮起来了吗？",
    "laptop": "歇一小会儿，伸个懒腰吧。",
    "keyboard": "哒哒哒，我也想弹键盘！",
    "mouse": "这只小鼠会吃松子吗？",
    "clock": "滴答滴答，我来陪你数秒。",
    "banana": "像不像一弯小月亮？",
    "apple": "一颗苹果，分我一小口？",
    "dog": "汪！好像有新朋友！",
    "cat": "喵？我也会轻轻走路。",
    "plant": "小叶子，今天长高了吗？",
    "ball": "滚过来，我接住！",
    "scissors": "要一起剪朵窗花吗？",
    "umbrella": "雨滴落在伞上是什么声音？",
}


class LiveCaption:
    """Only the current line lives in RAM. No memory, chat or event history."""

    def __init__(self):
        self.revision = 0
        self.clear()

    def clear(self):
        self.speaker = "pet"
        self.text = ""
        self.until = 0.0
        self.revision += 1

    def update(self, now, status, snapshot):
        if status == "interrupted":
            if self.text:
                self.clear()
            return
        if isinstance(snapshot, tuple) and len(snapshot) == 2:
            who, line = snapshot
            if who in ("pet", "user") and isinstance(line, str):
                if not line:
                    self.clear()
                    return
                if (who, line) != (self.speaker, self.text):
                    self.speaker, self.text = who, line
                    self.revision += 1
                self.until = now + 8.0
        if self.text:
            # A long answer can arrive before its last audio chunks.
            if self.speaker == "pet" and status == "speaking":
                self.until = now + 8.0
            if now >= self.until:
                self.clear()


class CallMotion:
    """One transient reply cue, independent of camera cadence and desktop taps."""

    def __init__(self):
        self.reset(0)

    def reset(self, now):
        self.changed = self.cue_at = now
        self.status = self.cue = ""

    def update(self, status, cue, now):
        if status != self.status:
            self.status = status
            self.changed = now
        if status == "interrupted":
            self.cue = ""
        elif isinstance(cue, str) and cue in CALL_POSES:
            self.cue = cue
            self.cue_at = now

    def sample(self, now):
        elapsed = max(0.0, now - self.changed)
        phase = max(0.0, now - self.cue_at)
        if self.cue and phase < 1.12:
            # A text delta can precede or follow its audio. Let the action
            # finish even if speech ends in the same poll cycle.
            return self.cue, min(7, int(phase * 8 / 1.12))
        frame = int(elapsed * 8) % 8
        if self.status == "speaking":
            return "talk", frame
        if self.status == "interrupted" and elapsed < 1:
            return "surprise", frame
        if self.status in ("connecting", "preparing"):
            return "tilt", int(elapsed * 5) % 8
        if not self.status and elapsed < 1:
            return "wave", frame
        if self.status == "listening" and elapsed < 1:
            return "nod", frame
        # Gentle motion while waiting. Ignore dropped preview frames.
        phase = elapsed % 9
        if 3 <= phase < 3.38:
            return "blink", min(7, int((phase - 3) * 21))
        if 6 <= phase < 7.25:
            return "tilt", min(7, int((phase - 6) * 6.4))
        return "idle", int(elapsed * 4) % 8


class Buddy:
    def __init__(
        self,
        base=UI,
        *,
        camera=Camera,
        reply=Reply,
        voice=Voice,
        clock=time.monotonic,
        health=snapshot,
    ):
        self.base = base
        self.clock = clock
        self.health = health
        self.make_camera = camera
        self.make_reply = reply
        self.make_voice = voice
        self.mind = Mind(base, clock=clock)
        self.share_file = base / "buddy-sharing.json"
        consent = read(self.share_file)
        self.share = (
            type(consent) is dict and set(consent) == {"summary"} and consent["summary"] is True
        )
        self.sheet = self.notice = self.audio_status = self.spoken = ""
        self.frozen = self.audio = None
        self.deadline = self.next_idle = 0
        self.live_until = 0
        self.call_motion = CallMotion()
        self.caption = LiveCaption()
        self.last_line = ""
        self.deferred_pose = "joy"
        self.config = base / "buddy.json"
        pref = read(self.config)
        value = pref.get("mode") if isinstance(pref, dict) else None
        self.mode = value if value in ("local", "cloud") else "off"
        self.budget = Budget(base)
        self.opened = self.lens_request = False
        self.previewing = False
        self.preview_seq = None
        self.preview_until = 0
        self.panel_hand = ""
        self.panel_until = 0
        self.clear_waves()
        self.sensor = self.pending = self.contact = None
        self.closing = None
        self.waiting_on = None
        self.recover_at = 0
        self.deferred = ""
        self.message = ""
        self.source = "local"
        self.status = "off" if self.mode == "off" else "starting"
        self.retry = self.clock() + 1.6
        self.check = self.ready_at = self.reward_at = self.expire = self.jump = self.show_after = 0
        self.failures = 0
        self.last_frame = None
        self.last_seen = {}
        self.sent = {}
        self.invite = None
        self.pose = "idle"
        self.pat_index = 0
        self.pat_until = 0
        self.skin_error = False
        self.idle_due = self.clock() + random.uniform(5, 9)
        self.idle_count = 0
        self.refresh_pet()
        if base == UI:
            MediaLease().recover()

    def refresh_pet(self):
        d = read(self.base / "pet.json")
        default = d.get("skin", 0) if isinstance(d, dict) else 0
        if type(default) is not int or not 0 <= default < len(NAMES):
            default = 0
        self.skin = get_skin(self.base / "pet-skin.json", default)
        self.mind.select(self.skin)
        self.last_line = ""
        self.skin_stale = False

    def cancel(self):
        if self.pending is not None:
            self.pending.close()
            self.pending = None
        self.deferred = ""

    def stop(self, background=False):
        self.mind.clear_scene()
        if self.sheet:
            self.dismiss()
        self.cancel()
        self.previewing = False
        self.preview_seq = None
        self.panel_hand = ""
        self.clear_waves()
        sensor, self.sensor = self.sensor, None
        if sensor is not None:
            if background:
                # Disconnect before launch. The shared media lock remains held
                # until the camera exits, even during a warm chat transition.
                import threading

                sensor.sock.close()
                self.closing = threading.Thread(target=sensor.close, daemon=True)
                try:
                    self.closing.start()
                except RuntimeError:
                    self.closing = None
                    sensor.close()
            else:
                sensor.close()
        if self.closing and not background:
            self.closing.join()
            self.closing = None

    def leave(self, background=False):
        self.stop(background)
        self.mind.flush()
        self.waiting_on = None
        self.lens_request = False
        self.opened = False
        self.contact = self.invite = self.last_frame = None
        self.message = ""
        self.last_line = ""
        self.skin_stale = True
        self.jump = self.pat_until = 0
        self.retry = self.clock() + 1.4
        self.check = 0
        self.status = "off" if self.mode == "off" else "starting"

    def say(self, text, now, source="local", pose="joy"):
        self.message = text
        if source == "cloud":
            self.last_line = text
        self.source = source
        self.expire = now + 7
        self.pose = pose
        self.jump = now + GESTURE_TIME
        self.idle_due = now + random.uniform(5, 9)

    def animation(self, now):
        """A one-shot gesture runs on the monotonic clock. Never queue missed frames."""
        # The desktop owns poses and touches. The sensor owns observations only.
        if self.opened:
            return "idle", 0
        if now >= self.idle_due:
            self.idle_count += 1
            self.pose = (
                random.choice(("tilt", "wave", "stretch", "nod"))
                if self.idle_count % 3 == 0
                else "blink"
            )
            self.jump = now + (0.32 if self.pose == "blink" else GESTURE_TIME)
            self.idle_due = now + random.uniform(5, 9)
        if now >= self.jump:
            return "idle", 0
        if self.pose == "blink":
            # Only three changed frames on a quiet desktop.
            return "blink", (2, 3, 5)[min(2, max(0, int((now - self.jump + 0.32) * 3 / 0.32)))]
        return self.pose, min(7, max(0, int((now - self.jump + GESTURE_TIME) * 8 / GESTURE_TIME)))

    def hand_now(self, now):
        if self.status != "on" or self.sensor is None:
            return ""
        hand = getattr(self.sensor, "hand", "")
        stamp = getattr(self.sensor, "hand_at", None)
        if (
            isinstance(hand, str)
            and (hand in HANDS or hand in ("hand", "partial"))
            and isinstance(stamp, (int, float))
            and 0 <= now - stamp <= 0.85
        ):
            return hand
        return ""

    def clear_waves(self):
        self.wave_at = float("-inf")
        self.waves = 0

    def displayed_hand(self, now):
        # A motion label can outlast the raw observation. It is never used
        # to grant a reward, complete an invitation or initiate a cloud call.
        if self.status != "on":
            return ""
        if now - self.wave_at < WAVE_HOLD:
            return "wave"
        hand = self.hand_now(now)
        if self.opened and now < self.panel_until and not hand:
            return self.panel_hand
        return hand

    def sync_preview(self):
        # The camera starts with preview disabled. Never send frames to the
        # desktop during normal use, even if a hardware key closed the panel.
        want = self.opened and self.sheet in ("", "talk", "live")
        if self.status != "on" or self.previewing == want:
            return
        setter = getattr(self.sensor, "set_preview", None)
        if callable(setter):
            if setter(want) is False:
                return
            self.previewing = want
            self.preview_seq = None

    def pat(self, now, hug=False):
        self.cancel()
        self.mind.observe("hug" if hug else "pat")
        ready = self.status == "on" and self.sensor is not None and self.mode != "off"
        self.invite = ("palm", now + 12) if ready and not hug else None
        hand = self.hand_now(now) if ready else ""
        if hand != "wave":
            self.clear_waves()
        if now >= self.pat_until:
            self.pat_index = 0
        if hug:
            self.say("抱紧你啦！", now, "touch", "hug")
        elif hand in HANDS:
            self.react(hand, now, replay=True)
        else:
            actions = PET_PATS.get(self.skin, PATS)
            pose, text = actions[self.pat_index % len(actions)]
            if actions is PATS and not ready and self.pat_index == 0:
                text = "摸摸头，真舒服呀！"
            self.say(text, now, "touch", pose)
            self.pat_index = (self.pat_index + 1) % len(actions)
        self.pat_until = now + 4

    def pause_sensor(self):
        # A failed retry must not erase a just-started local reaction.
        self.stop()
        self.invite = None
        if self.source != "touch":
            self.message = ""
            self.jump = 0

    def choose(self, action):
        now = self.clock()
        if self.sheet:
            self.sheet_action(action, now)
            self.last_frame = None
            return
        if action == "open":
            self.opened = True
            self.skin_error = False
            self.panel_hand = ""
        elif self.opened and action in ("memory", "scene", "say", "talk"):
            self.start_sheet(action, now)
        elif self.opened and action in SKIN_KEYS:
            from buddy_cat import set_skin

            selected = SKIN_KEYS.index(action)
            # Go can be suspended while we are active. Only write the explicit
            # shared preference, never its potentially older stats or pet.json.
            self.skin_error = False
            if selected != self.skin:
                if set_skin(self.base / "pet-skin.json", selected):
                    self.skin = selected
                    self.mind.select(selected)
                    self.last_line = ""
                    self.pat_index = self.pat_until = self.jump = 0
                    self.message = ""
                    self.invite = None
                    self.cancel()
                else:
                    self.skin_error = True
        elif action == "close":
            self.opened = False
            hand = self.displayed_hand(now)
            if hand in HANDS:
                self.react(hand, now, replay=True)
        elif action in ("hello", "hug"):
            self.pat(now, action == "hug")
        elif action in ("off", "cloud", "local"):
            self.last_line = ""
            self.opened = False
            self.cancel()
            self.clear_waves()
            self.mode = action
            self.invite = None
            self.lens_request = False
            self.waiting_on = None
            self.recover_at = 0
            self.message = ""
            if action == "off":
                self.leave()
                self.say("镜头已关，来摸摸我！", self.clock(), "touch", "wave")
            elif not self.sensor:
                self.failures = 0
                self.retry = self.check = 0
                self.status = "starting"
            try:
                save(self.config, {"mode": action})
            except OSError:
                self.mode = "off"
                self.leave()
                self.say("保存失败，暂用离线互动", self.clock(), "touch", "tilt")
        self.last_frame = None

    def intercept(self, x, y, down):
        """Consume a whole contact from first press to lift, including off-target drags."""
        from buddy_ui import hit, sheet_hit

        now = self.clock()
        if self.contact is not None:
            action, a, b, start = self.contact
            if abs(x - a) + abs(y - b) > 34 and down:
                self.contact = (None, a, b, start)
                action = None
            if down:
                if action == "open" and now - start >= 0.7 and self.mode != "off":
                    self.choose("off")
                    self.contact = (None, a, b, start)
            else:
                self.contact = None
                if action == "open" and now - start >= 0.7 and self.mode != "off":
                    self.choose("off")
                elif action in ("hello", "pat") and now - start >= 0.7:
                    if action == "hello" and self.status == "on" and self.mode != "off":
                        self.lens_request = True
                    else:
                        self.choose("hug")
                elif action == "pat":
                    self.choose("hello")
                elif action:
                    self.choose(action)
            return True
        if down:
            target = sheet_hit(x, y, self.sheet) if self.sheet else hit(x, y, self.opened)
            # Remember the state at first contact. A camera becoming ready
            # mid-hug must not turn the same hold into a screen assistant.
            if target == "hello" and (self.mode == "off" or self.status != "on"):
                target = "pat"
            if target or self.opened:
                self.contact = (target, x, y, now)
                return True
        return self.opened

    def reward(self, now):
        # Go owns pet.json. Only a cumulative counter crosses app lifetimes.
        if now < self.reward_at:
            return
        self.reward_at = now + 120
        path = self.base / "buddy-points.json"
        data = read(path)
        if not isinstance(data, dict):
            return
        n = data.get("total", 0)
        if type(n) is int and 0 <= n < 10**9:
            try:
                save(path, {"total": n + 1})
            except OSError:
                pass

    def react(self, event, now, *, replay=False):
        if event not in LOCAL or self.status != "on" or self.mode == "off":
            return
        invited = self.invite and event == self.invite[0] and self.invite[1] >= now
        if event == "wave" and not replay:
            gap = now - self.wave_at
            if gap < 0.22:
                return
            self.waves = min(99, self.waves + 1) if gap <= WAVE_GAP else 1
            self.wave_at = now
        elif event in GESTURES and event != "wave":
            if (
                not replay
                and not invited
                and event in ("palm", "smile")
                and now - self.wave_at < WAVE_HOLD
            ):
                return
            self.clear_waves()
        if self.opened:
            # A local alignment check must not call MAP or grant rewards.
            if event in HANDS:
                self.panel_hand = event
                self.panel_until = now + 0.85
            return
        gesture = event in GESTURES
        if (
            event != "wave"
            and not replay
            and not invited
            and now - self.last_seen.get(event, -10000) < (1.5 if gesture else 60)
        ):
            return
        if self.message and now < self.expire and not gesture:
            return
        if event == "smile" and self.invite and self.invite[1] > now:
            return
        if not replay:
            self.last_seen[event] = now
        if event == "wave" and self.waves > 1 and not replay:
            # Renew the local animation on each distinct wave. Share the
            # first wave's reward and reply, without cancelling it mid-flight.
            self.say(LOCAL["wave"], now, pose="wave")
            self.show_after = max(self.show_after, now + WAVE_HOLD)
            return
        self.cancel()
        text = LOCAL[event]
        if invited:
            text = "碰拳成功！默契加一。" if event == "fist" else "啪！接住你的小爪啦！"
            self.invite = None
        elif event == "face":
            self.invite = ("fist", now + 12)
        elif gesture:
            self.invite = None
        self.say(text, now, pose=REACTION[event])
        if replay:
            return
        if event != "face":
            self.mind.observe(event)
        if gesture:
            self.reward(now)
        # No face presence events or inferred identity leave the device.
        # Keep the initial background (e.g. a keyboard) from consuming credits.
        if self.mode != "cloud" or event == "face" or (not gesture and now - self.ready_at < 4):
            return
        self.request(event, now)

    def request(self, event, now, image=None):
        if self.mode != "cloud" or event == "face" or self.pending is not None:
            return False
        if image is None and now - self.sent.get(event, -10000) < 90:
            return False
        request = {"event": event, "skin": self.skin}
        if self.share:
            request["memory"] = self.mind.context()
        if image is not None:
            request["image"] = image
        if not self.budget.reserve(manual=image is not None):
            return False
        self.sent[event] = now
        self.show_after = now + (0 if image else 1.6)
        try:
            self.pending = self.make_reply(request, now)
        except (OSError, ValueError):
            return False
        return True

    def reply_tick(self, now):
        if self.pending:
            try:
                line = self.pending.poll(now)
            except (ValueError, OSError):
                line = ""
            if line is not None:
                self.deferred_pose = getattr(self.pending, "pose", "joy")
                self.cancel()
                if self.sheet == "sending":
                    if not line:
                        self.info("这次没看清，请稍后重试")
                        return
                    self.dismiss()
                    self.opened = False
                self.deferred = line
        if self.deferred and now >= self.show_after:
            self.say(self.deferred, now, "cloud", self.deferred_pose)
            self.deferred = ""

    def dismiss(self):
        self.call_motion.reset(0)
        self.caption.clear()
        if self.sheet in ("talk", "live"):
            from buddy_ui import _clear_call

            _clear_call()
        if self.sheet == "sending":
            self.cancel()
        if self.audio is not None:
            self.audio.close()
            self.audio = None
        if self.sheet == "live" and self.sensor is not None:
            if not self.sensor.set_video(False, self.clock()):
                # Never leave capture in video mode after a failed stop command.
                self.sensor.close()
                self.sensor = None
                self.previewing = False
                self.status = "starting"
            self.panel_hand = ""
            self.clear_waves()
        self.live_until = 0
        self.sheet = self.notice = self.audio_status = self.spoken = ""
        self.frozen = self.last_frame = None
        self.deadline = 0

    def info(self, text):
        self.dismiss()
        self.sheet = "note"
        self.notice = text

    def start_sheet(self, action, now):
        # Never re-use an old preview or any dialogue history for manual requests.
        self.cancel()
        if action != "memory" and self.mode != "cloud":
            self.info("请先选择云端陪伴")
            return
        if action == "scene":
            rgb = getattr(self.sensor, "preview", None)
            if (
                not self.previewing
                or self.status != "on"
                or now >= self.preview_until
                or not isinstance(rgb, bytes)
                or len(rgb) != 192 * 144 * 3
            ):
                self.info("请等预览出现，再点看一眼")
                return
            self.frozen = rgb
            self.deadline = now + 15
        if action == "say":
            self.spoken = (
                self.last_line
                or (
                    "摸摸我的头，一起出发吧！",
                    "今天一起跳一跳吧！",
                    "去窗边看看小叶子吧！",
                    "小爪准备好，来击掌吧！",
                    "今天准点下班，小鱼干归我！",
                    "送你一朵花，给你一个抱抱！",
                )[self.skin]
            )
        if action == "talk":
            self.call_motion.reset(now)
            self.caption.clear()
        self.sheet = action

    def sheet_action(self, action, now):
        sheet = self.sheet
        if action == "back":
            if sheet == "live" and self.live_until:
                self.mind.observe("voice")
            self.dismiss()
            return
        if action == "interrupt" and sheet == "live":
            if self.audio and self.live_until and self.audio.interrupt():
                self.audio_status = "interrupted"
                self.call_motion.update("interrupted", None, now)
                self.caption.clear()
            return
        if sheet == "memory" and action == "clear":
            self.sheet = "forget"
            self.deadline = now + 0.55
            return
        if sheet == "memory" and action == "share":
            try:
                save(self.share_file, {"summary": not self.share})
            except OSError:
                self.info("设置保存失败")
                return
            self.share = not self.share
            return
        if action != "approve":
            return
        if sheet == "forget":
            if now < self.deadline:
                return
            self.last_line = ""
            self.message = ""
            self.info("这只伙伴的本地记忆已清除" if self.mind.forget() else "清除失败，请检查存储")
            return
        if self.mode != "cloud" or sheet not in ("scene", "say", "talk"):
            return
        if not self.budget.remaining():
            self.info("这一小时的陪伴次数已用完")
            return
        if sheet == "scene":
            if now >= self.deadline or self.frozen is None:
                self.info("预览已过期，请重新选择")
                return
            import base64, io
            from PIL import Image

            try:
                stream = io.BytesIO()
                Image.frombytes("RGB", (192, 144), self.frozen).save(stream, "JPEG", quality=86)
                self.frozen = None
                sent = self.request(
                    "scene", now, base64.b64encode(stream.getvalue()).decode("ascii")
                )
            except (OSError, ValueError):
                sent = False
            if sent:
                self.sheet = "sending"
            else:
                self.info("发送失败，请稍后再试")
            return
        if sheet == "talk":
            # No camera restart, no second media lease. The input worker only
            # exposes new JPEGs starting after this per-session confirmation.
            if (
                self.status != "on"
                or self.sensor is None
                or not self.previewing
                or not getattr(self.sensor, "preview", None)
                or now >= self.preview_until
                or (STATE / "buddy-pause").exists()
                or not self.sensor.set_video(True, now)
            ):
                self.info("请等本地预览出现，再开始对话")
                return
            self.sheet = "live"
            self.audio_status = "preparing"
            self.call_motion.update("preparing", None, now)
            self.live_until = 0
            self.deadline = now + 3.5
            self.invite = None
            self.clear_waves()
            self.mind.clear_scene()
            return
        # TTS still releases the camera and uses a separate playback lease.
        text = self.spoken
        self.stop(background=True)
        self.spoken = text
        self.status = "starting"
        self.retry = 0
        self.check = 0
        self.waiting_on = None
        self.sheet = "reading"
        self.audio_status = "preparing"
        self.deadline = now + 5

    def audio_tick(self, now):
        if not self.opened or self.mode != "cloud" or (STATE / "buddy-pause").exists():
            self.dismiss()
            return
        try:
            video = self.sheet == "live"
            packet = None
            if video:
                if self.live_until and now >= self.live_until:
                    self.mind.observe("voice")
                    self.info("实时对话已结束")
                    return
                packet = self.sensor.take_video()
                if self.audio is None and not packet:
                    if now >= self.deadline:
                        self.info("未收到新画面，已取消连接")
                    return
                if not packet and now - self.sensor.video_at > 2:
                    self.info("镜头已中断，已结束对话")
                    return
            if self.audio is None:
                if now >= self.deadline:
                    self.info("设备忙，请稍后再试")
                    return
                if self.closing and self.closing.is_alive():
                    return
                self.closing = None
                if not self.budget.reserve(manual=True):
                    self.info("暂时无法使用云端语音")
                    return
                self.audio = self.make_voice(
                    "talk" if video else "say", self.skin, self.spoken, now
                )
            self.audio_status = self.audio.poll(now)
            if video and self.audio_status in (
                "preparing",
                "connecting",
                "listening",
                "speaking",
                "interrupted",
            ):
                self.call_motion.update(self.audio_status, self.audio.take_pose(), now)
                self.caption.update(now, self.audio_status, self.audio.take_caption())
                # Read terminal states before trying to send to a closed socket.
                if packet:
                    try:
                        self.audio.submit(packet)
                    except (BrokenPipeError, ConnectionResetError):
                        self.audio_status = self.audio.poll(now)
                        if self.audio_status not in VOICE_ERRORS and self.audio_status not in (
                            "session_timeout",
                            "camera_error",
                            "done",
                        ):
                            self.audio_status = "service_error"
            if video and not self.live_until and self.audio_status in ("listening", "speaking"):
                self.live_until = now + LIVE_SECONDS
            if self.audio_status == "done":
                self.mind.observe("voice")
                self.info("实时对话已结束" if self.sheet == "live" else "朗读结束")
            elif self.audio_status == "camera_error":
                self.info("镜头已中断，已结束对话")
            elif self.audio_status in VOICE_ERRORS:
                self.info(voice_notice(self.audio_status))
            elif self.audio_status == "session_timeout":
                self.info("云端会话已超时，可重新开始")
            elif self.audio_status == "service_error":
                self.info("模型连接失败，请稍后再试")
            elif self.audio_status == "error":
                self.info("语音连接失败，请稍后再试")
        except (ValueError, OSError, RuntimeError):
            self.info("语音设备暂时不可用")

    def idle_tick(self, now):
        if now < self.next_idle:
            return
        self.next_idle = now + 1
        if (
            self.opened
            or self.pending
            or self.deferred
            or now < max(self.jump, self.expire)
            or self.contact
            or self.closing
            or self.status not in ("off", "on")
        ):
            return
        proposal = self.mind.proactive()
        if proposal:
            event, pose, text = proposal
            self.say(text, now, pose=pose)
            if self.mode == "cloud":
                self.request(event, now)

    def tick(self):
        now = self.clock()
        if self.skin_stale:
            self.refresh_pet()
        if self.sheet and not self.opened:
            self.dismiss()
        if self.sheet == "reading":
            self.audio_tick(now)
            return
        if self.sheet == "live" and (
            self.sensor is None or self.mode != "cloud" or (STATE / "buddy-pause").exists()
        ):
            self.dismiss()
            self.check = 0
        if self.sheet == "scene" and now >= self.deadline:
            self.info("预览已过期，请重新选择")
        self.idle_tick(now)
        if self.mode == "off":
            return
        if self.closing:
            if self.closing.is_alive():
                return
            self.closing = None
        if now < self.retry:
            return
        try:
            # Contention is normal during chat / maintenance. While blocked,
            # only stat its marker. Don't reload libraries, recheck assets or
            # count it as a sensor failure. O_EXCL still arbitrates races.
            if self.waiting_on is not None:
                # An explicit retry also clears waiting_on. For a long wait
                # check our own lease infrequently, including renderer crashes.
                if self.waiting_on == BUSY and self.base == UI and now >= self.recover_at:
                    self.recover_at = now + 10
                    MediaLease().recover()
                try:
                    self.waiting_on.lstat()
                except FileNotFoundError:
                    self.waiting_on = None
                    self.check = 0
                else:
                    self.status = "busy"
                    self.retry = now + 0.4
                    return
            if now >= self.check:
                self.check = now + 3
                stats = self.health()
                hot = (stats.get("celsius") or 0) >= (64 if self.status == "warm" else 71)
                low = (stats.get("available") or 0) < (118 if self.sensor else 167)
                pause = STATE / "buddy-pause"
                if hot or low or pause.exists():
                    self.pause_sensor()
                    self.status = "warm" if hot else "low" if low else "busy"
                    if self.status == "busy":
                        self.waiting_on = pause
                        self.retry = now + 0.4
                    else:
                        self.retry = now + 5
                    return
            if not self.sensor:
                self.status = "starting"
                self.sensor = self.make_camera(now)
            event = self.sensor.poll(now)
            if self.sensor.ready and self.status != "on":
                self.ready_at = now
                self.status = "on"
                self.failures = 0
            self.sync_preview()
            if self.sheet == "live":
                self.audio_tick(now)
                return
            if event:
                self.react(event, now)
            if (
                not self.opened
                and self.invite
                and now <= self.invite[1]
                and self.hand_now(now) == self.invite[0]
            ):
                self.react(self.invite[0], now, replay=True)
            self.reply_tick(now)
        except (ValueError, OSError, RuntimeError) as ex:
            self.pause_sensor()
            if isinstance(ex, MediaBusy):
                self.waiting_on = ex.path
                self.recover_at = now + 10
                self.status = "busy"
                self.retry = now + 0.4
                return
            self.failures = min(5, self.failures + 1)
            self.status = "busy" if isinstance(ex, FileExistsError) else "error"
            self.retry = now + (4 if self.status == "busy" else min(90, 2**self.failures * 2))

    def picture(self, base, *, packed=False):
        from buddy_ui import render, detail, mic_key

        now = self.clock()
        if now >= self.expire:
            self.message = ""
        hand = self.displayed_hand(now)
        waves = self.waves if hand == "wave" and now - self.wave_at < WAVE_HOLD else 0
        preview = seq = None
        if self.opened and self.status == "on" and self.previewing:
            seq = getattr(self.sensor, "preview_id", None)
            if seq != self.preview_seq:
                self.preview_seq = seq
                self.preview_until = now + 1.5
            if now < self.preview_until:
                preview = getattr(self.sensor, "preview", None)
        if self.opened and self.sheet:
            video = self.sheet in ("talk", "live")
            left = (
                max(0, min(LIVE_SECONDS, int(self.live_until - now + 0.999)))
                if self.live_until
                else LIVE_SECONDS
            )
            motion = self.call_motion.sample(now) if video else ("idle", 0)
            meter = None
            heading = self.audio_status
            if self.sheet == "live" and self.audio:
                read = getattr(self.audio, "mic_status", None)
                if read:
                    meter = read(now)
                cut = getattr(self.audio, "cut_status", "")
                if (
                    heading in ("interrupted", "listening")
                    and not self.caption.text
                    and cut in ("interrupted_auto", "interrupted")
                    and now < self.audio.cut_until
                ):
                    heading = cut
            key = (
                "detail",
                self.sheet,
                heading,
                self.skin,
                self.share,
                self.notice,
                packed,
                seq if video else None,
                bool(preview) if video else False,
                left,
                motion,
                self.caption.revision,
                mic_key(meter),
            )
            if key == self.last_frame:
                return None
            result = detail(
                self.skin,
                self.sheet,
                self.notice,
                heading,
                {} if video else self.mind.summary(),
                self.share,
                self.spoken,
                preview if video else self.frozen,
                remaining=left,
                packed=packed,
                pose=motion[0],
                frame=motion[1],
                caption=self.caption.text if self.sheet == "live" else "",
                speaker=self.caption.speaker,
                mic=meter,
            )
            self.last_frame = key
            return result
        pose, frame = self.animation(now)
        key = (
            self.status,
            self.mode,
            self.opened,
            self.budget.remaining() if self.opened else 0,
            frame,
            pose,
            "" if self.opened else self.message,
            self.source,
            self.skin,
            id(base),
            hand,
            seq,
            preview is not None,
            waves,
            self.skin_error,
            packed,
            self.share,
        )
        if self.last_frame == key:
            return None
        pic = render(
            base,
            status=self.status,
            cloud=self.mode == "cloud",
            opened=self.opened,
            message=self.message,
            source=self.source,
            pose=pose,
            frame=frame,
            skin=self.skin,
            quota=key[3],
            hand=hand,
            preview=preview,
            waves=waves,
            skin_error=self.skin_error,
            packed=packed,
            share=self.share,
        )
        self.last_frame = key
        return pic
