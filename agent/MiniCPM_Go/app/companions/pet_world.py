"""Offline pet games. The caller exclusively owns the camera and display."""

import math
import time

MODES = {
    "hunt": ("物品寻宝", "找齐饮品、文具、电器三类"),
    "guess": ("物品猜谜", "把一个物品放进中央方框"),
    "depth": ("远近热图", "暖近冷远 · 仅供相对比较"),
    "segment": ("彩色剪影", "换一件物品，看轮廓变化"),
    "obb": ("航拍找角", "对准俯视地图上的船或车"),
    "ocr": ("文字拾取", "找松果、阳光、你好等词"),
    "qr": ("扫码侦探", "只识别类型，不打开链接"),
    "barcode": ("条码侦探", "横放商品条码，对准中线"),
    "tag": ("寻找方块码", "找一张 TAG36H11 标记"),
    "track": ("追踪挑战", "框住物品等两秒，再移动"),
    "super": ("超分放大", "将细节对准中央 · 黑白放大"),
    "color": ("颜色接龙", "对准大块纯色，从红色开始"),
    "count": ("物品点数", "试试摆出多个相同的物品"),
    "world": ("同伴点数", "只计人数 · 凑齐一二三人"),
    "cat": ("找猫挑战", "实验版 · 用猫咪照片试试"),
    "memory": ("物品记忆", "只对准物品 · 记住再找回"),
    "qr_npu": ("二维码定位", "先找码再解码 · 不打开链接"),
}

from pinea_models import MODEL_FILES, MODEL_ROOT

_DETECT = (
    MODEL_FILES["yolo11n"],
    MODEL_FILES["yolo26n"],
    MODEL_FILES["yolo11s"],
    MODEL_FILES["yolov5s"],
)
MODELS = {
    "hunt": _DETECT,
    "guess": (MODEL_FILES["mobilenetv2"],),
    "depth": (MODEL_FILES["yolo26n_depth_640x480"], MODEL_FILES["depth_anything_v2_vits"]),
    "segment": (MODEL_FILES["yolo11n_seg"],),
    "obb": (MODEL_FILES["yolo11n_obb"],),
    "ocr": (MODEL_FILES["pp_ocr_320x224"], MODEL_FILES["pp_ocr"], MODEL_FILES["pp_ocr_en"]),
    "qr": (),
    "barcode": (),
    "tag": (),
    "track": (MODEL_FILES["mixformer_v2"],),
    "super": (MODEL_FILES["sr2.5_ir32_npu1"], MODEL_FILES["sr2.5_ir48_npu1"]),
    "color": (),
    "count": _DETECT,
    "world": (MODEL_FILES["yolo-world_4_class"],),
    "cat": (MODEL_FILES["yolo-world_1_class"],),
    "memory": (MODEL_FILES["mobilenet_v2_no_top"],),
    "qr_npu": (MODEL_FILES["yolov8_qr_det_seg_320"],),
}
_COCO = (
    "人 自行车 汽车 摩托车 飞机 公交车 火车 卡车 船 红绿灯 消防栓 停车标志 停车计时器 长椅 "
    "鸟 猫 狗 马 绵羊 牛 大象 熊 斑马 长颈鹿 背包 雨伞 手提包 领带 行李箱 飞盘 滑雪板 单板 球 "
    "风筝 棒球棍 棒球手套 滑板 冲浪板 网球拍 瓶子 高脚杯 杯子 叉子 餐刀 勺子 碗 香蕉 苹果 三明治 "
    "橙子 西兰花 胡萝卜 热狗 披萨 甜甜圈 蛋糕 椅子 沙发 盆栽 床 餐桌 马桶 电视 笔记本电脑 鼠标 "
    "遥控器 键盘 手机 微波炉 烤箱 面包机 水槽 冰箱 书 钟 花瓶 剪刀 泰迪熊 吹风机 牙刷"
).split()
_AERIAL = (
    "飞机 船 储罐 棒球场 网球场 篮球场 田径场 港口 桥 大型车 小型车 直升机 环岛 足球场 泳池".split()
)
_QUEST = (("饮品", (39, 40, 41)), ("文具", (73, 76)), ("电器", (62, 63, 64, 65, 66, 67)))
_WORDS = frozenset(
    "松果 阳光 你好 朋友 早安 读书 苹果 森林 星星 彩虹 猫 狗 谢谢 欢迎 出口 入口 "
    "HELLO APPLE PINE CAT DOG BOOK LOVE SUN GO EXIT OPEN".split()
)
_NAMES = {
    "espresso": "浓缩咖啡",
    "moped": "轻便摩托",
    "water bottle": "水瓶",
    "wine bottle": "酒瓶",
    "pop bottle": "饮料瓶",
    "coffee mug": "马克杯",
    "cup": "杯子",
    "teapot": "茶壶",
    "sunglasses": "墨镜",
    "book jacket": "书封面",
    "mouse": "鼠标",
    "computer keyboard": "键盘",
    "laptop": "笔记本电脑",
    "notebook": "笔记本",
    "cellular telephone": "手机",
    "remote control": "遥控器",
    "pencil box": "铅笔盒",
    "pencil sharpener": "卷笔刀",
    "ballpoint": "圆珠笔",
    "banana": "香蕉",
    "orange": "橙子",
    "granny smith": "青苹果",
    "lemon": "柠檬",
    "strawberry": "草莓",
    "teddy": "玩具熊",
    "analog clock": "指针钟",
    "digital clock": "电子钟",
    "backpack": "背包",
    "envelope": "信封",
    "tennis ball": "网球",
    "soccer ball": "足球",
    "basketball": "篮球",
    "umbrella": "雨伞",
    "flowerpot": "花盆",
    "vase": "花瓶",
    "toilet tissue": "纸巾",
    "desk": "书桌",
    "monitor": "显示器",
}


