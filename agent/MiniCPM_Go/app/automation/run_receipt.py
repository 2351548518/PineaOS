"""Bind a foreground task to exactly one local observation, never to chat prose."""

import json
import os
from pathlib import Path
import time

PENDING = Path("/run/pineadesk/go-handoff")
STATUS = PENDING.with_name("command-status")


def dispatch(touch, steps, sid):
    from sequence import validate_sequence

    tag = os.urandom(8).hex()
    plan = validate_sequence(steps)
    tmp = PENDING.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(dict(sid=str(sid), tag=tag, steps=plan, start=time.monotonic())), "ascii"
    )
    tmp.chmod(0o600)
    tmp.replace(PENDING)
    # On uncertain delivery leave only the receipt query. Never resume the command.
    touch.run_sequence(plan, tag)


def summary(plan, observation):
    from sequence import validate_sequence, describe_sequence

    steps = validate_sequence(plan["steps"])
    if (
        observation.get("tag") != plan["tag"]
        or observation.get("total") != len(steps)
        or not 0 <= observation.get("start", 0) - plan["start"] < 8
    ):
        return "未收到本次操作回执，请检查设备。没有重试。"
    records = observation.get("done", [])
    confirmed = [name for name, ms in records if isinstance(ms, int) and 0 <= ms <= 36000]
    if confirmed != steps[: len(confirmed)] or len(confirmed) != len(records):
        return "执行回执顺序不符，请检查设备。没有重试。"
    status = observation.get("status", "")
    if status == "done" and confirmed == steps:
        facts = " · ".join(str(x)[:24] for x in observation.get("facts", [])[:4])
        return "已验证 %d 步 · %.1f 秒 · %s%s" % (
            len(steps),
            records[-1][1] / 1000,
            describe_sequence(steps),
            " · " + facts if facts else "",
        )
    reason = {
        "stop:touch": "检测到触摸",
        "stop:busy": "界面被占用",
        "stop:back": "已返回",
        "stop:timeout": "等待超时",
        "stop:receipt": "保存结果未确认",
    }.get(status, "结果未确认")
    label = describe_sequence(steps).split(" → ")
    pending = label[len(confirmed)] if len(confirmed) < len(label) else "最终结果"
    return (
        f"{reason}，已停止 · 已验证 {len(confirmed)}/{len(steps)} 步 · 未确认「{pending}」，未重试"
    )


def collect(call):
    # The previous Go process left the foreground. This new one can be opened
    # only after its successor has settled. Never use a different session.
    if not PENDING.is_file():
        return
    try:
        plan = json.loads(PENDING.read_bytes())
        if str(call("timeline")["session"]["id"]) != plan["sid"]:
            return
        observation = json.loads(STATUS.read_bytes()) if STATUS.exists() else {}
        result = summary(plan, observation)
        PENDING.unlink()
        call("record", role="tool", text=result, _sid=plan["sid"])
    except (ValueError, OSError, TypeError, IndexError, KeyError):
        pass
