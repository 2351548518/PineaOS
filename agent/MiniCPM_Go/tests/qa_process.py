"""Exercise the private terminal socket as the actual MiniCPM Go service user."""

import json, os, socket, sys, time, pwd

assert __debug__ and pwd.getpwuid(os.getuid()).pw_name == "minicpm-go"


def run(command, files=None):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(15)
        start = time.monotonic()
        s.connect("/run/minicpm-shell.sock")
        s.sendall((json.dumps(dict(command=command, files=files or {})) + "\n").encode())
        s.shutdown(socket.SHUT_WR)
        r = json.loads(s.makefile("rb").readline())
    print(
        round(time.monotonic() - start, 3),
        command[:45],
        r.get("exit_code"),
        str(r.get("stdout", ""))[:88],
        str(r.get("stderr", ""))[:88],
        flush=True,
    )
    time.sleep(0.18)
    return r


source = """from pathlib import Path
import csv, json, statistics, sys
def summary(rows):
    return {k: int(statistics.mean(v)) for k,v in rows.items()}
buckets={}
with open('input.csv') as f:
    for label, n in csv.reader(f):
        buckets.setdefault(label,[]).append(int(n))
out=summary(buckets)
Path('answer.json').write_text(json.dumps(out,sort_keys=True))
print('OK',sum(out.values()))
print('rows',sum(map(len,buckets.values())),file=sys.stderr)
"""
sample = {"main.py": source, "input.csv": "blue,10\nred,3\nblue,20\nred,7\n"}
r = run("python3 main.py", sample)
assert r["exit_code"] == 0 and r["stdout"] == "OK 20\n" and r["stderr"] == "rows 4\n"
r = run("cat answer.json && cut -d, -f1 input.csv | sort | uniq -c", r["files"])
assert r["exit_code"] == 0 and '"blue": 15' in r["stdout"] and "2 red" in r["stdout"]
r = run(
    "test ! -e main.py && test ! -e /proc/self && test ! -e /sys/kernel && test ! -d /var/lib && test ! -d /maixapp && test ! -e /dev/null && test ! -e /dev/video0 && echo clean"
)
assert r["stdout"] == "clean\n"
r = run("python3 broken.py", {"broken.py": "print(1/0)"})
assert r["exit_code"] == 1 and 'ZeroDivisionError' in r["stderr"]
r = run("python3 -c 'import socket;socket.socket()'")
assert r["exit_code"] != 0 and "PermissionError" in r["stderr"]
r = run("echo error >&2; exit 7")
assert r["exit_code"] == 7 and r["stderr"] == "error\n"
r = run("python3 -c 'print(\"A\"*25000)'")
assert r["truncated"] and len(r["stdout"]) <= 16384
r = run("sleep 12")
assert r["timed_out"] and r["exit_code"] == 124
assert run("printf recovered")["stdout"] == "recovered"
print("PASS 9 checks")
