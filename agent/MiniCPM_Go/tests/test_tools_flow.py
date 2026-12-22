"""Touch paths for AI operation and background tasks, with simulated data only.

Run python -B tests/test_tools_flow.py --preview to render the sample screens.
"""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")

import background
import operator_scope
from gestures import PROFILES
from panel import Panel
from tools_center import job_title, receipt_text


def targets(n=8):
    return {k: dict(name=v[0], sensor=v[1], notice=v[2]) for k, v in list(PROFILES.items())[:n]}


def sample_job(number, state, kind, text):
    return dict(
        id=str(number),
        sid="1",
        name="随身助手",
        state=state,
        kind=kind,
        text=text,
        model="",
        output="",
        due=str(1800000000 + number * 600),
    )


class ToolsFlow(unittest.TestCase):
    def setUp(self):
        self.jobs = [
            sample_job(1, "review", "app", "imu_ahrs"),
            sample_job(2, "running", "chat", "整理今天的观察记录"),
            sample_job(3, "queued", "reminder", "休息一下"),
        ]
        self.recent = [sample_job(4, "done", "inventory", "")]
        self.catalog = self.mock(operator_scope, "catalog", return_value=targets())
        self.voice = self.mock(background, "remaining", return_value=0)
        self.load = self.mock(background, "load", return_value=None)
        self.launch = self.mock(
            background, "launch", side_effect=AssertionError("unexpected launch")
        )
        self.panel = Panel(self.api)
        self.panel.sid = "1"
        self.panel.apps = {k: v[0] for k, v in PROFILES.items()}

    def mock(self, obj, name, **kwargs):
        p = patch.object(obj, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def api(self, path, **kwargs):
        if path == "background":
            return dict(jobs=self.jobs, recent=self.recent, memory_kb=5612)
        if path == "tasks" and kwargs["op"] == "get":
            return next(j for j in self.jobs + self.recent if j["id"] == kwargs["id"])
        raise AssertionError("unexpected request to " + str(path))

    def draw(self):
        panel = self.panel
        with patch.object(panel, "text", wraps=panel.text) as write:
            panel.render()
        text = "\n".join(str(call.args[2]) for call in write.call_args_list)
        self.assertNotIn("服务暂时不可用", text)
        return text

    def test_ai_default_select_edit_cancel_and_paging(self):
        p = self.panel
        p.handle("屏幕操作")
        self.assertIn("AI 看屏操作", self.draw())
        self.assertFalse(any(str(key).startswith("center:preset:") for _, key in p.actions))
        self.assertEqual(
            len([key for _, key in p.actions if str(key).startswith("center:auto-target:")]), 6
        )
        p.tap(545, 430)
        self.draw()
        self.assertEqual(p.pos, 1)
        self.catalog.assert_called_once()
        p.tap(97, 430)
        self.draw()
        with patch.object(
            operator_scope, "pin", return_value=dict(targets()["benchmark"], target="benchmark")
        ):
            p.tap(93, 193)
            self.assertIn("跑分测试", self.draw())
            self.assertEqual(p.item["commit"], "auto-goal")
            p.input_text = "切换到下一模式"
            p.handle("send")
        self.assertEqual(p.item["steps"], [])
        self.assertIn("最多 5 张", p.item["body"])
        self.assertIn("按 Func 中止", p.item["body"])
        p.nav_back()
        self.draw()
        self.assertEqual(p.page, "屏幕操作")
        self.launch.assert_not_called()

    def test_empty_registry_can_refresh_without_arming(self):
        p = self.panel
        self.catalog.return_value = {}
        p.goto("屏幕操作")
        self.assertIn("未找到", self.draw())
        self.catalog.return_value = targets(1)
        p.tap(510, 435)
        self.draw()
        with patch.object(operator_scope, "pin", return_value={"name": "changed"}):
            self.assertRaisesRegex(ValueError, "应用已更改", p.tap, 100, 190)
        self.assertNotIn("selected", p.item)
        self.launch.assert_not_called()

    def test_tabs_and_latest_evidence(self):
        p = self.panel
        p.handle("屏幕操作")
        self.draw()
        p.tap(520, 98)
        self.assertIn("暂无操作记录", p.item["body"])
        p.nav_back()
        self.draw()
        p.tap(280, 98)
        self.assertIn("固定手势", self.draw())
        self.assertIn("center:preset:mode", [k for _, k in p.actions])
        p.tap(99, 98)
        self.assertIn("AI 看屏操作", self.draw())
        self.load.return_value = dict(
            status="模型复核达成",
            done=1,
            count=3,
            app="benchmark",
            operator=True,
            steps=["等待首帧", "已发送点按", "模型复核达成"],
        )
        p.tap(520, 98)
        body = p.item["body"]
        self.assertIn("已执行 1 步", body)
        self.assertNotIn("1/3", body)
        self.assertEqual(body.count("模型复核达成"), 1)
        self.assertLess(body.index("模型复核达成"), body.index("已发送点按"))
        self.assertLess(body.index("已发送点按"), body.index("等待首帧"))
        self.assertIn("中止", receipt_text(dict(ts="bad", status="中止", steps=None))[1])

    def test_background_status_and_home(self):
        p = self.panel
        p.handle("后台中心")
        text = self.draw()
        self.assertIn("1 项任务运行中", text)
        self.assertIn("1 项待确认", text)
        self.assertIn("姿态解算", text)
        self.assertEqual(p.tap(503, 433), "home-os")
        self.assertEqual(p.tap(503, 33), "home-os")
        p.tap(503, 176)
        self.assertIn("盘点文件", self.draw())
        p.tap(336, 233)
        self.assertEqual(p.page, "详情")
        p.nav_back()
        self.assertEqual(p.page, "后台中心")
        self.assertIn("盘点文件", self.draw())
        p.tap(155, 176)
        self.jobs[:] = self.jobs[:1]
        self.assertIn("暂无任务运行", self.draw())
        self.jobs.clear()
        self.assertIn("所有会话都没有待处理任务", self.draw())
        self.assertNotIn("{", job_title(sample_job(4, "queued", "file", '{"name":"part'), {}))
        self.launch.assert_not_called()

    def test_background_microphone_notice_and_stop(self):
        p = self.panel
        p.handle("后台中心")
        self.draw()
        p.tap(480, 100)
        text = self.draw()
        for required in ("自动回到桌面", "收音和播放", "MAP", "计费", "结束后台语音"):
            self.assertIn(required, text)
        self.assertEqual(p.tap(410, 422), "start-bg")
        p.handle("后台中心")
        self.voice.return_value = 95
        self.assertIn("语音 1:35", self.draw())
        self.assertEqual(p.tap(484, 103), "end-bg")
        self.launch.assert_not_called()


def preview():
    case = ToolsFlow()
    try:
        case.setUp()
        out = PROJECT / "docs"
        out.mkdir(exist_ok=True)
        for page, file in (
            ("屏幕操作", "operator-ai"),
            ("固定手势", "operator-manual"),
            ("后台中心", "background-tasks"),
        ):
            case.panel.handle(page)
            case.draw()
            case.panel.im.save(out / (file + ".png"))
    finally:
        case.doCleanups()


if __name__ == "__main__":
    if "--preview" in sys.argv:
        preview()
    else:
        unittest.main()
