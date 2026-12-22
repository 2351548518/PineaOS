"use strict";
const $ = (id) => document.getElementById(id);
const tabs = { chat: "对话", jobs: "任务", files: "文件", logs: "工作记录", apps: "应用与电脑" };
const labels = {
  paused: "已暂停",
  terminal: "本机终端",
  gesture: "屏幕操作",
  tool: "工具",
  voice: "语音",
  plan: "计划",
  queued: "待执行",
  running: "执行中",
  done: "已完成",
  cancelled: "已取消",
  review: "待确认",
  pc_wait: "待电脑确认",
  failed: "失败",
  note: "笔记",
  result: "结果",
  user: "我",
  assistant: "MiniCPM",
  usage: "用量",
  queue: "排队",
  error: "错误",
  file: "文件",
  app: "应用",
  status: "系统",
  export: "导出",
  reminder: "提醒",
  inventory: "文件盘点",
  pc: "电脑",
  chat: "模型任务",
};
const time = (n) => new Date(n * 1000).toLocaleString("zh-CN", { hour12: false });
const token = location.hash.slice(1) || sessionStorage.goSession || "";
history.replaceState(null, "", location.pathname);
if (token) sessionStorage.goSession = token;
let tab = "chat",
  tid,
  opened = "",
  original = "",
  last = "",
  syncing = false,
  session = "";
