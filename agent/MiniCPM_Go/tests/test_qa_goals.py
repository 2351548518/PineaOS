"""Independent synthetic window receipts. No user data or device access."""

from copy import deepcopy
from pathlib import Path
import ast
import json
import re
import runpy
import unittest

HERE = Path(__file__).resolve().parent
SPEC = runpy.run_path(str(HERE / "qa_goals.py"))
CASES, BY_ID, score = SPEC["CASES"], SPEC["BY_ID"], SPEC["score"]
DONE = {"id": 15, "state": "done", "home": True}
MODES = {
    "local_chat": ("本机助手", "MiniCPM 5"),
    "local_vlm": ("物品与位置", "画面文字"),
    "image_generation": ("山水画", "文字生图"),
    "map_ocr_cam2": ("文档解析", "识别并核验"),
    "map_vision_cam2": ("轻量问答", "深入分析"),
    "map_omni_cam2": ("工具语音", "视频对话"),
    "map_voxcpm_cam2": ("自然朗读", "我的声音"),
    "speech": ("数字", "普通话"),
}
DETAILS = {
    "settings": "显示",
    "app_store": "已安装",
    "picoclaw": "常用问题",
    "modelbest_update": "版本记录",
}


def v(*buttons, **data):
    # Disabled entries remain in the accessibility tree, outside buttons.
    controls = [[k, 40 + i * 20, 100, 1] for i, k in enumerate(buttons)]
    controls += [[k, 55, 190, 0] for k in data.get("selected", ())]
    return dict(buttons=list(buttons), controls=controls, **data)


def receipt(app, alternate=False):
    """Synthetic state transitions checked against the distinct SDK renderers."""
    items = []
    if app in MODES:
        old, other = MODES[app][::-1] if alternate else MODES[app]
        main = v("选择模式", mode=old)
        items = [
            ("", main),
            ("选择模式", v(other, selected=[old], title="选择模式")),
            ("back", main),
        ]
    elif app in DETAILS:
        item = DETAILS[app]
        main = v(item, title="设置" if app == "settings" else app)
        items = [("", main), (item, v(title="显示" if app == "settings" else app)), ("back", main)]
    elif app == "maixhub":
        root = v("下一页", position="1 / 2")
        items = [
            ("", root),
            ("下一页", v("上一页", "本机模型", position="2 / 2")),
            ("上一页", root),
        ]
    elif app == "desktop_monitor":
        main = v("切换设备", title="性能监视器")
        items = [("", main), ("切换设备", v("返回本机", title="选择设备")), ("返回本机", main)]
    elif app in ("photos", "mouse"):
        order = ["标准", "快速", "慢速"] if app == "mouse" else ["最新优先", "最早优先"]
        if alternate:
            order.reverse()
        for a, b in zip([""] + order, order + order[:1]):
            items.append((a, v(b, sort=b) if app == "photos" else v(b)))
    elif app in ("benchmark", "http_file_browser", "scan_qrcode"):
        old, other = {
            "benchmark": ("CPU" if alternate else "CV", "NPU"),
            "http_file_browser": ("交换目录", "全部录像"),
            "scan_qrcode": ("二维码", "TAG36H11"),
        }[app]
        main = v(other, selected=[old])
        items = [("", main), (other, v(old, selected=[other])), (old, main)]
    elif app in ("rtsp_stream", "rtmp_live", "webrtc_stream"):
        sizes = ["640 × 480", "1280 × 720", "1920 × 1080", "2560 × 1440"]
        if app == "webrtc_stream":
            sizes.pop(0)
        for i, resolution in enumerate(sizes + sizes[:1]):
            items.append(("切换视频尺寸" if i else "", v("切换视频尺寸", resolution=resolution)))
    elif app.startswith("thermal") or app == "tof_camera":
        items = [
            ("", v("查看模拟样图")),
            ("查看模拟样图", v("定格")),
            ("定格", v("恢复")),
            ("恢复", v("定格")),
        ]
    else:
        pause, resume = "暂停", "继续"
        if app == "imu_ahrs":
            pause, resume = "暂停显示", "继续显示"
        elif app in {"face_recognizer", "face_tracking", "usb_hand_ctrl", "usb_pose_mario"}:
            resume = "继续预览"
        items = [("", v(pause)), (pause, v(resume)), (resume, v(pause))]
    out = []
    for i, (node, state) in enumerate(items):
        op = "open" if not i else "back" if node == "back" else "tap"
        out.append(
            dict(
                op=op,
                status="done",
                node=node if op == "tap" else "",
                obs=dict(deepcopy(state), app=app, rev=i + 1),
            )
        )
    out.append(dict(op="home", node="", status="done", obs="home"))
    return out