def _result(title, detail, action="idle", won=False, **data):
    return dict(
        title=title, detail=detail, action="joy" if won else action, score=int(bool(won)), **data
    )


def _point(x, y):
    return [max(0, min(639, int(x))), max(0, min(479, int(y)))]


def _box(x, y, w, h):
    left, top = _point(x, y)
    return [left, top, max(1, min(640, int(x + w)) - left), max(1, min(480, int(y + h)) - top)]


def _rect(obj):
    return _box(obj.x, obj.y, obj.w, obj.h)


def _corners(flat):
    return [_point(x, y) for x, y in zip(flat[::2], flat[1::2])][:4]


def _square(points):
    xs, ys = zip(*points)
    return _box(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)


def _kind(payload):
    p = payload.lstrip()[:32].upper()
    for keys, kind in (
        (("HTTP:", "HTTPS:", "WWW."), "网址"),
        (("WIFI:",), "无线网络"),
        (("TEL:", "MAILTO:", "SMS:", "SMSTO:", "MECARD:", "BEGIN:VCARD"), "联系方式"),
        (("GEO:",), "位置"),
        (("BEGIN:VEVENT",), "日程"),
    ):
        if p.startswith(keys):
            return kind
    return "数字" if payload.isdecimal() else "其他内容"


def _color(rgb):
    r, g, b = rgb
    hi, lo = max(rgb), min(rgb)
    c = hi - lo
    if hi < 54:
        return "黑"
    if c < max(20, hi * 0.20):
        return "白" if lo > 180 else "灰"
    hue = ((g - b) / c if hi == r else (b - r) / c + 2 if hi == g else (r - g) / c + 4) % 6
    for limit, name in (
        (0.3, "红"),
        (0.7, "橙"),
        (1.3, "黄"),
        (2.8, "绿"),
        (3.2, "青"),
        (4.3, "蓝"),
        (5.5, "紫"),
        (6, "红"),
    ):
        if hue < limit:
            return name