function toast(text) {
  clearTimeout(tid);
  $("msg").textContent = text;
  tid = setTimeout(() => ($("msg").textContent = ""), 3800);
}
function make(tag, text = "", cls = "") {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  return el;
}
function safe(fn) {
  return async () => {
    try {
      await fn();
    } catch (e) {
      toast(e.message);
    }
  };
}
function btn(text, fn) {
  let b = make("button", text);
  b.onclick = safe(fn);
  return b;
}
async function api(name, data = {}) {
  if (session && !["home", "sessions", "audio"].includes(name)) data = { ...data, _sid: session };
  const r = await fetch("/v1/" + name, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Go-Token": token },
    body: JSON.stringify(data),
  });
  if (r.status === 403) throw Error("连接已失效，请重新打开 SSH 工作台");
  if (name === "audio" && r.ok) return r.blob();
  const o = await r.json();
  if (o.error || !r.ok) throw Error(o.error || "请求失败");
  return o;
}
function blank() {
  opened = "";
  original = "";
  $("editor").value = "";
  $("name").value = "";
}
function canLeave() {
  return original === $("editor").value || confirm("放弃尚未保存的文件改动？");
}
async function switchTo(id) {
  if (!canLeave()) return;
  blank();
  $("prompt").value = "";
  $("query").value = "";
  await api("sessions", { op: "switch", id });
  await refresh();
}
function drawEvents(el, data) {
  el.replaceChildren();
  for (const e of data) {
    const a = make("div", "", "card " + e.kind);
    a.append(make("small", (labels[e.kind] || e.kind) + "　" + time(e.ts)), make("pre", e.text));
    if (["assistant", "note"].includes(e.kind)) {
      a.append(
        btn("放入编辑器", async () => {
          if (!canLeave()) return;
          blank();
          $("name").value = "记录-" + e.id + ".md";
          $("editor").value = e.text;
          await show("files");
        }),
      );
      a.append(
        btn("合成语音", async () => {
          if (confirm("使用个人 MAP 额度合成语音？"))
            await enqueue({ kind: "chat", model: "VoxCPM2", text: e.text });
        }),
      );
    }
    el.append(a);
  }
}
async function enqueue(job) {
  const a = await api("tasks", { op: "add", ...job });
  toast("任务 #" + a.id + " 已提交");
  await refresh();
}
async function show(id) {
  tab = id;
  for (const n in tabs) {
    $(n).hidden = n !== id;
    $("nav-" + n).classList.toggle("active", n === id);
  }
  $("title").textContent = tabs[id];
  last = "";
  await refresh();
}
async function refresh(auto = false) {
  const h = await api("home");
  if (session && session !== h.session.id) {
    if ($("editor").value !== original) {
      toast("当前会话已被切换。请先下载编辑内容再刷新页面");
      return;
    }
    blank();
    $("prompt").value = "";
    $("image").value = "";
  }
  session = h.session.id;
  $("state").textContent =
    "板端在线 · " +
    h.available_mib +
    " MiB 可用 · 排队 " +
    (h.counts.pending || 0) +
    " · " +
    (h.key === "yes" ? "个人 Key 已配置" : "未配置个人 Key");
  if (!auto || $("sid").value !== session) {
    const r = await api("sessions");
    $("sid").replaceChildren(
      ...r.sessions.map((x) => new Option(x.name, x.id, false, x.active === "1")),
    );
  }
  if (tab === "chat" || tab === "logs") {
    const items = (await api("history", { query: tab === "logs" ? $("query").value : "" })).events;
    const snapshot = JSON.stringify([items, h.next, h.counts.pending]);
    if (auto && last === snapshot) return;
    last = snapshot;
    if (tab === "chat") {
      const a = items
        .filter((e) =>
          ["assistant", "user", "note", "error", "file", "result", "tool"].includes(e.kind),
        )
        .reverse();
      drawEvents($("chats"), a);
      if (!a.length)
        $("chats").append(
          make(
            "div",
            "在开发板点「开始语音」，或在这里输入文字、上传图片。对话和工具结果会同步显示。",
            "card",
          ),
        );
      $("review").replaceChildren();
      for (const j of h.next || []) {
        const a = make("div", "", "card warn");
        a.append(
          make(
            "small",
            "待确认 #" +
              j.id +
              " · " +
              (labels[j.kind] || j.kind) +
              (j.period !== "0" ? " · 每 " + j.period + " 秒" : ""),
          ),
          make("pre", j.text),
        );
        if (["app", "gesture"].includes(j.kind)) a.append(make("p", "在板子上确认打开"));
        else
          a.append(
            btn("确认执行", async () => {
              if (!j.model || confirm("使用个人 MAP 积分执行模型任务？")) {
                await api("tasks", { op: "approve", id: j.id });
                await refresh();
              }
            }),
          );
        a.append(
          btn("拒绝", async () => {
            await api("tasks", { op: "cancel", id: j.id });
            await refresh();
          }),
        );
        $("review").append(a);
      }
      if (+h.counts.pending)
        $("chats").append(make("div", "后台处理中，可继续提交或到任务页取消。", "card"));
    } else drawEvents($("events"), items);
  } else if (tab === "jobs") {
    const jobs = (await api("tasks")).jobs;
    if (auto && last === JSON.stringify(jobs)) return;
    last = JSON.stringify(jobs);
    $("board").replaceChildren();
    for (const j of jobs) {
      let a = make("div", "", "card");
      a.append(
        make(
          "small",
          "#" +
            j.id +
            "　" +
            labels[j.state] +
            "　" +
            (j.model || labels[j.kind]) +
            "　" +
            time(j.due) +
            "　会话 " +
            j.sid +
            (+j.period ? "　每 " + j.period + " 秒" : ""),
        ),
        make("pre", j.text),
        make("pre", j.output),
      );
      if (j.state === "review" && !["app", "gesture"].includes(j.kind))
        a.append(
          btn("确认执行", async () => {
            if (confirm("确定开始任务？模型任务会按量计费。")) {
              await api("tasks", { op: "approve", id: j.id });
              await refresh();
            }
          }),
        );
      if (j.state === "review" && ["app", "gesture"].includes(j.kind))
        a.append(make("p", "请在开发板 MiniCPM Go 上确认操作", "warn"));
      if (["paused", "queued"].includes(j.state))
        a.append(
          btn(j.state === "paused" ? "恢复" : "暂停", async () => {
            if (j.state === "paused" && j.model && !confirm("恢复后模型将按用量计费，确定继续？"))
              return;
            await api("tasks", { op: j.state === "paused" ? "resume" : "pause", id: j.id });
            await refresh();
          }),
        );
      if (["review", "running", "queued", "pc_wait", "paused"].includes(j.state))
        a.append(
          btn("取消", async () => {
            await api("tasks", { op: "cancel", id: j.id });
            await refresh();
          }),
        );
      if (j.model === "VoxCPM2" && j.state === "done")
        a.append(
          btn("载入音频", async () => {
            const pl = make("audio");
            pl.controls = true;
            pl.src = URL.createObjectURL(await api("audio", { id: j.id }));
            a.append(pl);
          }),
        );
      $("board").append(a);
    }
    if (!jobs.length) $("board").append(make("p", "还没有任务。", "muted"));
  } else if (tab === "files" && !auto) {
    const files = (await api("files", { name: $("search").value })).files;
    $("list").replaceChildren(
      ...files.map((f) =>
        btn(f.name + " · " + f.size + " B", async () => {
          if (!canLeave()) return;
          const r = await api("files", { op: "read", name: f.name });
          if (+r.size > 48000) toast("文件较大，仅预览前 48 KB。完整文件请用 SFTP 取回");
          opened = $("name").value = f.name;
          original = $("editor").value = r.text;
        }),
      ),
    );
  } else if (tab === "apps" && !auto) {
    const r = await api("apps");
    $("targets").replaceChildren(
      ...r.apps.map((a) =>
        btn(a.name, async () => {
          toast((await api("apps", { op: "open", app: a.id })).message);
        }),
      ),
    );
    $("pc").replaceChildren(
      ...Object.entries({
        status: "状态",
        files: "文件列表",
        git: "Git 状态",
        build: "Python 语法检查",
      }).map(([action, title]) => btn(title, () => enqueue({ kind: "pc", text: action }))),
    );
  }
}
for (const [id, title] of Object.entries(tabs)) {
  const b = btn(title, () => show(id));
  b.id = "nav-" + id;
  $("nav").append(b);
}
$("sid").onchange = safe(() => switchTo($("sid").value));
$("new").onclick = safe(async () => {
  const name = prompt("会话名称");
  if (name && canLeave()) {
    blank();
    await api("sessions", { op: "new", name });
    await show("chat");
  }
});
$("rename").onclick = safe(async () => {
  let name = prompt("新名称");
  if (name) {
    await api("sessions", { op: "rename", name });
    await refresh();
  }
});
$("fork").onclick = safe(async () => {
  const name = prompt("分支名称 · 复制最近对话，不复制文件或任务");
  if (name && canLeave()) {
    blank();
    await api("sessions", { op: "fork", _sid: session, name });
    await show("chat");
  }
});
$("model").onchange = () => {
  const m = $("model").value;
  $("image").classList.toggle("hide", !/^MiniCPM-(V|OCR)/.test(m));
  $("prompt").placeholder =
    m === "MiniCPM-OCR-Jev"
      ? "上传原图并在这里粘贴同一段文字的 OCR 候选"
      : m === "MiniCPM-OCR-1.0"
        ? "上传文档 JPEG 将自动转为 Markdown，文本框内容不作为指令"
        : m === "VoxCPM2"
          ? "输入需要朗读的文字"
          : "输入问题，Ctrl + Enter 提交";
};
$("note").onclick = safe(async () => {
  await api("note", { text: $("prompt").value });
  $("prompt").value = "";
  await refresh();
});
$("send").onclick = safe(async () => {
  const data = { kind: "chat", text: $("prompt").value, model: $("model").value };
  if (data.model === "MiniCPM-OCR-1.0") data.text = "将文档解析为 Markdown";
  if (!$("image").classList.contains("hide")) {
    const f = $("image").files[0];
    if (!f || f.size > 2000000) throw Error("请选择 2 MB 以内的 JPEG");
    const reader = new FileReader();
    data.image = await new Promise((ok, bad) => {
      reader.onload = () => ok(reader.result.split(",")[1]);
      reader.onerror = bad;
      reader.readAsDataURL(f);
    });
  }
  await enqueue(data);
  $("prompt").value = "";
  $("image").value = "";
  if (data.model === "VoxCPM2") await show("jobs");
});
$("prompt").onkeydown = (e) => {
  if (e.ctrlKey && e.key === "Enter") $("send").click();
};
$("queue").onclick = safe(async () => {
  const data = {
    kind: $("kind").value,
    text: $("text").value,
    delay: Number($("delay").value),
    period: Number($("period").value),
  };
  if (
    (data.period || data.kind === "chat") &&
    !confirm(
      "授权 " +
        data.kind +
        " 任务，延时 " +
        data.delay +
        " 秒，周期 " +
        data.period +
        " 秒？模型调用会计费。",
    )
  )
    return;
  await enqueue(data);
});
$("refresh").onclick = $("filter").onclick = safe(() => refresh());
$("search").oninput = safe(() => refresh());
$("export").onclick = safe(() => enqueue({ kind: "export" }));
$("create").onclick = () => {
  if (canLeave()) blank();
};
$("save").onclick = safe(async () => {
  if (opened && opened !== $("name").value) throw Error("改名请使用改名按钮");
  if (opened && !confirm("保存修改到 " + opened + "？")) return;
  await api("files", {
    op: opened ? "save" : "create",
    name: $("name").value,
    text: $("editor").value,
    original,
  });
  opened = $("name").value;
  original = $("editor").value;
  toast("已保存");
  await refresh();
});
$("move").onclick = safe(async () => {
  await api("files", { op: "rename", name: opened, to: $("name").value });
  opened = $("name").value;
  await refresh();
});
$("archive").onclick = safe(async () => {
  if (opened && confirm("将 " + opened + " 移到归档？")) {
    await api("files", { op: "archive", name: opened });
    blank();
    await refresh();
  }
});
$("download").onclick = () => {
  const a = make("a");
  a.href = URL.createObjectURL(new Blob([$("editor").value]));
  a.download = $("name").value || "note.txt";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
};
$("attach").onclick = safe(async () => {
  $("prompt").value += "\n" + $("name").value + "\n" + $("editor").value;
  await show("chat");
});
safe(() => show("chat"))();
setInterval(
  safe(async () => {
    if (document.hidden || syncing) return;
    syncing = true;
    try {
      await refresh(true);
    } finally {
      syncing = false;
    }
  }),
  4000,
);
