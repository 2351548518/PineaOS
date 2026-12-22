"""Manual Windows SSH sessions. No server, model integration or command API."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
import base64
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


# Keep this client independent of the workbench's Paramiko dependency.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from board_identity import HOST, HOST_KEY as BOARD_PIN, USER, require_board

KINDS = {
    "shell": "终端",
    "sftp": "文件管理",
    "upload": "上传",
    "download": "下载",
    "status": "系统状态",
    "community": "板端社区",
    "relay": "远端社区",
}
STATUS = "uname -sr; uptime; free -h; df -h /; printf '\\nPress Enter to close... '; read answer"
SSH_OPTIONS = (
    "ForwardAgent=no",
    "ForwardX11=no",
    "ClearAllForwardings=yes",
    "PermitLocalCommand=no",
    "RemoteCommand=none",
    "ControlMaster=no",
    "ControlPath=none",
    "UpdateHostKeys=no",
    "ConnectTimeout=8",
    "ServerAliveInterval=20",
    "ServerAliveCountMax=3",
)


@dataclass(frozen=True)
class Host:
    name: str
    host: str
    user: str = ""
    port: int = 22
    pin: str = ""
    alias: bool = False

    def __post_init__(self):
        if not all(isinstance(v, str) for v in (self.name, self.host, self.user, self.pin)):
            raise ValueError("主机信息格式错误")
        if not 1 <= len(self.name) <= 36 or not self.name.isprintable() or not self.name.strip():
            raise ValueError("请输入 1 至 36 个字符的显示名")
        if (
            type(self.port) is not int
            or not 1 <= self.port <= 65535
            or type(self.alias) is not bool
        ):
            raise ValueError("端口应为 1 至 65535 的整数")
        if ":" in self.host and not self.alias and "%" not in self.host:
            try:
                ipaddress.IPv6Address(self.host)
            except ValueError:
                raise ValueError("无效的 IPv6 地址") from None
        elif not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,252}", self.host):
            raise ValueError("地址只填 IP、主机名或 SSH 别名，请分开填写用户和端口")
        if self.alias:
            if self.user or self.pin or self.port != 22:
                raise ValueError("使用别名时请在 SSH 配置中设置用户名、端口和信任信息")
        elif not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63}", self.user):
            raise ValueError("请填写有效的远程用户名")
        if self.pin and not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", self.pin):
            raise ValueError("公钥指纹应为 SHA256 加冒号和 43 位 Base64")

    def label(self):
        if self.alias:
            return f"SSH 别名  {self.host}"
        address = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.user}@{address}:{self.port}"


BOARD = Host("松果 CAM", HOST, USER, pin=BOARD_PIN) if HOST and BOARD_PIN else None


def validate_book(hosts, selected):
    if not hosts or len(hosts) > 100 or type(selected) is not int or not 0 <= selected < len(hosts):
        raise ValueError("主机列表无效")
    if BOARD is None or hosts[0] != replace(BOARD, host=hosts[0].host):
        raise ValueError("内置板子的身份校验信息已改变")
    if len({h.name.casefold() for h in hosts}) != len(hosts):
        raise ValueError("请为不同主机使用不同的显示名")


def load_book(path):
    if BOARD is None:
        require_board()
    if not path.exists():
        return [BOARD], 0
    if path.stat().st_size > 128 * 1024:
        raise ValueError("主机列表过大")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        hosts = [Host(**row) for row in data["hosts"]]
        selected = data["selected"]
        validate_book(hosts, selected)
        return hosts, selected
    except (TypeError, KeyError, ValueError, RecursionError):
        raise ValueError("主机列表格式异常，已停止加载并保留原文件") from None


def save_book(path, hosts, selected):
    validate_book(hosts, selected)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"hosts": [asdict(h) for h in hosts], "selected": selected}
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    try:
        with tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def match_pin(output, expected):
    # A keyscan response is untrusted. Only use a matching key blob and write
    # a constant host alias, never the hostname or options sent by the peer.
    for line in output.splitlines():
        parts = line.split()
        if len(parts) != 3 or parts[1] not in (
            b"ssh-ed25519",
            b"ssh-rsa",
            b"ecdsa-sha2-nistp256",
            b"ecdsa-sha2-nistp384",
            b"ecdsa-sha2-nistp521",
        ):
            continue
        try:
            raw = base64.b64decode(parts[2], validate=True)
        except ValueError:
            continue
        if not raw.startswith(len(parts[1]).to_bytes(4, "big") + parts[1]):
            continue
        value = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
        if hmac.compare_digest(value, expected):
            return b"go-pinned " + parts[1] + b" " + base64.b64encode(raw) + b"\n"
    raise ValueError("未取得匹配的主机公钥。请核实目标地址和设备指纹，已取消登录。")


def public_key(host, tools):
    if not host.pin:
        return None
    result = subprocess.run(
        [
            str(tools / "ssh-keyscan.exe"),
            "-T",
            "5",
            "-p",
            str(host.port),
            "-t",
            "ed25519,ecdsa,rsa",
            host.host,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=12,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        shell=False,
    )
    if not result.stdout.strip() and b"unsupported kex method" in result.stderr.lower():
        # Win32-OpenSSH #2140. Do the same unauthenticated handshake as board.py,
        # without ever offering a user identity, password or client key.
        try:
            import paramiko
            import socket

            with socket.create_connection((host.host, host.port), timeout=6) as conn:
                transport = paramiko.Transport(conn)
                try:
                    transport.start_client(timeout=6)
                    key = transport.get_remote_server_key()
                    response = f"host {key.get_name()} {key.get_base64()}".encode("ascii")
                finally:
                    transport.close()
        except Exception:
            raise ValueError("本机 OpenSSH 公钥握手失败，请更新客户端或检查 Paramiko。") from None
        return match_pin(response, host.pin)
    return match_pin(result.stdout, host.pin)


def remote_path(value):
    if not re.fullmatch(r"/[A-Za-z0-9_./\-\u4e00-\u9fff]+", value) or any(
        part in ("", ".", "..") for part in value.split("/")[1:]
    ):
        raise ValueError("请填含文件名的 Linux 绝对路径。空格、通配符等特殊路径请用文件管理。")
    return value


def command(tools, host, kind, known=None, local=None, remote=None):
    """Only explicit, typed destinations. No local command interpreter."""
    transfer = kind in ("upload", "download")
    if kind not in KINDS:
        raise ValueError("无法识别的操作")
    binary = "scp" if transfer else "sftp" if kind == "sftp" else "ssh"
    args = [str(tools / (binary + ".exe"))]
    if binary != "ssh":
        args += ["-S", str(tools / "ssh.exe")]
    options = list(SSH_OPTIONS)
    if not host.alias:
        args += ["-F", "none"]
        options += ["User=" + host.user, "Port=" + str(host.port)]
    if host.pin:
        if not known:
            raise ValueError("主机身份尚未核验")
        filename = Path(known).as_posix().replace("%", "%%")
        options += [
            "StrictHostKeyChecking=yes",
            "HostKeyAlias=go-pinned",
            "CheckHostIP=no",
            "GlobalKnownHostsFile=none",
            f'UserKnownHostsFile="{filename}"',
        ]
    elif host.alias:
        # A command-line 'ask' would override an alias configured for strict
        # verification. Aliases are for hosts already trusted by OpenSSH.
        options += ["StrictHostKeyChecking=yes"]
    else:
        options += ["StrictHostKeyChecking=ask"]
    if kind in ("community", "relay"):
        if host.alias or not host.pin:
            raise ValueError("社区转发仅支持固定指纹的直连主机")
        options.remove("ClearAllForwardings=yes")
        options.append("ExitOnForwardFailure=yes")
    for value in options:
        args += ["-o", value]
    if kind in ("community", "relay"):
        direction = "-R" if kind == "community" else "-L"
        return args + ["-N", "-T", direction, "127.0.0.1:18789:127.0.0.1:18789", "--", host.host]
    if binary == "ssh":
        return args + ["-tt", "--", host.host] + ([STATUS] if kind == "status" else [])
    target = f"[{host.host}]" if ":" in host.host else host.host
    if not transfer:
        return args + ["--", target]
    remote = target + ":" + remote_path(remote)
    if kind == "upload":
        return args + ["--", "./" + local.name, remote]
    return args + ["--", remote, "./payload"]


def check_community(port=18789):
    """Avoid forwarding unrelated local services. This is not authentication."""
    from http.client import HTTPConnection, HTTPException

    conn = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/api/health")
        reply = conn.getresponse()
        if reply.status == 200 and json.loads(reply.read(256)) == {
            "service": "pineacam-community",
            "version": 1,
        }:
            return
    except (ValueError, OSError, HTTPException):
        pass
    finally:
        conn.close()
    raise ValueError("未检测到本机社区，请先打开「打开自托管社区」并确认端口可用。")


def prepare(host, tools, kind):
    if kind in ("community", "relay") and (host.alias or not host.pin):
        raise ValueError("请先固定目标的主机指纹。")
    if kind == "community":
        check_community()
    elif kind == "relay":
        # OpenSSH rechecks at bind time with ExitOnForwardFailure.
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", 18789))
            except OSError as exc:
                raise ValueError("本机社区端口不可用，请先关闭本地社区或已有中继。") from exc
    return public_key(host, tools)


class Session:
    """Track only the OpenSSH process created for this window."""

    def __init__(self, host, kind, local=None, remote=None):
        self.host, self.kind = host, kind
        self.local, self.remote = local, remote
        self.proc = self.temp = self.trust = self.future = None
        self.state = "正在核验" if host.pin else "准备打开"
        self.started = time.monotonic()
        self.done = False

    def start(self, tools, key):
        download = self.kind == "download"
        known = None
        if self.host.pin:
            self.trust = tempfile.TemporaryDirectory(prefix="go-ssh-")
            known = Path(self.trust.name) / "known_hosts"
            known.write_bytes(key)
        if download:
            self.temp = tempfile.TemporaryDirectory(prefix="go-file-", dir=self.local.parent)
            cwd = Path(self.temp.name)
        else:
            cwd = self.local.parent if self.kind == "upload" else Path.home()
        args = command(tools, self.host, self.kind, known, self.local, self.remote)
        self.proc = subprocess.Popen(
            args, cwd=cwd, shell=False, close_fds=True, creationflags=subprocess.CREATE_NEW_CONSOLE
        )
        self.state = "窗口已打开"

    def finish(self, state):
        self.done = True
        self.state = state
        for attr in ("temp", "trust"):
            directory = getattr(self, attr)
            if directory:
                setattr(self, attr, None)
                directory.cleanup()

    def poll(self, tools):
        if self.done:
            return
        if not self.proc:
            if self.future.done():
                self.start(tools, self.future.result())
            return
        code = self.proc.poll()
        if code is None:
            return
        if code:
            self.finish(f"已退出 · {code}")
            return
        if self.kind == "download":
            payload = Path(self.temp.name) / "payload"
            if payload.is_symlink() or not payload.is_file() or os.path.lexists(self.local):
                raise ValueError("下载未保存。目标已存在或未收到普通文件。")
            if os.name == "nt":
                os.rename(payload, self.local)  # Windows refuses an existing target.
            else:
                os.link(payload, self.local)
        self.finish("已完成" if self.kind in ("upload", "download") else "已关闭")

    def disconnect(self):
        if self.done:
            return
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=4)
        if self.future:
            self.future.cancel()
        self.finish("已断开")


def edit_host(parent, old, board):
    import tkinter as tk
    from tkinter import ttk, messagebox

    win = tk.Toplevel(parent)
    win.title("松果 CAM 地址" if board else "编辑主机" if old else "添加主机")
    win.transient(parent)
    win.resizable(False, False)
    frame = ttk.Frame(win, padding=18)
    frame.grid()
    alias = tk.BooleanVar(value=bool(old and old.alias))
    fields = {}
    result = []

    def enable():
        for key in ("user", "port", "pin"):
            fields[key].configure(state="disabled" if alias.get() or board else "normal")

    if not board:
        ttk.Checkbutton(
            frame, text="使用我信任的 OpenSSH 配置别名", variable=alias, command=enable
        ).grid(row=0, column=1, sticky="w", pady=5)
    for i, (key, label) in enumerate(
        (
            ("name", "显示名"),
            ("host", "地址或别名"),
            ("user", "用户名"),
            ("port", "端口"),
            ("pin", "SHA256 指纹"),
        ),
        1,
    ):
        ttk.Label(frame, text=label).grid(row=i, column=0, sticky="w", padx=(0, 12))
        fields[key] = ttk.Entry(frame, width=52)
        fields[key].grid(row=i, column=1, pady=4)
        fields[key].insert(0, getattr(old, key) if old else "22" if key == "port" else "")
    if board:
        fields["name"].configure(state="disabled")
    enable()
    ttk.Label(
        frame,
        text="不保存密码。直连指纹留空时，首次登录请在 OpenSSH 窗口核对指纹。"
        if not board
        else "换用 Wi-Fi 地址时仍核对这块开发板的固定指纹。",
    ).grid(row=6, columnspan=2, sticky="w", pady=10)

    def submit():
        try:
            values = {k: field.get().strip() for k, field in fields.items()}
            if alias.get():
                values.update(alias=True, user="", pin="", port=22)
            elif re.fullmatch(r"[0-9]{1,5}", values["port"]):
                values["port"] = int(values["port"])
            else:
                raise ValueError("请填写数字端口")
            result.append(Host(**values))
        except ValueError as exc:
            messagebox.showwarning("主机信息", str(exc), parent=win)
            return
        win.destroy()

    ttk.Button(frame, text="保存", command=submit).grid(row=7, column=1, sticky="e")
    fields["host" if old else "name"].focus_set()
    win.bind("<Escape>", lambda _: win.destroy())
    win.grab_set()
    parent.wait_window(win)
    return result[0] if result else None


def main():
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog, simpledialog

    root = tk.Tk()
    root.title("MiniCPM Go  ·  远程主机")
    root.minsize(860, 480)
    tools = Path(os.environ["SystemRoot"]) / "System32" / "OpenSSH"
    path = Path(os.environ["LOCALAPPDATA"]) / "MiniCPM_Go" / "hosts.json"
    try:
        hosts, selected = load_book(path)
        if any(
            not (tools / (name + ".exe")).is_file()
            for name in ("ssh", "sftp", "scp", "ssh-keyscan")
        ):
            raise ValueError("请在 Windows 可选功能中安装 OpenSSH 客户端。")
    except (OSError, ValueError) as exc:
        messagebox.showerror("无法开始", f"{exc}\n{path}", parent=root)
        root.destroy()
        return 1
    background = ThreadPoolExecutor(max_workers=2)
    jobs = {}
    header = tk.Frame(root, bg="#15373c", padx=22, pady=17)
    header.pack(fill="x")
    tk.Label(
        header, text="远程主机", bg="#15373c", fg="white", font=("Microsoft YaHei UI", 16, "bold")
    ).pack(side="left")
    tk.Label(header, text="MiniCPM Go   /   Windows OpenSSH", bg="#15373c", fg="#a2e2d3").pack(
        side="right"
    )
    page = ttk.Frame(root, padding=16)
    page.pack(fill="both", expand=True)
    left = ttk.Frame(page)
    left.pack(side="left", fill="y", padx=(0, 18))
    right = ttk.Frame(page)
    right.pack(side="right", fill="both", expand=True)
    ttk.Label(left, text="我的主机").pack(anchor="w", pady=(0, 7))
    picker = tk.Listbox(
        left,
        exportselection=False,
        borderwidth=0,
        highlightthickness=0,
        width=23,
        font=("Microsoft YaHei UI", 11),
        selectbackground="#147666",
    )
    picker.pack(fill="both", expand=True)
    buttons = ttk.Frame(left)
    buttons.pack(pady=(8, 0))
    title = ttk.Label(right, font=("Microsoft YaHei UI", 13, "bold"))
    title.pack(anchor="w")
    details = ttk.Label(right, foreground="#456469")
    details.pack(anchor="w", pady=(5, 12))

    def refresh():
        picker.delete(0, "end")
        for host in hosts:
            picker.insert("end", host.name)
        picker.selection_set(selected)
        picker.see(selected)
        h = hosts[selected]
        title.config(text=h.label())
        details.config(
            text="固定公钥指纹  " + h.pin
            if h.pin
            else "使用本机可信 SSH 配置"
            if h.alias
            else "首次连接须核对主机指纹"
        )
        remove.config(state="normal" if selected else "disabled")

    def update(book, index):
        nonlocal hosts, selected
        try:
            save_book(path, book, index)
            hosts, selected = book, index
        except (OSError, ValueError) as exc:
            messagebox.showwarning("保存失败", str(exc), parent=root)
        refresh()

    def choose(_):
        choice = picker.curselection()
        if choice and selected != choice[0]:
            update(hosts, choice[0])

    def edit(new):
        h = edit_host(root, None if new else hosts[selected], not new and selected == 0)
        if h:
            book = hosts.copy()
            if new:
                book.append(h)
            else:
                book[selected] = h
            update(book, len(book) - 1 if new else selected)

    def forget():
        if selected and messagebox.askyesno(
            "移除主机", "只移除本机记录，保留远程文件及已开的会话。"
        ):
            update(hosts[:selected] + hosts[selected + 1 :], 0)

    for label, action in (
        ("添加", lambda: edit(True)),
        ("编辑", lambda: edit(False)),
        ("移除", forget),
    ):
        remove = ttk.Button(buttons, text=label, width=7, command=action)
        remove.pack(side="left", padx=2)
    picker.bind("<<ListboxSelect>>", choose)
    refresh()

    def open_job(kind):
        h = hosts[selected]
        if kind == "relay":
            if not h.pin or h.alias:
                messagebox.showwarning("远端社区", "请选择已固定指纹、正在运行社区服务的直连主机。")
                return
            if any(not j.done and j.kind in ("relay", "community") for j in jobs.values()):
                messagebox.showinfo("远端社区", "切换社区前，请先断开板端社区和已有中继。")
                return
            if not messagebox.askyesno(
                "从远端接入社区",
                f"{h.label()}\n\n"
                "请先关闭电脑上的本地社区。登录后保持窗口开启。\n"
                "用浏览器打开 http://127.0.0.1:18789/，此时访问的是远端社区。\n"
                "只有在信任该服务器及其社区程序时才登录或填写资料。继续？",
            ):
                return
        if kind == "community":
            if not h.pin or h.alias:
                messagebox.showwarning("板端社区", "请选用已固定指纹的直连主机，例如内置松果 CAM。")
                return
            if not messagebox.askyesno(
                "为板端建立社区连接",
                f"{h.label()}\n\n"
                "请先在电脑上打开自托管社区。登录后保持 SSH 窗口开启。\n"
                "板上所有程序都能通过 127.0.0.1:18789 访问本机社区，包括账号接口。\n"
                "请确认目标可信且 SSH 服务器未强制开放通配地址。继续？",
            ):
                return
        if sum(not job.done for job in jobs.values()) >= 12:
            messagebox.showinfo("会话", "已有 12 个窗口，请先关闭不需要的会话。")
            return
        local = remote = None
        if kind in ("upload", "download"):
            upload = kind == "upload"
            if upload:
                chosen = filedialog.askopenfilename(title="选择上传的单个文件", parent=root)
                if not chosen:
                    return
                local = Path(chosen)
            value = simpledialog.askstring(
                KINDS[kind],
                f"{h.label()}\n远程绝对路径（含文件名）",
                initialvalue="/tmp/" + local.name if upload else "/",
                parent=root,
            )
            if not value:
                return
            try:
                remote = remote_path(value)
            except ValueError as exc:
                messagebox.showwarning("路径", str(exc))
                return
            if not upload:
                chosen = filedialog.asksaveasfilename(
                    title="保存为新文件", initialfile=remote.split("/")[-1]
                )
                if not chosen:
                    return
                local = Path(chosen)
                if os.path.lexists(local):
                    messagebox.showwarning("文件已存在", "请另选一个新文件名。")
                    return
            if not messagebox.askyesno(
                "确认" + KINDS[kind],
                f"{h.label()}\n电脑  {local}\n远程  {remote}\n\n"
                + ("远程同名文件可能被覆盖。继续上传？" if upload else "确认下载？"),
            ):
                return
        job = Session(h, kind, local, remote)
        job.future = background.submit(prepare, h, tools, kind)
        row = tree.insert("", "end", values=(h.name, KINDS[kind], job.state, "—"))
        jobs[row] = job
        tree.selection_set(row)
        tree.see(row)

    strip = ttk.Frame(right)
    strip.pack(fill="x")
    bridges = ttk.Frame(right)
    bridges.pack(fill="x", pady=(7, 0))
    for k, label in KINDS.items():
        row = bridges if k in ("relay", "community") else strip
        ttk.Button(
            row,
            text="新建终端" if k == "shell" else label,
            width=11,
            command=lambda kind=k: open_job(kind),
        ).pack(side="left", padx=(0, 5))
    ttk.Label(bridges, text="板端社区发往板子，远端社区接到电脑。").pack(side="left", padx=4)
    ttk.Label(
        right, text="终端输入 exit 退出。文件管理支持 ls、cd、put、get、rename 和 bye。"
    ).pack(anchor="w", pady=(8, 9))
    tree = ttk.Treeview(
        right,
        columns=("host", "action", "state", "duration"),
        show="headings",
        selectmode="browse",
        height=9,
    )
    for col, text, width in zip(
        tree["columns"], ("主机", "会话", "进程状态", "时长"), (150, 115, 180, 85)
    ):
        tree.heading(col, text=text)
        tree.column(col, width=width, minwidth=65)
    tree.pack(fill="both", expand=True)
    line = ttk.Frame(right)
    line.pack(fill="x", pady=(9, 0))

    def disconnect():
        for row in tree.selection():
            job = jobs[row]
            if not job.done and messagebox.askyesno(
                "断开所选会话",
                f"{job.host.label()} · {KINDS[job.kind]}\n断开可能中止命令或传输。确定继续？",
            ):
                try:
                    job.disconnect()
                except (OSError, subprocess.TimeoutExpired):
                    messagebox.showwarning("未能断开", "请在对应终端中手动退出。")

    def clear():
        for row in list(jobs):
            if jobs[row].done:
                tree.delete(row)
                del jobs[row]

    ttk.Button(line, text="断开所选", command=disconnect).pack(side="right")
    ttk.Button(line, text="清除已结束", command=clear).pack(side="right", padx=6)
    ttk.Label(line, text="密码仅在 OpenSSH 窗口输入").pack(side="left")

    def poll():
        for row, job in list(jobs.items()):
            if not job.done:
                try:
                    job.poll(tools)
                except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    job.finish("启动或传输失败")
                    reason = (
                        str(exc)
                        if isinstance(exc, ValueError)
                        else "请检查网络、文件权限和 OpenSSH 客户端。"
                    )
                    messagebox.showerror(job.host.name, reason, parent=root)
            elapsed = int(time.monotonic() - job.started)
            if not job.done:
                tree.set(row, "duration", f"{elapsed // 60}:{elapsed % 60:02d}")
            tree.set(row, "state", job.state)
        root.after(300, poll)

    def close():
        if any(not j.done for j in jobs.values()):
            if not messagebox.askyesno(
                "关闭主机管理", "还有会话或传输正在运行，确定全部断开并退出？"
            ):
                return
            try:
                for job in jobs.values():
                    job.disconnect()
            except (OSError, subprocess.TimeoutExpired):
                messagebox.showwarning("未能断开", "请先在对应终端中手动退出。")
                return
        background.shutdown(wait=False, cancel_futures=True)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    poll()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
