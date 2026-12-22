"""Window receipts and hand-off. No hardware, user files or network."""

import json
import ctypes as C
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch, Mock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import screen_operator as op


class Operator(unittest.TestCase):
    def setUp(self):
        self.r = dict(
            app="imu_ahrs",
            owner="a" * 16,
            tag="a" * 16,
            node="",
            rev=0,
            op="open",
            start=time.monotonic() - 2,
        )
        self.event = dict(
            self.r, tag="b" * 16, rev=1, op="tap", node="暂停显示", start=time.monotonic() - 0.1
        )
        self.page = Mock(press=None, result=None, dirty=True)
        self.view = op.Live(self.r, 1)
        self.view.page = self.page
        self.view.rev = 1
        self.view.before = (
            {"app": "imu_ahrs", "title": "", "buttons": ["暂停显示"]},
            {"暂停显示": (90, 100, False)},
        )
        self.view.snapshot = Mock(return_value=self.view.before)
        self.view.pending = None
        for name, value in (("_current", 2), ("_read", None), ("_publish", None)):
            p = patch.object(op.ipc, name, return_value=value)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    def event_tick(self, down=False, **overrides):
        self._read.return_value = json.dumps(dict(self.event, **overrides)).encode()
        self.view.tick(self.page, down)

    def test_dual_buffer_does_not_offer_pause_before_frame(self):
        self.view.pending = self.r
        self.view.stamp = 2
        self.page.adapter = Mock(_frame=None, _method=None, error=None)
        self.view.snapshot.return_value = (
            {"title": "", "buttons": ["暂停"]},
            {"暂停": (535, 47, False)},
        )
        self.view.rendered()
        self._publish.assert_not_called()
        self.page.adapter._method = "depth"
        self.view.rendered()
        self._publish.assert_not_called()
        self.page.adapter._frame = object()
        self.view.rendered()
        self.assertEqual(self._publish.call_args.args[1], "done")
        self.assertFalse(self.view.waiting_frame)

    def test_incomplete_open_waits_for_first_populated_view(self):
        self.view.pending = self.r
        self.view.stamp = 2
        self.view.snapshot.return_value = ({"title": "", "buttons": []}, {})
        self.view.rendered()
        self._publish.assert_not_called()
        self.view.snapshot.return_value = (
            {"title": "", "position": "1 / 2", "buttons": ["下一页"]},
            {"下一页": (520, 435, False)},
        )
        self.view.rendered()
        self.assertEqual(self._publish.call_args.args[1], "done")

    def test_labels_filter(self):
        label, items = op._safe_rows(
            "settings", "header 8 8 0 设置\ntile 2 3 0 显示\ntile 5 6 0 私人热点\nbutton 9 9 0 重置"
        )
        self.assertEqual((label, items), ("设置", {"显示": (2, 3, False)}))
        _, items = op._safe_rows(
            "benchmark",
            "button 1 1 1 NPU\nbutton 4 4 0 开始测试\nbutton 9 9 0 显示\nbutton 0 8 0 显示",
        )
        self.assertEqual(items, {"NPU": (1, 1, True)})

    def test_fresh_target_and_new_receipt(self):
        self.event_tick()
        self.assertEqual(
            self.page.touch.call_args_list, [call(90, 100, True), call(90, 100, False)]
        )
        self._publish.assert_not_called()
        self.view.snapshot.return_value = (
            {"title": "", "app": "imu_ahrs", "buttons": ["继续显示"]},
            {"继续显示": (90, 100, False)},
        )
        self.view.rendered()
        self.assertEqual(self._publish.call_args.args[1], "done")
        self.assertEqual(self.view.rev, 2)
        self.view.next_poll = 0.0
        self.event_tick()
        self.assertEqual(self.page.touch.call_count, 2)

    def test_changed_view(self):
        self.view.snapshot.return_value = ({}, {})
        self.event_tick()
        self.page.touch.assert_not_called()
        self.assertEqual(self._publish.call_args.args[1], "stale")
        self.assertTrue(self.view.active)
        self.assertIsNone(self.view.pending)

    def test_stale_revision(self):
        self.event_tick(rev=0)
        self.page.touch.assert_not_called()
        self.assertTrue(self.view.active)
        self.assertEqual(self._publish.call_args.args[1], "stale")

    def test_release_after_new_frame(self):
        self.event_tick(rev=0, op="home", node="")
        self.assertEqual(self.page.result, "home")
        self.page.touch.assert_not_called()

    def test_mask_selection_and_dynamic_titles(self):
        self.assertEqual(
            op._describe("photos", "header 1 1 0 相册    987 项\nbutton 535 47 0 最新优先"),
            ("相册", {"最新优先": (535, 47, False)}, 2, {"sort": "最新优先"}),
        )
        self.assertEqual(op._describe("camera", "header 1 1 0 私人文字\nbutton 2 1 0 快门")[2], 0)
        title, items, bits, meta = op._describe(
            "speech", "header 1 1 0 语音识别\nbutton 535 48 0 数字  ›\nbutton 1 1 0 开麦"
        )
        self.assertEqual(
            (title, list(items), bits, meta), ("语音识别", ["选择模式"], 3, {"mode": "数字"})
        )
        self.assertEqual(op._describe("maixhub", "button 5 5 0 下一页\nindex 3 4 0 4 / 4")[1], {})

    def test_setup_only_controls(self):
        for app, denied in (
            ("photos", "删除"),
            ("http_file_browser", "检查共享范围"),
            ("mouse", "连接 USB"),
            ("rtmp_live", "打开镜头扫描地址"),
            ("rtsp_stream", "检查推流设置"),
            ("webrtc_stream", "长按开始传输"),
            ("scan_qrcode", "连续上报"),
            ("desktop_monitor", "扫码添加电脑"),
            ("maixhub", "扫码上传样本"),
        ):
            self.assertEqual(op._describe(app, "button 535 47 0 " + denied)[1], {})
        self.assertFalse(
            op._describe("scan_qrcode", "header 1 1 0 串口连续上报中\nbutton 12 412 1 二维码")[1]
        )
        self.assertEqual(
            op._describe("rtmp_live", "resolution 164 141 0 640 × 480")[3]["resolution"],
            "640 × 480",
        )

    def test_takeover(self):
        self.event_tick(down=True)
        self._read.assert_not_called()
        self.page.touch.assert_not_called()
        self.assertFalse(self.view.active)

    def test_old_owner(self):
        self.event_tick(owner="f" * 16)
        self.page.touch.assert_not_called()
        self.assertFalse(self.view.active)

    def test_without_change_no_success(self):
        self.event_tick()
        self.view.rendered()
        self.assertEqual(self._publish.call_args.args[1], "stop:no-change")

    def test_private_picture(self):
        self.event_tick(op="screenshot", node="")
        self.page.frame.assert_not_called()
        self.assertEqual(self._publish.call_args.args[1], "stop:private")

    def test_expired_or_untrusted_input(self):
        for bad in [
            dict(rev=True),
            dict(start=time.monotonic() - 9),
            dict(app="../app"),
            dict(x=2, y=8),
            dict(node="a" * 65),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                op.parse51(json.dumps(dict(self.event, **bad)).encode())

    def use_controls(self):
        self.view.before[0]["controls"] = [["暂停显示", 90, 100, 1]]

    def test_fresh_id(self):
        self.use_controls()
        self.event_tick(node="#1")
        self.assertEqual(
            self.page.touch.call_args_list, [call(90, 100, True), call(90, 100, False)]
        )
        self.view.snapshot.return_value = (
            {
                "app": "imu_ahrs",
                "title": "",
                "buttons": ["继续显示"],
                "controls": [["继续显示", 90, 100, 1]],
            },
            {"继续显示": (90, 100, False)},
        )
        self.view.rendered()
        receipt = json.loads(self._publish.call_args.args[3][0])
        self.assertEqual((receipt["rev"], receipt["controls"]), (2, [["继续显示", 90, 100, 1]]))

    def test_point_snaps_to_approved_center(self):
        self.use_controls()
        self.event_tick(node="@102,100")
        self.assertEqual(
            self.page.touch.call_args_list, [call(90, 100, True), call(90, 100, False)]
        )
        self.assertEqual(self.view.action, "暂停显示")

    def test_moving_button_makes_old_number_stale(self):
        self.use_controls()
        self.view.snapshot.return_value = (
            {
                "app": "imu_ahrs",
                "title": "",
                "buttons": ["暂停显示"],
                "controls": [["暂停显示", 97, 100, 1]],
            },
            {"暂停显示": (97, 100, False)},
        )
        self.event_tick(node="#1")
        self.page.touch.assert_not_called()
        self.assertEqual(self._publish.call_args.args[1], "stale")

    def test_position_and_private_reading_are_not_proof(self):
        self.use_controls()
        self.event_tick(node="#1")
        self.view.snapshot.return_value = (
            {
                "app": "imu_ahrs",
                "title": "",
                "buttons": ["暂停显示"],
                "local": "74%",
                "controls": [["暂停显示", 97, 100, 1]],
            },
            {"暂停显示": (97, 100, False)},
        )
        self.view.rendered()
        self.assertEqual(self._publish.call_args.args[1], "stop:no-change")

    def test_no_action_after_withdrawal(self):
        self.use_controls()
        self._current.side_effect = [2, None]
        self.event_tick(node="#1")
        self.page.touch.assert_not_called()
        self.assertFalse(self.view.active)
        self.assertEqual(self._publish.call_args.args[1], "stop:withdrawn")


class Controls53(unittest.TestCase):
    """Feed the real C pointer/size ABI from synthetic frames only."""

    def frame(self, app, data, masked=True):
        live = op.Live(dict(app=app, tag="a" * 16, owner="a" * 16, start=time.monotonic()), 1)
        encoded = data.encode()
        buf = C.create_string_buffer(encoded)

        def tree(_handle, out):
            C.cast(out, C.POINTER(C.c_void_p))[0] = C.addressof(buf)
            return len(encoded)

        page = Mock(handle=1, result=None, errors=0, _display_level=None)
        page.lib.pd_tree51.side_effect = tree
        if not masked:
            del page.lib.pd_mask52
        live.page = page
        obs, items = live.snapshot()
        return obs, items, live.bits

    def benchmark(self):
        return (
            "header 46 47 0 性能测试\nbutton 535 47 0 测试历史\n"
            "button 76 125 1 CV\nbutton 198 125 0 显示\nbutton 320 125 0 NPU\n"
            "button 442 125 0 稳态\nbutton 564 125 0 CPU\n"
            "button 120 430 0 切换模式\nbutton 520 430 1 开始测试\n"
        )

    def test_backwards_compatible_selection(self):
        obs, items, _ = self.frame("benchmark", self.benchmark())
        self.assertEqual(obs["image"], "full")
        self.assertEqual(obs["selected"], ["CV"])
        self.assertIn("CV", obs["buttons"])
        self.assertNotIn("开始测试", json.dumps(obs, ensure_ascii=False))
        self.assertEqual(obs["controls"][0], ["CV", 76, 125, 0])
        for selector in ("NPU", "#3", "@320,125", "@329,130"):
            self.assertEqual(op._target(selector, (obs, items)), ("NPU", 320, 125))
        for denied in (
            "开始测试",
            "测试历史",
            "CV",
            "#1",
            "#0",
            "#03",
            "#7",
            "#-2",
            "#３",
            "@320,138",
            "@520,430",
            "@76,125",
            "@-1,0",
            "@640,201",
            "@15,480",
            "@1.2,3",
            "@320, 125",
            "@320,125\n",
        ):
            with self.subTest(node=denied):
                self.assertIsNone(op._target(denied, (obs, items)))

    def test_duplicate_ambiguous_and_overlapping_targets(self):
        obs, items, bits = self.frame(
            "benchmark",
            "button 18 80 0 CPU\nbutton 19 85 0 CPU\n"
            "button 300 240 0 显示\nbutton 300 240 0 开始测试\n",
        )
        self.assertEqual((items, bits), ({}, 0))
        self.assertEqual([r[3] for r in obs["controls"]], [0, 0, 0])
        for s in ("#1", "@19,85", "CPU", "显示", "#3", "@300,240"):
            self.assertIsNone(op._target(s, (obs, items)))
        obs, items, _ = self.frame("benchmark", "button 30 80 0 CPU\nbutton 50 80 0 NPU\n")
        self.assertIsNone(op._target("@40,80", (obs, items)))
        self.assertEqual(op._target("#2", (obs, items)), ("NPU", 50, 80))

    def test_mask_follows_rust_line_boundaries(self):
        raw = (
            "header 46 47 0 相册   274 项\nbutton 291 47 0 私密文本\u2028"
            "button 535 47 0 最早优先\u2029含私人内容\nbutton 535 47 0 最新优先\n"
        )
        obs, items, bits = self.frame("photos", raw)
        self.assertEqual(
            (bits, obs["title"], obs["image"], list(items)), (4, "相册", "masked", ["最新优先"])
        )
        for denied in ("私密文本", "私人内容", "274", "最早优先"):
            self.assertNotIn(denied, op._receipt(obs, 5))

    def test_no_full_image_for_local_data(self):
        display = "header 46 47 0 显示\nslider 320 207 0 亮度\nbutton 525 312 0 调亮"
        obs, items, bits = self.frame("settings", display)
        self.assertEqual((obs["image"], bits, items), ("masked", 1, {}))
        self.assertNotIn("image", self.frame("settings", display, False)[0])
        self.assertNotIn(
            "image", self.frame("benchmark", "header 46 47 0 测试历史\nbutton 320 156 0 记录\n")[0]
        )
        self.assertNotEqual(
            self.frame("benchmark", self.benchmark() + "button 320 180 0 记录\n")[0]["image"],
            "full",
        )

    def test_pagination_and_unknown_sheet(self):
        raw = "button 106 429 0 上一页\nindex 320 430 0 1 / 8\nbutton 534 429 0 下一页\n"
        obs, items, _ = self.frame("maixhub", raw)
        self.assertEqual(obs["buttons"], ["下一页"])
        self.assertEqual(obs["controls"], [["上一页", 106, 429, 0], ["下一页", 534, 429, 1]])
        self.assertIsNone(op._target("#1", (obs, items)))
        self.assertEqual(op._target("#2", (obs, items)), ("下一页", 534, 429))
        self.assertFalse(self.frame("maixhub", "button 534 429 0 下一页")[1])
        self.assertTrue(op._changed(obs, dict(obs, position="2 / 8"), "下一页"))
        self.assertFalse(op._changed(obs, dict(obs, position="5 / 8"), "下一页"))

    def test_action_needs_matching_change(self):
        obs = self.frame("benchmark", self.benchmark())[0]
        self.assertFalse(op._changed(obs, dict(obs, selected=["CPU"]), "NPU"))
        self.assertTrue(op._changed(obs, dict(obs, selected=["NPU"]), "NPU"))
        base = {"app": "settings", "title": "设置", "buttons": ["显示"]}
        self.assertFalse(op._changed(base, dict(base, title="声音"), "显示"))
        self.assertTrue(op._changed(base, dict(base, title="显示"), "显示"))
        self.assertFalse(op._changed(obs, dict(obs, buttons=obs["buttons"][::-1]), "切换模式"))

    def test_live_labels_describe_current_state(self):
        tree = (
            "header 46 47 0 姿态解算\nbutton 535 47 0 暂停显示\nbutton 321 430 1 切换到设备坐标\n"
        )
        obs, items, _ = self.frame("imu_ahrs", tree)
        self.assertEqual((obs["axes"], obs["paused"]), ("镜头", False))
        self.assertEqual(op._target("#2", (obs, items)), ("切换到设备坐标", 321, 430))
        updated = self.frame("imu_ahrs", tree.replace("设备", "镜头"))[0]
        self.assertTrue(op._changed(obs, updated, "切换到设备坐标"))
        self.assertFalse(op._changed(obs, updated, "暂停显示"))
        self.assertEqual(updated["axes"], "设备")
        speed = self.frame("mouse", "header 46 47 0 触控板\nbutton 350 47 0 标准")[0]
        self.assertEqual(speed["speed"], "标准")
        self.assertFalse(op._changed(speed, dict(speed, buttons=[]), "标准"))

    def test_id_and_position_do_not_admit_privileged_controls(self):
        for name, rows in {
            "settings": "tile 319 122 0 网络\ntile 524 418 0 电源",
            "photos": "button 535 47 0 移到回收站",
            "camera": "button 450 425 0 拍照",
            "local_vlm": "button 427 418 1 长按确认并发送",
            "mouse": "button 535 47 0 连接 USB",
            "thermal_camera": "button 450 401 1 长按连接模组",
            "rtsp_stream": "button 320 419 1 检查推流设置",
            "http_file_browser": "button 470 405 1 长按开始共享",
        }.items():
            with self.subTest(app=name):
                obs, items, _ = self.frame(name, rows)
                self.assertEqual(obs["controls"], [])
                self.assertIsNone(op._target("#1", (obs, items)))
                for row in rows.splitlines():
                    _, x, y, _, label = row.split(" ", 4)
                    self.assertIsNone(op._target("@" + x + "," + y, (obs, items)))
                    self.assertIsNone(op._target(label, (obs, items)))

    def test_fail_closed_invalid_tree(self):
        for data in (
            "button 4 4 2 暂停",
            "header 1 2 0 相机\nheader 3 4 0 性能测试",
            "button 3 4 0 屏幕\n" * 65,
            "button 13 15 0 CPU\n" * 25,
            "button 1 2 1 CPU\nbutton 3 4 1 NPU",
        ):
            with self.subTest(tree=data[:24]), self.assertRaises(ValueError):
                self.frame("benchmark", data)

    def test_wire_budget(self):
        names = sorted(op._OPTIONS, key=lambda s: len(s.encode()), reverse=True)[:24]
        data = "header 46 47 0 选择模式\n" + "".join(
            f"option 320 {i + 80} 0 {name}\n" for i, name in enumerate(names)
        )
        obs = self.frame("map_vision_cam2", data)[0]
        payload = op._receipt(obs, 999)
        wire = json.dumps(
            dict(tag="a" * 16, status="done", done=[], facts=[payload], total=0),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        self.assertLess(len(wire), 4096)
        with self.assertRaises(ValueError):
            op._receipt(obs, 1000)
        with self.assertRaises(ValueError):
            op._receipt(dict(obs, title="字" * 1400), 1)
