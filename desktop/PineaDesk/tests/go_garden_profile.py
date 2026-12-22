"""Explicit controlled hand-mode test on an idle home. Metrics only."""

from go_profile import BODY, exercise
import sys
from pathlib import Path
from device import BUSY

TEST = (
    BODY[: BODY.index(b"    h.standby.after")]
    + b"""
    import re
    busy=Path("/maixapp/modelbest/run/busy")
    def mem():
        return int(re.search(r"used=([0-9]+)KB",Path("/proc/ax_proc/mem_cmm_info").read_text())[1])
    def visual(pid):
        tasks=subprocess.run(["pgrep","-P",str(pid)],stdout=subprocess.PIPE,text=True).stdout.split()
        for t in tasks:
            try:args=Path("/proc",t,"cmdline").read_bytes().split(bytes([0]))
            except FileNotFoundError:continue
            if b'/maixapp/apps/minicpm_go/pet_local.py' in args and b'hand' in args:return int(t)
    base=mem()
    start=time.monotonic()
    first=down=step=prev=begin=child=init=opened=n=0
    goal=[(43,42),(334,446),(230,36),(130,163),(322,433)]
    class Touch:
        def available(self,*args):return physical.available(*args)
        def read(self):
            nonlocal first,down,step,prev,begin,child,init,opened,n
            now=time.monotonic()
            c=h.current
            if physical.read()[2] or now-start>18:
                c.request_stop()
                return 0,0,0
            if not c.frames:return 0,0,0
            if not first:
                first=now
                return 0,0,0
            if step<len(goal):
                if c.frames<=prev or now-first<.18:return 0,0,0
                if not down:down=now
                x,y=goal[step]
                if now-down<.10:return x,y,1
                first=now
                prev=c.frames
                step+=1
                down=0
                return x,y,0
            if not child and busy.exists() and c.frames>prev+1:
                child=visual(c.proc.pid)
                if child:
                    opened=now
                    emit(first_camera_ms=round((now-first)*1000))
            if child and not begin and now-opened>.35:
                begin=now
                init=profile(c.proc.pid)
                n=c.frames
            if begin and now-begin>4 and step==len(goal):
                result('garden',begin,init,c.proc.pid,c.frames-n)
                emit(cmm_kib=mem()-base)
                step+=1
                down=now
            if step==len(goal)+1:
                if not NORMAL_STOP:c.request_stop()
                elif now-down<.15:return 438,431,1
                elif not busy.exists() and now-down>.7:
                    emit(closed_in_app=True)
                    c.request_stop()
            return 0,0,0
    h.touch=Touch()
    try:h.choose('minicpm_go')
    finally:h.touch=physical
    time.sleep(.5)
    emit(returned=bool(begin and step==len(goal)+1 and not h.error and not h.ending and
                       not busy.exists() and not Path('/proc',str(child)).exists() and mem()<=base+256),
         residual_kib=mem()-base,step=step)
run(exercise)
"""
)
TEST = TEST.replace(
    b"        return {k:stat(p)", b"        return {'worker':stat(child)} | {k:stat(p)"
)
if __name__ == "__main__":
    if (
        not __debug__
        or sys.argv[1:] not in (["--camera-hand"], ["--camera-hand", "--finish"])
        or BUSY.exists()
    ):
        raise SystemExit("Explicit --camera-hand on idle board required")
    exercise(TEST.replace(b"NORMAL_STOP", b"True" if "--finish" in sys.argv else b"False"))
