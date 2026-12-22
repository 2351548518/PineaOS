"""Opt-in, one-shot desktop + camera + idle chat test. No frame/event logging or MAP."""

import sys
from go_profile import exercise

BODY = rb"""
    import json,re,subprocess
    from buddy_io import BUSY,UI,read
    report=STATE/"go-profile.jsonl"
    def emit(**values):
        with report.open('a') as f:print(json.dumps(values),file=f)
    clock=time.monotonic
    physical=h.touch
    def sample(pid):
        path=Path('/proc',str(pid))
        fields=(path/'stat').read_text().split(') ')[1].split()
        pss=next(int(line.split()[1]) for line in (path/'smaps_rollup').read_text().splitlines() if line.startswith('Pss:'))
        return (int(fields[11])+int(fields[12]))/os.sysconf('SC_CLK_TCK'),round(pss/1024,2)
    def cmm():
        return int(re.search(r'used=(\d+)KB',Path('/proc/ax_proc/mem_cmm_info').read_text())[1])
    def check():
        if physical.read()[2] or h.app.need_exit():raise InterruptedError('manual input')
    def step():
        check()
        h.prefetch()
        h.companion_tick()
        h.wait_desktop(85)
    def ready():
        start=clock()
        while clock()-start<6:
            step()
            if b.status=="on" and b.sensor and b.sensor.ready:
                assert BUSY.read_text()==str(os.getpid())
                return round((clock()-start)*1000)
        raise RuntimeError(b.status)
    def tap(x,y):
        check()
        assert b.intercept(x,y,1)
        h.companion_tick()
        time.sleep(.07)
        check()
        assert b.intercept(0,0,0)
        h.companion_tick()
    paused=STATE/"buddy-pause"
    maintenance=paused.is_file() and paused.read_text()=="buddy-live"
    if (read(UI/"buddy.json") not in ({},{"mode":"off"}) and not maintenance) or BUSY.exists():
        emit(returned=False,stage="not idle")
        return
    h.start_buddy()
    b=h.buddy
    # Isolate mode / reward writes from the live profile during verification.
    b.config=STATE/"buddy-test-mode.json"
    b.base=STATE
    previous=read(UI/"buddy-usage.json")
    baseline=cmm()
    stage="menu"
    success=False
    try:
        b.choose("off")
        if maintenance:paused.unlink()
        h.companion_tick()
        tap(410,64)
        assert b.opened
        tap(126,404)
        assert b.mode=="local" and not b.opened
        stage="camera"
        emit(start_ms=ready())
        for _ in range(8):step()
        pid=b.sensor.proc.pid
        pids=dict(desktop=os.getpid(),sensor=pid)
        init={k:sample(p) for k,p in pids.items()}
        start=clock()
        while clock()-start<7:step()
        stats={}
        for k,p in pids.items():
            cpu,pss=sample(p)
            stats[k]=dict(cpu=round((cpu-init[k][0])*100/(clock()-start),2),pss_mib=pss)
        emit(seconds=round(clock()-start,2),usage=stats,cmm_delta_mib=round((cmm()-baseline)/1024,2))
        stage="preview"
        assert b.sensor.preview is None
        tap(410,64)
        assert b.opened
        t=clock()
        while clock()-t<2:step()
        frame=b.sensor.preview
        assert isinstance(frame,bytes) and len(frame)==192*144*3
        mean=sum(frame)/len(frame)
        sd=(sum((v-mean)**2 for v in frame)/len(frame))**.5
        emit(local_frames=b.sensor.preview_id,mean=round(mean,1),sd=round(sd,1))
        del frame
        assert b.sensor.preview_id>=3
        tap(562,68)
        for _ in range(4):step()
        assert not b.opened and b.sensor.preview is None and not b.sensor.preview_token
        emit(preview_released=True)
        stage="handoff"
        first=released=0
        waiter=None
        probe="import sys;sys.path.insert(0,'/maixapp/apps/minicpm_go');from live import resources\nwith resources():pass"
        manual=False
        start=clock()
        class Touch:
            def available(self,*args):return physical.available(*args)
            def read(self,*args):
                nonlocal first,released,manual,waiter
                now=clock()
                if physical.read()[2]:manual=True
                if h.current.frames and not first:
                    first=now
                    waiter=subprocess.Popen([sys.executable,"-IB","-c",probe],
                        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                if not released and not BUSY.exists() and not Path('/proc',str(pid)).exists():released=now
                if manual or now-start>6 or (first and released and now-first>.7):h.current.request_stop()
                return 0,0,0
        check()
        h.touch=Touch()
        try:h.choose('minicpm_go')
        finally:h.touch=physical
        assert waiter and waiter.wait(3)==0
        assert first and released and not manual and not h.error and not h.ending and not h.current
        emit(media_acquired=True,chat_ms=round((first-start)*1000),released_ms=round((released-start)*1000))
        stage="return"
        emit(resume_ms=ready())
        assert b.sensor.proc.pid!=pid
        stage="pause"
        check()
        assert b.intercept(410,64,1)
        until=clock()+.76
        while clock()<until:step()
        start=clock()
        assert b.intercept(410,64,0)
        h.companion_tick()
        emit(pause_ms=round((clock()-start)*1000),cmm_residual_kib=cmm()-baseline)
        assert b.mode=="off" and not b.sensor and not BUSY.exists() and not b.opened
        assert previous==read(UI/"buddy-usage.json") and cmm()-baseline<=256
        success=True
    except Exception as e:
        emit(stage=stage,failure=type(e).__name__,status=b.status)
    finally:
        h.touch=physical
        if maintenance:paused.write_text("buddy-live")
        b.choose("off")
        b.config.unlink(missing_ok=True)
        (STATE/"buddy-points.json").unlink(missing_ok=True)
        h.start_buddy()
        h.home()
        emit(returned=success)
run(exercise)
"""
if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--idle-camera"]:
        raise SystemExit("use --idle-camera")
    exercise(BODY)
