"""Public compatibility routes for the independent memory and skills modules."""

from pathlib import Path
import re
import sqlite3
import agent_memory
import agent_skills

DATA = Path("/var/lib/minicpm-go")
UI = Path("/var/lib/minicpm-go-ui")


def model_tool(sid, route, args):
    module = {"memory": agent_memory, "skill": agent_skills}.get(route.removeprefix("go_"))
    if not module or not isinstance(args, dict):
        raise ValueError("未知上下文工具")
    return module.model_tool(DATA, sid, args)


def context(sid):
    return agent_memory.context(DATA, sid)


def slash(sid, text):
    return agent_skills.slash(DATA, sid, text)


def local_command(sid, text, service=None):
    """Manual composer only. Never log or relay the result."""
    text = re.sub(r"^(?:请帮我|帮我|请)\s*", "", text.strip()).rstrip("。")
    try:
        result = agent_memory.local_command(DATA, sid, text)
        return (
            agent_skills.local_command(DATA, sid, text, service, ui=UI)
            if result is None
            else result
        )
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        return "本地处理失败，请检查内容、密钥、权限和技能格式。未发送给模型。"
