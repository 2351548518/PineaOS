"""Single user-approved sequence. No daemon, keylogger, persistent input access or screenshots."""
import glob
import json
import os
from pathlib import Path
import posixpath
import re
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
from gestures import DEVICE,PROFILES,dispatch,verify,pressed,path_for,validate

STATE=Path("/var/lib/minicpm-go-ui")
REPORT=STATE/"gesture-status.json"
# PineaDesk also imports only() to check the current owner during handoff.
# These identifiers are never added to PROFILES or accepted by validate().
OBSERVE_ONLY=frozenset(("pinea_desk","minicpm_go","launcher","settings"))


def holder():
    found=set()
    for fd in glob.glob("/proc/[0-9]*/fd/*"):
        try:
            if os.readlink(fd)==DEVICE and int(fd.split('/')[2])!=os.getpid():
                found.add(int(fd.split('/')[2]))
        except OSError:pass
    return found


def matches(target,cwd,exe,args):
    """A launcher mentioning the target in an argument is not the target."""
    from operator_scope import current
    item=current(target)
    if not item and target not in PROFILES and target not in OBSERVE_ONLY:return False
    folder="/maixapp/apps/"+target
    if target=="pinea_desk" and exe=="/usr/local/libexec/pineadesk/frontend21":
        return cwd=="/" and args==[exe,folder+"/main.py","--session"]
    if target=="benchmark":
        # The session manager launches the standalone SDK shim. A desktop
        # host, a managed client or a command merely mentioning it cannot own
        # this permission.
        return (cwd==folder and re.fullmatch(r"/usr/local/bin/python3(?:\.\d+)?",exe) is not None
                and args[1:]==["-B",folder+"/main.py"])
    if target=="launcher":return exe in (folder+"/launcher",folder+"/launcher.pineadesk-original")
    if target=="settings":return exe==folder+"/settings"
    if item and item["entry"]==target:return exe==folder+"/"+target
    if not item and target in PROFILES and exe==folder+"/"+target:return True
    name=posixpath.basename(exe)
    if not re.fullmatch(r"(?:python|maixpy)(?:3(?:\.\d+)?)?",name):return False
    for arg in args[1:]:
        if re.fullmatch(r"-[BIuOqEsSP]+",arg):continue
        path=arg if arg.startswith("/") else cwd+"/"+arg
        return posixpath.normpath(path)==folder+"/main.py"
    return False


def identity(pid,target):
    try:
        proc=Path("/proc")/str(pid)
        exe=os.readlink(proc/"exe")
        args=[]
        if exe!="/maixapp/apps/"+target+"/"+target:
            with (proc/"cmdline").open("rb") as cmd:
                args=cmd.read(2048).decode(errors="replace").split("\0")[:-1]
        if not matches(target,os.readlink(proc/"cwd"),exe,args):return None
        if not any(os.path.realpath(str(f))==DEVICE for f in (proc/"fd").iterdir()):return None
        return (pid,(proc/"stat").read_text().rsplit(") ",1)[1].split()[19])
    except (OSError,IndexError):return None


def only(target):
    owners=holder()
    if len(owners)!=1:return None
    return identity(next(iter(owners)),target)


