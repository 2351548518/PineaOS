"""Explicit test of idle chat and prewarm, on an idle paired desktop only."""

import os, sys, signal, time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "tools"), str(BASE / "tests")]
from native_live import WRAPPER
from install import APP, BACKUP, STATE, STOCK, digest, install
from activate import idle, wait_home
from device import counts, lamp

BODY = b"""
    import json,select,subprocess
    report=STATE/"go-profile.jsonl"
    def emit(**values):
        with report.open('a') as f:print(json.dumps(values),file=f)
    daemon=int(subprocess.check_output(["systemctl","show","-p","MainPID","--value","minicpm-go"]))
    def profile(client):
        def stat(pid):
            path=Path('/proc',str(pid))
            row=(path/'stat').read_text().split(') ')[1].split()
            mem={k.split(':')[0]:round(int(k.split()[1])/1024,2)
                for k in (path/'smaps_rollup').read_text().splitlines() if k.startswith(('Rss:','Pss:'))}
            return dict(mem,ticks=int(row[11])+int(row[12]))
        return {k:stat(p) for k,p in (('service',daemon),('ui',client),('desktop',os.getpid()))}
    def result(label,start,snap,pid,frames=0):
        after=profile(pid)
        delta=time.monotonic()-start
        for k in after:
            after[k]['cpu']=round((after[k].pop('ticks')-snap[k]['ticks'])*100/os.sysconf('SC_CLK_TCK')/delta,2)
        emit(stage=label,seconds=round(delta,2),usage=after,frames=frames)
    physical=h.touch
    h.standby.after=0
    h.standby.maintain()
    if not h.standby.spare or not select.select([h.standby.spare.sock],[],[],7)[0]:return
    time.sleep(.3)
    pid=h.standby.spare.proc.pid
    snap=profile(pid)
    t=time.monotonic()
    while time.monotonic()-t<4:
        if physical.read()[2]:return
        time.sleep(.05)
    result('prewarm',t,snap,pid)
    start=time.monotonic()
    first=begin=done=0
    class Touch:
        def available(self,*args):return physical.available(*args)
        def read(self,*args):
            nonlocal first,begin,snap,done,frames
            now=time.monotonic()
            if physical.read()[2] or now-start>17:
                h.current.request_stop()
                return 0,0,0
            if h.current.frames and not first:
                first=now
                emit(first_ms=round((now-start)*1000))
            if first and now-first>1 and not begin:
                begin=now
                snap=profile(h.current.proc.pid)
                frames=h.current.frames
            if begin and now-begin>8 and not done:
                result('chat',begin,snap,h.current.proc.pid,h.current.frames-frames)
                done=now
            if done:
                if now-done>.9:h.current.request_stop()
                return 588,42,int(now-done<.16)
            return 0,0,0
    frames=0
    h.touch=Touch()
    try:h.choose('minicpm_go')
    finally:h.touch=physical
    emit(returned=bool(done and not h.error and not h.ending))
run(exercise)
"""


def exercise(body=BODY):
    assert os.getuid() == 0 and digest(STOCK) == digest(BACKUP / "front.sh")
    assert (STATE / "inflight").exists() and not (STATE / "stock").exists()
    main = APP / "main.py"
    copy = APP / "shell_under_test.py"
    data = main.read_bytes()
    code = WRAPPER[: WRAPPER.index(b"    if h.ui.tap(393,188)")] + body
    compile(code, "profile", "exec")
    ticket = STATE / "confirm-test"
    record = STATE / "go-profile.jsonl"
    assert not copy.exists() and not ticket.exists()
    record.unlink(missing_ok=True)
    token = idle()
    install(copy, data)
    try:
        install(main, code)
        assert idle() == token
        (STATE / "inflight").unlink()
        os.kill(token[0], signal.SIGINT)
        active = wait_home(token)
    finally:
        if main.read_bytes() == code:
            install(main, data)
        copy.unlink(missing_ok=True)
    assert active == idle() and main.read_bytes() == data
    ticket.write_text(str(active[0]))
    end = time.monotonic() + 33
    try:
        while time.monotonic() < end:
            if record.exists() and '"returned"' in record.read_text():
                break
            time.sleep(0.2)
    finally:
        ticket.unlink(missing_ok=True)
        if record.exists():
            print(record.read_text(), flush=True)
    assert '"returned": true' in record.read_text()
    assert idle() == active and lamp() > 0 and counts() > 0


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--idle-chat"]:
        raise SystemExit("use --idle-chat")
    exercise()