class Engine:
    def __init__(self, mode, model=None):
        if mode not in MODELS:
            raise ValueError("未知的探索模式")
        allowed = MODELS[mode]
        if model is None:
            model = allowed[0] if allowed else None
        elif model not in allowed:
            raise ValueError("此模式不支持该模型")
        self.mode, self.model = mode, model
        self.net = None
        self.closed = False
        self.last, self.streak = None, 0
        self.wins = set()
        self.locked = False
        self.wait = None
        self.misses = 0
        self.started = None
        self.turn = 0
        if model:
            from maix import nn

            path = MODEL_ROOT + model
            if mode == "ocr":
                self.net = nn.PP_OCR(path)
            elif mode == "track":
                self.net = nn.MixFormerV2(path, 200, 60)
            elif mode in ("world", "cat"):
                prefix = path[:-4] + "_person"
                self.net = nn.YOLOWorld(path, prefix + ".bin", prefix + ".txt", dual_buff=False)
                labels = tuple(s.strip().lower() for s in self.net.labels)
                expected = (
                    ("person", "bicycle", "car", "motorcycle") if mode == "world" else ("cat",)
                )
                if labels != expected:
                    self.net = None
                    raise ValueError("本机标签与游戏使用的类别不一致")
            elif mode == "memory":
                self.net = nn.SelfLearnClassifier(path, dual_buff=False)
            elif mode == "qr_npu":
                self.net = nn.YOLOv8(path, dual_buff=False)
            else:
                cls = "YOLO11"
                if mode == "guess":
                    cls = "Classifier"
                elif mode == "depth":
                    cls = "DepthAnything" if model.startswith("depth") else "YOLO26Depth"
                elif mode == "super":
                    cls = "NN"
                elif model == "yolov5s.mud":
                    cls = "YOLOv5"
                elif model == "yolo26n.mud":
                    cls = "YOLO26"
                self.net = getattr(nn, cls)(path, dual_buff=False)

    def close(self):
        if self.mode == "memory" and self.net is not None:
            self.net.clear()
        self.net = None
        self.wins.clear()
        self.closed = True

    def _stable(self, key, frames=2):
        if key is None or self.last != key:
            self.streak = 0
        self.last = key
        self.streak += 1
        return self.streak >= frames and key is not None

    def _win(self, key, frames=2):
        if self._stable(key, frames) and key not in self.wins and len(self.wins) < 80:
            self.wins.add(key)
            return True
        return False

    def step(self, img):
        if self.closed:
            raise RuntimeError("本轮探索已结束")
        if self.started is None:
            # On MaixPy 4.12.6 these YOLO-World models can emit invalid detections
            # on their first call, even with dual_buff=False. Discard it once.
            if self.mode in ("world", "cat"):
                self.net.detect(img, conf_th=0.50 if self.mode == "world" else 0.55, iou_th=0.45)
            self.started = time.monotonic()
        if self.mode in ("hunt", "count", "segment", "obb"):
            return self._detect(img)
        if self.mode in ("qr", "tag", "barcode"):
            return self._scan(img)
        return getattr(self, "_" + self.mode)(img)

    def _detect(self, img):
        net = self.net
        # pybind objects and their masks belong to this result container.
        objects = net.detect(img, conf_th=0.48, iou_th=0.45)
        aerial = self.mode == "obb"
        names = _AERIAL if aerial else _COCO
        objs = [
            o
            for o in objects
            if (0 if aerial else 1) <= o.class_id < len(names)
            and o.score >= 0.48
            and o.w > 0
            and o.h > 0
        ]
        if self.mode == "hunt":
            needed = [(label, ids) for label, ids in _QUEST if label not in self.wins]
            for label, ids in needed:
                target = next((o for o in objs if o.class_id in ids), None)
                if target is not None:
                    won = self._win(label, 3)
                    return _result(
                        "找到" + names[target.class_id],
                        f"寻宝进度 {len(self.wins)}/3 · "
                        + ("集齐啦" if len(self.wins) == 3 else "保持两秒再换一件"),
                        "play",
                        won,
                        bbox=_rect(target),
                    )
            self._stable(None)
            if not needed:
                return _result("三类宝物集齐啦", "再开一局可以重新寻宝", "done")
            choices = "、".join(names[i] for i in needed[0][1][:3])
            return _result(f"还差 {len(needed)} 类宝物", "试试" + choices)
        if not objs:
            self._stable(None)
            return _result(*MODES[self.mode])
        best = max(objs, key=lambda o: o.score)
        name = names[best.class_id]
        if aerial:
            points = _corners(best.get_obb_points())
            return _result(
                name + f" · {best.angle * 180:.0f}°",
                "航拍方向框 · 单位为度",
                "play",
                self._win(best.class_id),
                points=points,
                bbox=_square(points),
            )
        if self.mode == "segment":
            for o in objs[:6]:
                if o.seg_mask is not None:
                    net.draw_seg_mask(img, o.x, o.y, o.seg_mask, threshold=127)
            return _result(
                "剪影 · " + name,
                f"画面中有 {len(objs)} 件物品",
                "play",
                self._win(best.class_id),
                bbox=_rect(best),
                preview=img,
            )
        n = sum(o.class_id == best.class_id for o in objs)
        return _result(
            f"{name} × {n}",
            f"画面合计 {len(objs)} 件 · 同类凑一对",
            "play",
            self._win(best.class_id if n >= 2 else None, 3),
            bbox=_rect(best),
        )

    def _guess(self, img):
        area = [160, 80, 320, 320]
        top = self.net.classify(img.crop(*area))
        if not top or not top[0][1] >= 0.23:
            self._stable(None)
            return _result("还没猜出来", "把物品移近一点，换个角度", bbox=area)
        idx, conf = top[0]
        word = self.net.labels[idx].split(",")[0].strip()
        label = _NAMES.get(word.lower(), word[:20])
        won = self._win(idx, 3)
        if self.streak < 3:
            return _result("让我猜一猜", "不要动，马上揭晓", "busy", bbox=area)
        return _result("我猜是" + label, f"模型信心 {conf:.0%} · 再换一件", "play", won, bbox=area)

    def _ocr(self, img):
        # PP-OCR .mud manifests specify BGR. Keep full-size coordinates.
        ocr = self.net
        frame = img.to_format(ocr.input_format())
        objects = ocr.detect(frame)
        best = None
        count = 0
        for o in objects:
            text = o.char_str().strip()
            if not text:
                continue
            count += 1
            word = text.upper()
            # Only exact matches to the built-in word cards leave this scope.
            if word in _WORDS:
                best = (word, o)
                break
            if best is None:
                best = ("", o)
        if best is None:
            self._stable(None)
            return _result(*MODES["ocr"])
        word, obj = best
        pts = _corners(obj.box.to_list())
        won = self._win(word or None)
        return _result(
            "拾到 · " + word if word else f"发现文字 · {count} 行",
            "换一张词卡试试" if word else "隐藏原文 · 试试松果或 HELLO",
            "play",
            won,
            points=pts,
            bbox=_square(pts),
        )

    def _scan(self, img):
        factor = {"qr": 2, "barcode": 1, "tag": 4}[self.mode]
        if self.mode == "tag":
            from maix import image

            frame = img.resize(160, 120)
            codes = frame.find_apriltags([1, 1, 159, 119], image.ApriltagFamilies.TAG36H11)
        elif self.mode == "qr":
            frame = img.resize(320, 240)
            codes = frame.find_qrcodes()
        else:
            codes = img.find_barcodes([20, 160, 600, 160])
        if not codes:
            self._stable(None)
            bounds = [20, 160, 600, 160] if self.mode == "barcode" else [160, 80, 320, 320]
            return _result(*MODES[self.mode], bbox=bounds)
        return self._decoded(codes[0], factor)

    def _decoded(self, code, factor, left=0, top=0):
        points = [_point(x * factor + left, y * factor + top) for x, y in code.corners()][:4]
        if self.mode == "tag":
            title, detail = f"方块码 {code.id()}", "已锁定 · 换个编号试试"
        else:
            try:
                kind = _kind(code.payload())
            except UnicodeError:
                kind = "二进制"
            title = ("条形码" if self.mode == "barcode" else "二维码") + " · " + kind
            detail = "仅显示类别 · 不会执行或打开"
        return _result(
            title, detail, "play", self._win(title, 1), points=points, bbox=_square(points)
        )

    def _world(self, img):
        objects = self.net.detect(img, conf_th=0.50, iou_th=0.45)
        # Only class 0 in the bundled four-class feature table means "person".
        # Never return body boxes or compare people between frames.
        count = sum(1 for o in objects if o.class_id == 0 and o.score >= 0.5)
        won = self._win(count if 1 <= count <= 3 else None, 3)
        left = [str(n) for n in (1, 2, 3) if n not in self.wins]
        hint = "再凑 " + "、".join(left) + " 人" if left else "集齐三种人数啦"
        return _result(
            f"约 {count} 人 · {len(self.wins)}/3",
            hint + " · 只计数",
            "play" if left else "done",
            won,
        )

    def _cat(self, img):
        objects = self.net.detect(img, conf_th=0.55, iou_th=0.45)
        obj = max(
            (o for o in objects if o.class_id == 0 and o.score >= 0.55),
            key=lambda o: o.score,
            default=None,
        )
        if obj is None:
            self._stable(None)
            return _result(*MODES["cat"])
        return _result(
            "可能是猫咪",
            f"模型信心 {obj.score:.0%} · 实验版",
            "play",
            self._win("hit", 3),
            bbox=_rect(obj),
        )

    def _qr_npu(self, img):
        objects = self.net.detect(img, conf_th=0.45, iou_th=0.45)
        best = max(
            (o for o in objects if o.w >= 8 and o.h >= 8), key=lambda o: o.score, default=None
        )
        if best is None:
            return _result(*MODES["qr_npu"], bbox=[160, 80, 320, 320])
        x, y, w, h = _rect(best)
        # Retain the quiet zone needed by the CPU decoder. Clip the ROI at all edges.
        pad = max(12, max(w, h) // 6)
        left, top = max(0, x - pad), max(0, y - pad)
        frame = img.crop(left, top, min(640, x + w + pad) - left, min(480, y + h + pad) - top)
        codes = frame.find_qrcodes()
        if not codes:
            return _result("疑似二维码", "稍微靠近一点，正在解码", "busy", bbox=[x, y, w, h])
        return self._decoded(codes[0], 1, left, top)

    def _memory(self, img):
        area = [192, 112, 256, 256]

        def msg(title, detail, pose="idle", won=False):
            return _result(title, detail, pose, won, bbox=area)

        if self.turn == 3:
            return msg("记忆挑战完成", "已清除特征 · 重进可再玩", "done")
        now = time.monotonic()
        if self.turn == 0:
            if now - self.started < 2.0:
                return msg("请对准一件物品", "保持两秒 · 请勿对准人像")
            self.net.add_class(img.crop(*area))
            self.turn = 1
            self.reference = []
            return msg("正在记住物品", "物品和相机先别动", "busy")
        results = self.net.classify(img.crop(*area))
        if not results or not math.isfinite(results[0][1]):
            return msg("还看不清", "试着避开反光", "busy")
        # SelfLearnClassifier returns a feature distance, not a probability.
        # Estimate normal motion noise from this camera before requesting removal.
        dist = float(results[0][1])
        if len(self.reference) < 4:
            self.reference.append(dist)
            return msg("正在记住物品", "物品和相机先别动", "busy")
        base = sorted(self.reference)[2]
        if self.turn == 1:
            if self._stable("gone" if dist > max(2.5, base * 1.7) else None, 3):
                self.away = dist
                self.turn = 2
                return msg("物品不见啦", "拿回刚才那件，放回原位", "play")
            return msg("我记住啦", "保持相机不动，把物品移出框", "play")
        threshold = base + 0.43 * (self.away - base)
        if self._win("found" if dist <= threshold else None, 3):
            self.net.clear()
            self.turn = 3
            return msg("找回物品啦", "记忆挑战完成 · 已清除特征", won=True)
        return msg("哪件才是原来的", "把相同物品放回原位", "play")

    def _track(self, img):
        start = [256, 176, 128, 128]
        if not self.locked:
            now = time.monotonic()
            if self.wait is None:
                self.wait = now + 2
            if now < self.wait:
                return _result(
                    "对准物品 · " + str(math.ceil(self.wait - now)),
                    "保持不动，即将锁定",
                    bbox=start,
                )
            self.net.init(img, *start)
            self.locked = True
            self.misses = 0
            return _result("锁定完成", "试着把物品移到左边或右边", "play", bbox=start)
        obj = self.net.track(img, 0.5)
        if obj is None or obj.score < 0.5 or obj.w < 4 or obj.h < 4:
            self.misses += 1
            self._stable(None)
            if self.misses >= 6:
                self.wait = None
                self.locked = False
            return _result("暂时跟丢了", "移回中心，稍后重新锁定", "busy", bbox=start)
        self.misses = 0
        cx = obj.x + obj.w / 2
        edge = "左" if cx < 190 else "右" if cx > 450 else None
        won = self._win(edge)
        return _result(
            "跟上啦 · " + (edge or "中央"),
            f"左右挑战 {len(self.wins)}/2 · 只跟物品",
            "play",
            won,
            bbox=_rect(obj),
        )

    def _color(self, img):
        seq = "红黄绿蓝紫橙"
        # Median of nine samples avoids one bright reflection deciding the round.
        samples = [img.get_pixel(x, y, True) for y in (216, 240, 264) for x in (296, 320, 344)]
        rgb = [sorted(v[i] for v in samples)[4] for i in range(3)]
        name = _color(rgb)
        if self.turn == len(seq):
            return _result("六色接龙完成", "本次取色 · " + name, "done", bbox=[272, 192, 96, 96])
        goal = seq[self.turn]
        won = self._win(goal if name == goal else None, 3)
        if won:
            self.turn += 1
        return _result(
            "找到" + goal + "色啦" if won else "请找" + goal + "色",
            f"中央是{name}色 · 进度 {self.turn}/6",
            "play",
            won,
            bbox=[272, 192, 96, 96],
        )

    def _depth(self, img):
        from maix import image, tensor
        import numpy as np

        net = self.net
        depth = net.get_depth(img)
        if depth is None:
            return _result("正在绘制热图", "请稍候", "busy")
        values = tensor.tensor_to_numpy_float32(depth, copy=False).squeeze()
        if values.ndim != 2:
            raise ValueError("不支持的深度图格式")
        # Depth Anything v2 outputs relative inverse depth. YOLO26 outputs depth.
        h, w = values.shape
        # Use a sparse grid for a robust range, then apply it to the whole map.
        samples = values[::8, ::8]
        valid = samples[np.isfinite(samples)]
        if not valid.size:
            return _result("还没有深度数据", "换到光线充足的场景")
        low, high = np.percentile(valid, (5, 95))
        if high - low < 1e-6:
            return _result("远近差别很小", "试着在镜头前放一件物品")
        norm = (values - float(low)) * (255.0 / float(high - low))
        if self.model.startswith("yolo"):
            norm = 255.0 - norm
        np.nan_to_num(norm, copy=False, nan=127.0)
        shades = np.clip(norm, 0, 255).astype(np.uint8)
        center = shades[h * 4 // 10 : h * 6 // 10 : 3, w * 4 // 10 : w * 6 // 10 : 3]
        score = float(np.median(center))
        label = "偏近" if score > 170 else "偏远" if score < 85 else "居中"
        if not hasattr(self, "_lut"):
            self._lut = np.array(
                [[t, min(255, 34 + 2 * min(t, 255 - t)), 255 - t] for t in range(256)], np.uint8
            )
        preview = image.cv2image(self._lut[shades], bgr=False, copy=True)
        if (w, h) != (640, 480):
            preview = preview.resize(640, 480)
        return _result(
            "中央" + label,
            "红近蓝远 · 仅比较本帧",
            "play",
            self._win(label, 3),
            preview=preview,
            bbox=[256, 192, 128, 96],
        )

    def _super(self, img):
        from maix import image, tensor
        import numpy as np

        net = self.net
        info = net.inputs_info()[0]
        if list(info.shape) != [1, 192, 256, 1] or info.dtype != tensor.DType.UINT8:
            raise ValueError("不支持的超分输入格式")
        patch = img.crop(192, 144, 256, 192).to_format(image.Format.FMT_GRAYSCALE)
        pixels = image.image2cv(patch, ensure_bgr=False, copy=False).reshape(info.shape)
        source = tensor.tensor_from_numpy_uint8(pixels, copy=False)
        batch = tensor.Tensors()
        batch.add_tensor(info.name, source, False, False)
        results = net.forward(batch, copy_result=False)
        if not results:
            return _result("正在放大细节", "请稍候", "busy")
        raw = results[results.keys()[0]]
        if raw.dtype() != tensor.DType.UINT8 or list(raw.shape()) != [1, 1, 480, 640]:
            raise ValueError("不支持的超分输出格式")
        y = tensor.tensor_to_numpy_uint8(raw, copy=False).reshape(480, 640)
        preview = image.cv2image(np.repeat(y[:, :, None], 3, axis=2), bgr=False, copy=True)
        return _result(
            "中央放大 2.5 倍",
            "黑白超分 · 推测的细节仅供参考",
            "play",
            self._win("zoom", 3),
            preview=preview,
        )
