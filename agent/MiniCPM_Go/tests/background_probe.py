"""Opt-in MaixCAM2 check. Never open audio, call MAP, use the real busy file or change any tasks."""

import os
from pathlib import Path
import secrets
import subprocess
import sys
from unittest.mock import patch

APP = Path("/maixapp/apps/minicpm_go")
sys.path.insert(0, str(APP))
import background as bg
import live

DRY_AUDIO = """
import sys,os,grp,pwd,time
from pathlib import Path
assert pwd.getpwuid(os.getuid()).pw_name=='minicpm-go'
assert grp.getgrnam("audio").gr_gid in os.getgroups()
sys.path.insert(0,"/maixapp/apps/minicpm_go")
from live import Live,BUSY
from harness import call,DATA
from protocol import REFERENCE
assert REFERENCE.is_file() and call("timeline")["key"]=="yes"
assert not os.access(DATA,os.W_OK) and not os.access(BUSY.parent,os.W_OK)
print("PASS unprivileged client, read-only key directory, audio group, loopback",flush=True)
time.sleep(.35)
"""


def inner():
    tag = "probe-" + secrets.token_hex(6)
    live.BUSY = live.BUSY.parent / (".minicpm-go-" + tag)
    bg.TALK = bg.UI / (tag + ".json")
    popen = subprocess.Popen
    save = bg.save
    children = []

    def fake(cmd, **kw):
        assert cmd[-1] == "talk" and live.BUSY.exists()
        child = popen([sys.executable, "-I", "-B", "-c", DRY_AUDIO], **kw)
        children.append(child)
        return child

    def save_report(path, data):
        assert path == bg.TALK
        save(path, data)
        assert 0 < bg.remaining() <= 180

    with patch.object(subprocess, "Popen", fake), patch.object(bg, "save", save_report):
        bg.supervise()
    assert len(children) == 1 and children[0].returncode == 0
    assert not live.BUSY.exists() and not bg.TALK.exists()
    print("PASS supervisor lock, countdown, release and cleanup")


if __name__ == "__main__":
    assert os.getuid() == 0
    if sys.argv[1:] == ["--inner"]:
        inner()
    else:
        assert sys.argv[1:] == ["--no-audio"]
        with patch.object(subprocess, "run") as run:
            run.return_value.returncode = 0
            # ProtectHome keeps the staged /root tree hidden in the service.
            bg.launch(bg.ENGINE, ["-", "--inner"])
            cmd = run.call_args.args[0]
        cmd[cmd.index("--unit=" + bg.ENGINE)] = "--unit=minicpm-go-probe-" + secrets.token_hex(5)
        cmd[1:1] = ["--wait", "--pipe"]
        subprocess.run(cmd, input=Path(__file__).read_bytes(), check=True, timeout=18)
