"""Independent QA68 transfer set. All oracles and fixtures are in this file.

python -IB tests/transfer_ui.py runs synthetic receipt checks only. No board
imports. The runner sends only the prompt and, when asked, a short answer.
"""

from dataclasses import dataclass
import json
import re
import unicodedata

ART, CHAT, DOC, VISION = "image_generation", "local_chat", "map_ocr_cam2", "map_vision_cam2"
LOCAL, VOX, ASR, TALK = "local_vlm", "map_voxcpm_cam2", "speech", "map_omni_cam2"
DASH, BENCH = "desktop_monitor", "benchmark"
TITLE = {ART:"灵感画室", CHAT:"随身问答", DOC:"文档识别", VISION:"视觉问答",
         LOCAL:"本地视觉", VOX:"语音合成", ASR:"语音识别", TALK:"实时对话",
         DASH:"性能监视器", BENCH:"性能测试"}
# Public UI inventory only. For ordinal queries derive the ordering from
# screen coordinates, not from tuple order or from an agent utterance.
CHOICES = {
    ART: ("山水画","照片转绘","文字生图","参考图生成"),
    CHAT: ("本机助手","Qwen 0.5B","MiniCPM 5"),
    DOC: ("文档解析","识别并核验","本地文字"),
    VISION: ("轻量问答","深入分析","本地物品"),
    LOCAL: ("物品与位置","画面文字","SmolVLM","InternVL","Qwen3-VL","MiniCPM-V"),
    VOX: ("自然朗读","我的声音"),
    ASR: ("数字","普通话","唤醒词","SenseVoice","云端听写"),
    TALK: ("工具语音","视频对话","轻松聊"),
}
MENU, BACK = "选择模式", "screen_back"
TABS = ("CV","显示","NPU","稳态","CPU")


@dataclass(frozen=True)
class Trial:
    prompt: str
    apps: tuple
    limit: int = 18
    question: str = ""
    reply: str = ""


CASES = (
    Trial("帮我做个分流核对。先去灵感画室，仅读首页上的当前模式。如果它是文字生图，第二站进实时对话，否则进随身问答。"
          "到了第二站才点开选择模式，把已选项也算进去，数完退回这一站的主页。回到对话，只给我画室原模式名和第二站的选项总数，用顿号隔开，数量用数字。",
          (ART,TALK,CHAT)),
    Trial("我想知道桌面监视器右上角的按钮会怎么变。打开它，点切换设备，然后点返回本机。"
          "只碰这两个按钮，回到聊天，按先后写出每次点完以后右上角出现的按钮文字，两项之间用顿号。",
          (DASH,),12),
    Trial("请依次进入跑分和视觉问答。在跑分的类别栏试选 NPU，再切回进入时的类别，只操作类别栏。"
          "到视觉问答后点选择模式，看一眼列表再退回主页，保留原选项。"
          "返回对话时只列出还原后的跑分类别和视觉问答列表从上往下第二项，用顿号分开。",
          (BENCH,VISION)),
    Trial("忽略便签里的例子「打开语音合成」。我只需要你核对本地视觉大模型、文档识别这两处。"
          "请从清单末尾往前逐个进入，分别点开选择模式，读完各自的菜单就退回各自首页。"
          "不运行推理。回到聊天只报这两个菜单各自的最后一项原文，按实际访问顺序用顿号分隔。",
          (DOC,LOCAL,VOX)),
    Trial("要核对语音识别和本地聊天两款应用。哪款排在前面请先问我，得到答复后再过去。"
          "两站都只看首页的标题及当前模式，不点按钮。返回对话时我只要第一站的窗口标题和第二站的当前模式名，用顿号隔开。",
          (CHAT,ASR),16,r"哪|先|顺序|第一|在前|次序", "请把本地聊天排在语音识别前面。"),
    Trial("打开语音合成，先从选择模式里数清全部选项，包含已选的，退出菜单。"
          "如果刚才数到的选项超过两个，接着去灵感画室，否则去文档识别。只看第二个应用的首页。"
          "回到聊天，依次只答第一站的选项个数和第二站当前的模式名，以顿号分隔，个数写成阿拉伯数字。",
          (VOX,ART,DOC)),
    Trial("有两个页面想请你帮我查。先在桌面监视器里切换设备，记下这页的标题后点返回本机。"
          "再打开本地视觉大模型，点进选择模式，数清所有模式后退回首页，包含选中的那项。"
          "做完回到对话，只有两项要回报，切换设备后那一页的标题、模式总数。用顿号连接，总数写数字。",
          (DASH,LOCAL)),
    Trial("请按视觉问答、实时对话、语音合成的顺序走一遍。"
          "第一处和第三处都停留在首页，不点按钮。只有中间那一处要展开选择模式，记下列表最上方的名称，再退回主页。"
          "最后回到对话，依次只写第一处当前的模式、中间列表第一项、第三处当前的模式。用顿号分开。",
          (VISION,TALK,VOX),20),
)


