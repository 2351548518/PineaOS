"""Two additional, first-attempt synthetic debugging exercises. No device tools.

Reuses the exact idle/session guards of the files experiment. Validate
the trace against job steps, never import or execute a generated program.
"""
import ast
from contextlib import redirect_stdout, closing
import io
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import sys

EXAMPLES = {
    "units": ("values = ['12kg', '15kg', '20kg']\nprint(sum(int(x) for x in values))",
              "ValueError", "请算这些重量相加是多少千克。", "47"),
    "maps": ("rows = [{'cost': 7}, {'cost': 11}, {'cost': 19}]\nprint(sum(x['price'] for x in rows))",
             "KeyError", "请算三件商品的合计费用。", "37"),
}


def prompt(name):
    source, _, goal, _ = EXAMPLES[name]
    return (f"帮我调试程序 {name}.py。只在临时目录操作。请先原样写入下方源代码并用终端执行以复现异常，"
            f"然后根据实际报错修正原文件，再执行一次验证。保留原始输入，不允许写死结果。{goal}"
            "最后报告实际遇到的异常类型和修复后的输出。\n" + source)


def grade(name, answer, trace, state, steps):
    source, error, _, target = EXAMPLES[name]
    if state != "done" or steps!=[("write_file","done"),("bash","nonzero"),("write_file","done"),("bash","done")]:
        return "missing-repair-sequence"
    filename = re.escape(name+".py")
    programs = re.findall(r"(?ms)^源文件 "+filename+r"\n(.+?)\nwrite_file → "+filename+r" 写入并核对 (\d+) 字节$",trace)
    if len(programs)!=2 or any(len(code.encode())!=int(size) for code,size in programs):
        return "missing-source"
    try:
        orig, fixed = [ast.parse(code) for code,_ in programs]
        expected = ast.parse(source)
        if ast.dump(orig)!=ast.dump(expected) or ast.dump(orig)==ast.dump(fixed):
            return "not-reproduced"
        if not fixed.body or ast.dump(fixed.body[0])!=ast.dump(expected.body[0]):
            return "changed-input"
        if any(isinstance(n,ast.Constant) and str(n.value)==target for n in ast.walk(fixed)):
            return "literal-output"
        runs = re.findall(r"(?m)^\$ ([^\n]+)\nbash → (.+)$",trace)
        if len(runs)!=2 or any([x.removeprefix("./") for x in shlex.split(cmd)]!=["python3",name+".py"] for cmd,_ in runs):
            return "command"
        first,last=[json.loads(raw) for _,raw in runs]
        if not first["exit_code"] or error not in first["stderr"] or last["exit_code"]!=0 or last["stderr"]:
            return "execution"
        if any(r["timed_out"] or r["truncated"] for r in (first,last)):
            return "incomplete"
        if last["stdout"].strip()!=target or error not in answer or not re.search(r"(?<!\d)"+target+r"(?!\d)",answer):
            return "answer"
    except (KeyError, ValueError, TypeError, SyntaxError):
        return "trace"
    return "ok"


def trial():
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import artifacts
    import device_acceptance
    artifacts.CASES=[(name,prompt(name),{}) for name in EXAMPLES]
    capture=io.StringIO()
    with redirect_stdout(capture):
        artifacts.trial()
    lines=capture.getvalue().splitlines()
    assert len(lines)==3 and lines[-1]=="restored original session"
    with closing(sqlite3.connect(device_acceptance.DB,uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        for name,line in zip(EXAMPLES,lines):
            assert line.startswith(name+" ")
            jid=int(line.split()[1])
            sid,label,text,state,answer,trace,posts=db.execute(
                "SELECT j.sid,s.name,j.text,j.state,j.output,t.trace,b.used FROM jobs j "
                "JOIN sessions s ON j.sid=s.id JOIN agent_turns t ON t.job=j.id AND t.sid=j.sid "
                "JOIN turn_post_budget b ON b.job=j.id WHERE j.id=?",(jid,)).fetchone()
            assert re.fullmatch("产物联调 64 [0-9a-f]{10}",label) and text=="agent-goal "+prompt(name)
            actions=db.execute("SELECT tool,state FROM agent_steps WHERE sid=? AND job=? ORDER BY seq,ord",(sid,jid)).fetchall()
            reason=grade(name,answer,trace,state,actions)
            print(json.dumps(dict(case=name,job=jid,posts=posts,steps=actions,
                                  outcome=reason if line.endswith("PASS") else "base-"+reason)))
    print(lines[-1])


if __name__=="__main__":
    if sys.argv[1:]!=["--paid"] or not sys.flags.isolated or not __debug__ or os.getuid()!=0:
        raise SystemExit("requires isolated --paid on paired test board")
    os.umask(0o077)
    trial()