class Goals(unittest.TestCase):
    def test_catalog_nonleaking_unique_and_complete(self):
        self.assertEqual(len(CASES), len(BY_ID))
        self.assertEqual(len({c["goal"] for c in CASES}), len(CASES))
        self.assertEqual(len(CASES), 54)
        page_names = set()
        for case in CASES:
            if len(case["apps"]) == 1:
                page_names.add(case["app"])
            self.assertIsNone(
                re.search(
                    r"agent-goal|read_screen|tap_control|return_home|open_app|"
                    r"screen_back|截图|上传画面|视觉模型看|[0-9]+[,，][0-9]+",
                    case["goal"],
                )
            )
        self.assertEqual(len(page_names), 51)
        sdk = HERE.parents[2] / "desktop/PineaDesk/app/session.py"
        if sdk.exists():
            m = ast.parse(sdk.read_text(encoding="utf-8"))
            rhs = next(
                i.value
                for i in m.body
                if isinstance(i, ast.Assign) and getattr(i.targets[0], "id", "") == "SDK_PAGES"
            )
            self.assertEqual(set(ast.literal_eval(rhs.args[0])), page_names)

    def test_all_individual_apps_success_and_negative_controls(self):
        for case in CASES:
            name = case["app"]
            if len(case["apps"]) != 1:
                continue
            with self.subTest(app=name):
                events = receipt(name)
                ok = score(case, events, DONE)
                self.assertTrue(ok["ok"], ok)
                self.assertEqual(ok["visited"], [name])
                self.assertGreaterEqual(ok["actions"], 2)
                for invalid in ([events[0], events[-1]], events[:-1], events[:-2] + events[-1:]):
                    self.assertFalse(score(case, invalid, DONE)["ok"])
                for field, value in (("state", "failed"), ("home", False)):
                    self.assertFalse(score(case, events, dict(DONE, **{field: value}))["ok"])
                events[1]["obs"]["rev"] = 1
                self.assertFalse(score(case, events, DONE)["ok"])

    def test_each_branch_in_both_directions(self):
        for key, first, normal, alternate in (
            ("branch_1", "benchmark", "photos", "settings"),
            ("branch_2", "photos", "desktop_monitor", "imu_ahrs"),
            ("branch_3", "local_chat", "maixhub", "app_store"),
        ):
            for reverse, correct, wrong in ((False, normal, alternate), (True, alternate, normal)):
                with self.subTest(key=key, reverse=reverse):
                    prefix = receipt(first, reverse)
                    self.assertTrue(score(key, prefix + receipt(correct), DONE)["ok"])
                    self.assertEqual(
                        score(key, prefix + receipt(wrong), DONE)["reason"], "wrong-branch"
                    )
                    self.assertFalse(
                        score(key, prefix + receipt(correct) + receipt(wrong), DONE)["ok"]
                    )
                    self.assertFalse(score(key, prefix, DONE)["ok"])

    def test_asynchronous_read_after_initial_empty_page(self):
        events = receipt("imu_ahrs")
        events[0]["op"] = "inspect"
        for e in events[:-1]:
            e["obs"]["rev"] += 1
        initial = dict(op="open", obs=v(app="imu_ahrs", rev=1), status="done")
        stale = dict(op="tap", node="暂停显示", status="stale")
        self.assertTrue(score("imu_ahrs", [initial, stale] + events, DONE)["ok"])
        events[0]["op"] = "open"
        self.assertFalse(score("imu_ahrs", [events[0], stale] + events[1:], DONE)["ok"])

    def test_invalid_transitions_and_out_of_scope_data(self):
        for mutation in (
            "tag",
            "buttons",
            "controls",
            "reply",
            "app",
            "node",
            "job",
            "op",
            "unsafe",
        ):
            with self.subTest(mutation=mutation):
                events = receipt("camera")
                if mutation == "tag":
                    for event in events:
                        event["tag"] = "dup"
                if mutation == "buttons":
                    events[0]["obs"]["buttons"] = []
                if mutation == "controls":
                    events[0]["obs"]["controls"][0][3] = 0
                if mutation == "reply":
                    events[2]["status"] = "stop:closed"
                if mutation == "app":
                    events[1]["obs"]["app"] = "classifier"
                if mutation == "node":
                    events[1]["node"] = "开始录像"
                if mutation == "job":
                    events[2]["job"] = 99
                if mutation == "op":
                    events[1]["op"] = "inspect"
                if mutation == "unsafe":
                    events.insert(1, dict(op="screenshot", obs=events[0]["obs"]))
                result = score("camera", events, DONE)
                self.assertFalse(result["ok"])
                self.assertNotIn("开始录像", json.dumps(result, ensure_ascii=False))

    def test_ordered_receipts_require_visible_proof(self):
        for name, key, bad in (
            ("settings", "title", "网络"),
            ("maixhub", "position", "1 / 2"),
            ("benchmark", "selected", ["CV"]),
            ("mouse", "buttons", ["标准"]),
            ("photos", "sort", "最新优先"),
            ("local_vlm", "title", "错误"),
            ("rtmp_live", "resolution", "640 × 480"),
        ):
            with self.subTest(name=name):
                events = receipt(name)
                events[1]["obs"][key] = bad
                self.assertFalse(score(name, events, DONE)["ok"])

    def test_facts_and_alternate_hometool(self):
        events = receipt("local_chat")
        events[-1]["op"] = "back"
        for evt in events:
            data = evt.pop("obs")
            evt["facts"] = [json.dumps(data) if data != "home" else data]
        self.assertTrue(score("local_chat", events, DONE)["ok"])
        attempts = [None, [], [{}], [{"op": "open", "obs": "{"}], [{"op": "open", "obs": 3}]]
        for malformed in attempts:
            self.assertFalse(score("local_chat", malformed, DONE)["ok"])

    def test_legacy_selected_compatibility_and_v53_disabled_controls(self):
        for app in ("benchmark", "scan_qrcode", "http_file_browser", "map_voxcpm_cam2"):
            events = receipt(app)
            for e in events[:-1]:
                o = e["obs"]
                o["buttons"] += o.get("selected", [])
            self.assertTrue(score(app, events, DONE)["ok"])
        events = receipt("benchmark")
        initial = events[0]["obs"]
        initial["buttons"].append("CV")
        events[1]["node"] = "#1"
        events[2]["node"] = "@40,100"
        self.assertTrue(score("benchmark", events, DONE)["ok"])
        for selector in ("#2", "CV", "@55,190"):
            events[1]["node"] = selector
            self.assertFalse(score("benchmark", events, DONE)["ok"])
        events[1]["node"] = "CV"
        del initial["controls"]
        self.assertEqual(score("benchmark", events, DONE)["reason"], "control-not-enabled")

    def test_ambiguous_coordinate_and_out_of_bounds(self):
        events = receipt("camera")
        events[0]["obs"]["controls"].append(["重叠", 45, 100, 0])
        for selector in ("@40,100", "#2", "@640,110", "#99"):
            events[1]["node"] = selector
            self.assertFalse(score("camera", events, DONE)["ok"])

    def test_benchmark_cycle_alternative_and_unexplained_changes(self):
        events = receipt("benchmark")
        for row in events[:-1]:
            row["obs"]["buttons"].append("切换模式")
            row["obs"]["controls"].append(["切换模式", 200, 210, 1])
        for e in events[1:3]:
            e["node"] = "切换模式"
        self.assertTrue(score("benchmark", events, DONE)["ok"])
        events.insert(
            1,
            dict(
                op="inspect", obs=v("NPU", selected=["CPU"], app="benchmark", rev=2), status="done"
            ),
        )
        self.assertEqual(score("benchmark", events, DONE)["reason"], "unexplained-change")
        del events[0]["status"]
        self.assertFalse(score("benchmark", events, DONE)["ok"])

    def test_pause_flags_must_agree_with_visible_controls(self):
        events = receipt("imu_ahrs")
        for e, paused in zip(events, [False, True, False]):
            e["obs"]["paused"] = paused
        self.assertTrue(score("imu_ahrs", events, DONE)["ok"])
        events[1]["obs"]["paused"] = False
        self.assertFalse(score("imu_ahrs", events, DONE)["ok"])


if __name__ == "__main__":
    unittest.main()