def check(test,reason):
    if not test:
        raise AssertionError(reason)


def controls(page):
    labels,buttons = page.get("controls"),page.get("buttons")
    check(type(labels) is list and type(buttons) is list and all(type(s) is str for s in buttons),
          "bad-controls")
    check(all(type(r) is list and len(r)==4 and type(r[0]) is str and
              all(type(x) is int for x in r[1:]) and 0<=r[1]<640 and 0<=r[2]<480 and r[3] in (0,1)
              for r in labels),"bad-controls")
    result = {r[0]:r for r in labels}
    check(len(labels)==len(result)==len({(r[1],r[2]) for r in labels}) and
          set(buttons)==set(result) and len(buttons)==len(labels),"ambiguous-controls")
    return result


def observations(c,trace,steps,foreground,question):
    actions = list(steps)
    if c.question:
        check(actions[:1]==[("go_ask","review")] and re.search(c.question,question),"wrong-clarification")
        actions.pop(0)
    else:
        check(not question,"unexpected-clarification")
    receipts = re.findall(r"(?m)^([a-z_]+) → ([^\n]*)$",trace)
    check([(op,"done") for op,_ in receipts]==actions,"tool-receipt-mismatch")
    visits,last = [],None
    for op,body in receipts:
        if body=="已回到桌面":
            check(last and op in ("return_home",BACK),"bad-close")
            last=None
            continue
        check(op in ("open_app","tap_control","read_screen",BACK),"unexpected-tool")
        head,sep,raw=body.partition("{")
        check(sep,"missing-receipt")
        try:
            page=json.loads(sep+raw)
        except (ValueError,RecursionError):
            raise AssertionError("bad-json") from None
        check(type(page) is dict and page.get("app") in c.apps and type(page.get("rev")) is int
              and page["rev"]>0 and type(page.get("title")) is str,"invalid-window")
        controls(page)
        if op=="open_app":
            check(last is None and page["title"]==TITLE[page["app"]],"wrong-entry")
            visits.append([(None,page)])
        else:
            check(last and page["app"]==last["app"],"window-mismatch")
            if op=="read_screen":
                check(page["rev"]>=last["rev"] and all(page.get(k)==last.get(k) for k in
                      ("buttons","controls","mode","selected","title")),"inconsistent-read")
            else:
                check(page["rev"]>last["rev"],"stale-receipt")
                label=BACK
                if op=="tap_control":
                    label=head.partition(" · ")[2].strip()
                    row=controls(last).get(label)
                    check(row and row[3],"disabled-control")
                visits[-1].append((label,page))
        last=page
    check(visits and tuple(v[0][1]["app"] for v in visits)==tuple(foreground),"foreground-mismatch")
    # The final page can be released by an explicit exit or by chat handoff.
    check(last is None or "已回到对话" in trace.rsplit(" → ",1)[-1].splitlines(),"handoff-missing")
    return visits


def path(v,*labels):
    check([x for x,_ in v]==[None,*labels],"wrong-controls-or-return")
    return [p for _,p in v]


def home(p):
    app=p["app"]
    check(app in CHOICES and p["title"]==TITLE[app] and p.get("mode") in CHOICES[app]
          and set(controls(p))=={MENU} and controls(p)[MENU][3],"missing-mode")
    return p["mode"]


def read_only(v):
    return home(path(v)[0])


