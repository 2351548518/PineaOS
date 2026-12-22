"""One synthetic post over the verified USB SSH connection. No production DB involved."""

from pathlib import Path
import secrets, socket, sys, tempfile, threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import community

LOOP = "127.0.0.1"
CLIENT = """import sys,tempfile
from pathlib import Path
sys.path.insert(0,"/maixapp/apps/minicpm_go")
import community_ui as board, extensions
board.PORT=%d
with tempfile.TemporaryDirectory() as state:
    extensions.STATE=Path(state)
    rows,cursor=board.fetch()
    assert len(rows)==1 and rows[0]['name']=='本机联调' and not cursor
    lib=extensions.Library(None,1)
    row=lib._import(rows[0])
    assert not row['enabled'] and len(lib.catalog())==9
    print('PASS installed feed + inactive import (temporary catalog)')
    claim=board.post("claim",dict(code=%r))
    token=claim["token"]
    draft=board.post("preview",dict(title="验证回传",summary="本地临时",prompt="核实数量。"),token)
    published=board.post("publish",dict(nonce=draft["nonce"],confirm=True),token)
    assert board.fetch()[0][0]["name"]=="验证回传"
    board.post("withdraw",dict(id=published["id"],confirm=True),token)
    board.post("logout",{},token)
    print('PASS one-time board pairing, board publication, verification, withdrawal and logout')
"""


def remote(t, cmd, stdin=None):
    with t.open_session() as c:
        c.settimeout(10)
        c.exec_command(cmd)
        if stdin:
            c.sendall(stdin.encode())
            c.shutdown_write()
        data = c.makefile("rb").read().decode("utf8")
        if c.recv_exit_status():
            raise RuntimeError("Board-side verification failed")
        return data


def exercise(t):
    if (
        "gatewayports no"
        not in remote(t, "sshd -T 2>/dev/null | grep '^gatewayports '").splitlines()
    ):
        raise RuntimeError("Expected loopback-only SSH forwarding")
    with tempfile.TemporaryDirectory() as tmp:
        svc = community.server(Path(tmp) / "test.sqlite3", 0)
        db = svc.community
        port = svc.server_port
        thread = threading.Thread(target=svc.serve_forever, daemon=True)
        thread.start()
        bound = False
        try:
            token = db.post(
                "/api/register",
                dict(name="自测", password=secrets.token_urlsafe(20), invite=db.invite),
                "",
            )["token"]
            draft = db.post(
                "/api/preview",
                dict(title="本机联调", summary="临时测试", prompt="只返回日期。"),
                token,
            )
            db.post("/api/publish", dict(nonce=draft["nonce"], confirm=True), token)

            def proxy(ch, origin, target):
                def serve():
                    with ch:
                        ch.settimeout(5)
                        header = b""
                        while len(header) < 2048 and b"\r\n\r\n" not in header:
                            b = ch.recv(2048)
                            if not b:
                                return
                            header += b
                        lines, _, body = header.partition(b"\r\n\r\n")
                        top = lines.split(b"\r\n")[0]
                        if top not in [b"GET /api/feed HTTP/1.1"] + [
                            b"POST /api/" + path + b" HTTP/1.1"
                            for path in (b"claim", b"preview", b"publish", b"withdraw", b"logout")
                        ]:
                            return
                        n = int(
                            next(
                                (
                                    s.split(b":")[1]
                                    for s in lines.split(b"\r\n")
                                    if s.lower().startswith(b"content-length:")
                                ),
                                b"0",
                            )
                        )
                        if n > 2048:
                            return
                        while len(body) < n:
                            x = ch.recv(n - len(body))
                            if not x:
                                return
                            body += x
                        header = lines + b"\r\n\r\n" + body
                        with socket.create_connection((LOOP, port), timeout=5) as s:
                            s.sendall(header)
                            while True:
                                data = s.recv(2048)
                                if not data:
                                    break
                                ch.sendall(data)

                threading.Thread(target=serve, daemon=True).start()

            t.request_port_forward(LOOP, port, handler=proxy)
            bound = True
            code = db.post("/api/pair", {}, token)["code"]
            print(remote(t, "python3 -I -B -", CLIENT % (port, code)).strip())
            assert [r['title'] for r in db.feed(2**63 - 1)['items']] == ['本机联调']
        finally:
            if bound:
                t.cancel_port_forward(LOOP, port)
            svc.shutdown()
            thread.join(timeout=2)
            svc.server_close()
            db.close()


if __name__ == "__main__":
    from board import connect

    with connect() as t:
        exercise(t)