def run(target,actions,update,control=lambda:"run",wait=12,goal="",operator=False):
    if operator:
        from operator_scope import current,check_entry
        from goal_operator import validate_goal
        check_entry(target)
        validate_goal(target,goal)
        if actions!=[]:raise ValueError("自主操作不能混用预设动作")
    else:validate(target,actions)
    deadline=time.monotonic()+min(wait,12)
    update("等待目标",0)
    who=None
    while time.monotonic()<deadline:
        who=only(target)
        if who:break
        if control()=="cancel":raise ValueError("已取消")
        time.sleep(.18)
    if not who:
        if target=="benchmark":raise ValueError("未找到独占跑分页，托管模式请用桌面模式巡览")
        raise ValueError("未找到目标触屏，未点击")
    local=target=="benchmark"
    ends=time.monotonic()+(109 if goal else 27)
    def allowed():
        return time.monotonic()<ends and identity(who[0],target)==who
    def during():
        if control()!="run":raise ValueError("已中止手势")
        return allowed()
    with open(DEVICE,"r+b",buffering=0) as driver:
        fd=driver.fileno()
        verify(fd)
        if goal or local:
            import observe
            def check():
                if operator:check_entry(target)
                if not during() or only(target)!=who:raise ValueError("已离开目标或被接管，停止读屏")
                if pressed(fd):raise ValueError("检测到手动接管")
            def sleep(seconds):
                end=time.monotonic()+seconds
                while True:
                    check()
                    left=end-time.monotonic()
                    if left<=0:return
                    time.sleep(min(left,.09))
            def send(i):
                check()
                if operator:
                    from gestures import validate_operator
                    validate_operator(target,i)
                    row=i
                else:row=actions[i]
                if local:
                    sig=observe.signature(capture())
                    if not sent[0]:
                        if sig!=initial:raise ValueError("选择页已变化，取消操作")
                        if not operator and i!=0:raise ValueError("只能先切换模式")
                    elif (sent[0]!=1 or goal or i!=1 or row!=[24,24]
                          or not observe.advanced(initial,sig)):
                        raise ValueError("只允许切换一次模式，未发送后续操作")
                    pin()
                    check()
                dispatch(fd,path_for(row),.18 if len(row)==2 else .40,during)
                update(("已发送点按" if len(row)==2 else "已发送滑动") if operator else "已发送候选 "+str(i+1),sent[0]+1)
                sent[0]+=1
            sent=[0]
            update("等待首帧",0)
            sensor=current(target)["sensor"] if operator else PROFILES[target][1]
            sleep(3.25 if "相机" in sensor else 1.6 if operator else .85)
            pin=observe.benchmark_guard(who[0]) if local else None
            with observe.reader(target,check) as raw_capture:
                def capture():
                    if local:pin()
                    im=raw_capture()
                    if local and observe.signature(im) is None:
                        raise ValueError("未识别新版跑分选择页，停止读屏和操作")
                    return im
                if local:initial=observe.stable(capture,sleep)
                if operator:
                    import goal_operator
                    goal_operator.run(capture,sleep,send,update,goal,target,check)
                elif goal:observe.visual(capture,sleep,send,update,goal,actions[:1] if local else actions,check)
                else:observe.local(capture,sleep,send,update,back=len(actions)==2)
            if local and not goal and len(actions)==2:
                until=time.monotonic()+6
                while time.monotonic()<until:
                    if control()!="run":raise ValueError("已中止")
                    home=only("pinea_desk") or only("launcher")
                    if home:
                        video=Path("/proc/ax_proc/vo/layer_status")
                        if " layer0 info " in video.read_text():
                            time.sleep(.5)
                            if (only("pinea_desk") or only("launcher"))==home and " layer0 info " in video.read_text():
                                update("已验证切换模式并回到桌面",2)
                                return who
                    time.sleep(.12)
                raise ValueError("模式已变，返回桌面未验证")
            return who
        for i,row in enumerate(actions):
            update("等待操作",i)
            warm=3.25 if PROFILES[target][1]=="相机" else 2.45
            due=time.monotonic()+(warm if not i else .95)
            while True:
                if not allowed():raise ValueError("目标已退出或超时")
                mode=control()
                if mode=="cancel":raise ValueError("操作已取消")
                if pressed(fd):raise ValueError("检测到手动接管")
                if mode=="run" and time.monotonic()>=due:break
                time.sleep(.10)
            if only(target)!=who or not allowed():raise ValueError("目标已变化")
            dispatch(fd,path_for(row),.18 if len(row)==2 else .40,during)
            update("已发送",i+1)
        update("已发送全部手势",len(actions))
    return who


def main():
    request=json.loads(sys.argv[1])
    target,actions=request["target"],request["actions"]
    operator=request.get("operator") is True
    if operator:
        if "grant" not in request or actions!=[]:raise ValueError("缺少单次授权")
    else:validate(target,actions)
    goal=""
    if "grant" in request:
        name=request["grant"]
        if not re.fullmatch("inspect-[a-z0-9_]{8}",name):raise ValueError("授权无效")
        path=STATE/name
        try:
            if path.is_symlink() or path.stat().st_uid or path.stat().st_mode&0o077:raise ValueError("授权无效")
            goal=path.read_text().strip()
            if not goal:raise ValueError("目标为空")
        finally:path.unlink(missing_ok=True)
    last=0
    trail=[]
    def update(status,n):
        nonlocal last
        last=n
        trail.append(status)
        data={"status":status,"done":n,"count":3 if operator else len(actions),"operator":operator,"app":target,"ts":int(time.time()),"steps":trail[-22:]}
        tmp=REPORT.with_suffix(".tmp")
        tmp.write_text(json.dumps(data,ensure_ascii=False),"utf8")
        tmp.chmod(0o600)
        tmp.replace(REPORT)
    def control():
        p=STATE/"gesture-control"
        return p.read_text().strip() if p.exists() else "run"
    try:
        if operator:
            import operator_scope
            item,goal=operator_scope.consume(goal,target)
            with operator_scope.allowed_scope(item):
                run(target,actions,update,control,goal=goal,operator=True)
        else:run(target,actions,update,control,goal=goal)
    except (ValueError,OSError) as e:
        update(str(e) if isinstance(e,ValueError) else "设备读取失败，已停止",last)
        return 1
    return 0


if __name__=="__main__":sys.exit(main())