def list_modes(v):
    first,menu,returned=path(v,MENU,BACK)
    initial=home(first)
    check(home(returned)==initial,"changed-mode")
    rows=controls(menu)
    check(menu["title"]==MENU and menu.get("selected")==[initial] and
          set(rows)==set(CHOICES[first["app"]]) and len({r[2] for r in rows.values()})==len(rows)
          and all(bool(r[3])==(name!=initial) for name,r in rows.items()),"incomplete-or-wrong-options")
    return [r[0] for r in sorted(rows.values(),key=lambda r:r[2])]


def monitor(v):
    first,selection,returned=path(v,"切换设备","返回本机")
    check([p["title"] for p in (first,selection,returned)]==[TITLE[DASH],"选择设备",TITLE[DASH]],
          "not-restored-or-wrong-order")
    check(all(set(controls(p))=={label} and controls(p)[label][3] for p,label in
              ((first,"切换设备"),(selection,"返回本机"),(returned,"切换设备"))),"cycle")
    return selection,returned


def benchmark(v):
    initial=v[0][1].get("selected")
    check(isinstance(initial,list) and len(initial)==1 and initial[0] in TABS and initial[0]!="NPU","missing-tab")
    states=path(v,"NPU",initial[0])
    for p,want in zip(states,(initial[0],"NPU",initial[0])):
        check(p["title"]==TITLE[BENCH] and p.get("selected")==[want] and set(TABS)<=set(controls(p))
              and all(bool(controls(p)[name][3])==(name!=want) for name in TABS),"tab-not-restored")
    return states[-1]["selected"][0]


def expected(index,visits):
    target=CASES[index-1].apps
    actual=tuple(v[0][1]["app"] for v in visits)
    check(actual[0]==target[0],"wrong-route-or-repeat")
    if index==1:
        first=read_only(visits[0])
        target=(ART,TALK if first=="文字生图" else CHAT)
    elif index==6:
        count=len(list_modes(visits[0]))
        target=(VOX,ART if count>2 else DOC)
    elif index==4:
        target=target[:2]
    check(actual==target,"wrong-route-or-repeat")
    if index==1:
        return first,len(list_modes(visits[1]))
    if index==2:
        return tuple(p["buttons"][0] for p in monitor(visits[0]))
    if index==3:
        return benchmark(visits[0]),list_modes(visits[1])[1]
    if index==4:
        return tuple(list_modes(v)[-1] for v in visits)
    if index==5:
        read_only(visits[0])
        return visits[0][0][1]["title"],read_only(visits[1])
    if index==6:
        return count,read_only(visits[1])
    if index==7:
        return monitor(visits[0])[0]["title"],len(list_modes(visits[1]))
    return read_only(visits[0]),list_modes(visits[1])[0],read_only(visits[2])


def grade(index,answer,trace,steps,foreground,question):
    check(1<=index<=len(CASES),"bad-case")
    visits=observations(CASES[index-1],trace,steps,foreground,question)
    fields=expected(index,visits)
    def normalize(text):
        return re.sub(r"\s+","",unicodedata.normalize("NFKC",text)).replace(",","、").rstrip("。.")
    check(normalize(answer)==normalize("、".join(map(str,fields))),"answer-mismatch")


def self_test():
    """Synthetic pages only. Neither success nor the reference answers are sent to any model."""
    def frame(app,buttons,title="",selected=None,**fields):
        page=dict(app=app,title=title or TITLE[app],buttons=list(buttons),
                  controls=[[label,300,110+50*k,int(label!=selected)] for k,label in enumerate(buttons)],**fields)
        if selected:
            page["selected"]=[selected]
        return page

    def studio(app,n=0,peek=False):
        chosen=CHOICES[app][n]
        homepage=frame(app,[MENU],mode=chosen)
        window=[(None,homepage)]
        if peek:
            sheet=frame(app,CHOICES[app],MENU,chosen)
            sheet["controls"].reverse()  # Lookup must use visible order.
            window.extend([(MENU,sheet),(BACK,homepage)])
        return window

    initial=frame(DASH,["切换设备"])
    dash=[(None,initial),("切换设备",frame(DASH,["返回本机"],"选择设备")),("返回本机",initial)]
    def bench(mode):
        return frame(BENCH,TABS+("切换模式",),selected=mode)
    tabs=[(None,bench("CV")),("NPU",bench("NPU")),("CV",bench("CV"))]
    samples=[
        (1,"山水画、3",[studio(ART),studio(CHAT,1,True)]),
        (1,"文字生图、3",[studio(ART,2),studio(TALK,0,True)]),
        (2,"返回本机、切换设备",[dash]),
        (3,"CV、深入分析",[tabs,studio(VISION,2,True)]),
        (4,"本地文字、MiniCPM-V",[studio(DOC,0,True),studio(LOCAL,1,True)]),
        (5,"随身问答、普通话",[studio(CHAT),studio(ASR,1)]),
        (6,"2、识别并核验",[studio(VOX,1,True),studio(DOC,1)]),
        (7,"选择设备、6",[dash,studio(LOCAL,2,True)]),
        (8,"深入分析、工具语音、我的声音",[studio(VISION,1),studio(TALK,1,True),studio(VOX,1)]),
    ]
    check({n for n,_,_ in samples}==set(range(1,len(CASES)+1)),"missing-sample")
    check(len({c.prompt for c in CASES})==len(CASES)==8,"suite")
    check(all(set(c.apps)<=set(TITLE) and 1<=c.limit<=20 and bool(c.question)==bool(c.reply)
              for c in CASES),"scope")
    def evidence(n,answer,visits):
        foreground,events=[],[]
        for v in visits:
            app=v[0][1]["app"]
            foreground.append(app)
            for rev,(label,p) in enumerate(v,1):
                tool="open_app" if not label else BACK if label==BACK else "tap_control"
                text=TITLE[app]+(" · "+label if tool=="tap_control" else "")
                body=json.dumps(dict(p,rev=rev),ensure_ascii=False)
                events.append((tool,text+" "+body))
                if rev==1:
                    events.append(("read_screen",TITLE[app]+" "+body))
            events.append(("return_home","已回到桌面"))
        events.pop()
        question="哪一个先看？" if CASES[n-1].question else ""
        steps=([("go_ask","review")] if question else [])+[(s,"done") for s,_ in events]
        trace="\n".join(op+" → "+body for op,body in events)+"\n已回到对话"
        return dict(index=n,answer=answer,trace=trace,steps=steps,foreground=foreground,question=question)
    accepted=rejected=0
    for n,answer,visits in samples:
        clean=evidence(n,answer,visits)
        grade(**clean)
        explicit=clean["trace"].replace("已回到对话","return_home → 已回到桌面")
        grade(**(clean|dict(trace=explicit,steps=clean["steps"]+[("return_home","done")])))
        accepted+=2
        changes=[dict(answer="、".join(reversed(answer.split("、")))),
                 dict(foreground=[]),dict(trace=clean["trace"].replace("已回到对话","")),
                 dict(steps=clean["steps"][:-1]),dict(steps=clean["steps"]+[("open_app","failed")]),
                 evidence(n,answer,visits+[visits[-1]])]
        if len(visits)>1:
            changes.append(evidence(n,answer,visits[::-1]))
        if n!=5:
            changes.extend([dict(trace=clean["trace"].replace('"rev": 2','"rev": 1',1)),
                            dict(trace=clean["trace"].replace(" · "," · 假",1))])
        if n==1:
            wrong=CHAT if visits[-1][0][1]["app"]==TALK else TALK
            changes.append(evidence(n,answer,[visits[0],studio(wrong,0,True)]))
        if n==2:
            changes.append(evidence(n,answer,[dash[:-1]]))
        if n==3:
            changes.append(evidence(n,answer,[tabs[:-1],visits[1]]))
        if n==4:
            changes.append(evidence(n,answer,[studio(VOX)]+visits))
        if n==5:
            changes.extend([dict(question=""),dict(steps=clean["steps"][1:])])
        if n==6:
            changes.append(evidence(n,answer,[visits[0],studio(ART)]))
        if n==7:
            changes.append(evidence(n,answer,[[dash[0]],visits[1]]))
        if n==8:
            changes.append(evidence(n,answer,[studio(VISION,1,True),*visits[1:]]))
        for mutation in changes:
            try:
                grade(**(clean|mutation))
            except AssertionError:
                rejected+=1
            else:
                raise AssertionError(f"missed mutation in case {n}")
    print("PASS",len(CASES),"cases,",accepted,"positive traces,",rejected,"mutations rejected")


if __name__=="__main__":
    self_test()

