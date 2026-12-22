"""Static community client. No CDN, telemetry, local storage or login material."""

HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>松果文字社区 · MiniCPM Go</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#173336;background:#f5f5ef;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}
header,main{max-width:1110px;margin:0 auto;padding:24px}header,.line{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
header{padding-block:32px 12px}main{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(300px,1fr);gap:24px}
article,aside section,dialog{padding:21px;background:white;border:1px solid #dfe6df;border-radius:17px;margin-bottom:14px}
h1,h2,h3,p{margin:0 0 9px}h1{font-size:31px;letter-spacing:1px}h2{font-size:19px}h3{font-size:18px}
small,.hint{font-size:13px;color:#54706f}strong{color:#087768}input,textarea,button,a{font:inherit;border-radius:9px;padding:9px 14px}
input,textarea{width:100%;border:1px solid #c9d5cd;background:#fafbf8;margin:4px 0 12px}textarea{resize:vertical}
button,a{border:0;cursor:pointer;color:#165a50;background:#e4f1eb;text-decoration:none}button.primary{background:#106556;color:white}
button:hover,a:hover{filter:brightness(.94)}button:disabled{opacity:.48;cursor:default}.danger{color:#963e32;background:#f8eeea}
.brand{font-size:12px;letter-spacing:2px;color:#436962;font-weight:700}#notice{color:#955128;min-height:22px}
summary{cursor:pointer;color:#166858;margin:12px 0}pre{white-space:pre-wrap;font:inherit;overflow-wrap:anywhere;background:#f4f7f5;padding:14px;border-radius:8px}
dialog{width:min(570px,94vw);color:inherit;margin:auto;max-height:88vh}dialog::backdrop{background:#12261f85}
article p,h3{overflow-wrap:anywhere}#previewText{max-height:40vh;overflow:auto}#signed{margin-bottom:14px}
@media(max-width:740px){main{grid-template-columns:1fr}header,main{padding:14px}aside{grid-row:1}h1{font-size:26px}}
</style>
<header><div><div class="brand">MINICPM GO　 / 　文字插件</div><h1>松果文字社区</h1>
<div class="hint">自托管实例 · 这里的公开内容对能访问该实例的人可见</div></div><button id="refresh">刷新列表</button></header>
<main><section><div class="line"><h2>最近发布</h2><small id="page"></small></div>
<div id="feed"></div><div class="line"><button id="newer">上一页</button><button id="older">下一页</button></div></section>
<aside><div id="notice" role="status"></div><section id="entry">
<h2>社区账号</h2><label>公开昵称<input id="name" maxlength="24" autocomplete="username"></label>
<label>密码<input type="password" id="password" maxlength="128" placeholder="至少 10 个字符" autocomplete="current-password"></label>
<label>注册邀请码<input id="invite" type="password" placeholder="仅注册时需要，见启动窗口" autocomplete="off"></label>
<div class="line"><button id="register">注册并登录</button><button class="primary" id="login">登录</button></div></section>
<section id="writer" hidden><div class="line" id="signed"><strong id="me"></strong><button id="pair">配对松果 CAM</button><button id="logout">退出登录</button></div>
<p id="pairCode" role="status"></p>
<h2>分享文字插件</h2><label>名称<input id="title" maxlength="40" placeholder="如 会议行动项"></label>
<label>说明<input id="summary" maxlength="160" placeholder="简述用途，可留空"></label>
<label>提示词<textarea id="prompt" maxlength="4000" rows="8" placeholder="编写供模型使用的纯文本指令"></textarea></label>
<p class="hint">预览会把草稿提交给本实例。不要填写个人信息、密钥或私人对话。</p>
<button class="primary" id="review">预览发布内容</button></section>
<section><h2>在松果 CAM 上导入</h2><p>打开电脑上的「远程主机」，选中松果 CAM，点击「板端社区」并登录。</p>
<p>在开发板的「自托管社区」中刷新、查看全文，再选择导入。导入后默认停用。</p>
<small>也可以下载技能包，通过「导入与分享」手动导入。请先检查提示词是否可信。</small></section></aside></main>
<dialog id="check"><h2>确认公开发布</h2><p>以下全部内容和你的昵称将公开。撤回无法收回已保存的副本。</p>
<pre id="previewText"></pre><label><input id="agree" type="checkbox" style="width:auto"> 我已检查全文，并同意在此实例公开</label>
<div class="line"><button id="cancel">返回修改</button><button disabled class="primary" id="publish">确认公开发布</button></div></dialog>
<script src="/app.js"></script></html>"""


JS = r"""'use strict';
const $ = id => document.getElementById(id);
let token = '', user = '', nonce = '', next = 0, cursors = [0];
const message = s => $('notice').textContent = s;
function el(tag, label) {
  const node = document.createElement(tag);
  node.textContent = label;
  return node;
}
function act(button, fn) {
  button.onclick = async () => {
    button.disabled = true;
    message('');
    try { await fn(); }
    catch(e) { message(e.message || '操作未完成，请刷新后重试'); }
    finally { button.disabled = false; }
  };
}
async function api(path, data) {
  const headers = {};
  if (token && data) headers.Authorization = 'Bearer ' + token;
  if (data) headers['Content-Type'] = 'application/json';
  const response = await fetch('/api/' + path, {method:data?'POST':'GET', headers,
      body:data?JSON.stringify(data):undefined, redirect:'error', credentials:'omit'});
  const result = await response.json();
  if (response.status === 401) account({});
  if (!response.ok) throw Error(result.error || '请求未完成');
  return result;
}
function account(info) {
  user = info.name || '';
  token = info.token || '';
  nonce = '';
  $('previewText').textContent = '';
  $('agree').checked = false;
  if ($('check').open) $('check').close();
  $('writer').hidden = !token;
  $('entry').hidden = !!token;
  $('me').textContent = user;
  $('pairCode').textContent = '';
  for (let k of ['password','invite','title','summary','prompt']) $(k).value = '';
}
async function load(history) {
  const before = history[history.length-1];
  const result = await api('feed' + (before?'?before='+before:''));
  cursors = history;
  next = result.next;
  $('page').textContent = '第 ' + history.length + ' 页';
  const feed = $('feed');
  feed.replaceChildren();
  if (!result.items.length) feed.append(el('article','还没有发布内容。登录后可分享第一份文字插件。'));
  for (const post of result.items) {
    const card = document.createElement('article');
    const details = document.createElement('details');
    details.append(el('summary','查看完整提示词'),el('pre',post.prompt));
    const link = el('a','下载技能包');
    link.href = '/api/file/' + post.id;
    const row = document.createElement('div');
    row.className = 'line';
    row.append(link);
    if (post.author === user) {
      const remove = el('button','撤回');
      remove.className = 'danger';
      act(remove,async () => {
        if (!confirm('撤回「'+post.title+'」？已下载的副本会保留。')) return;
        await api('withdraw',{id:post.id,confirm:true});
        await load([0]);
      });
      row.append(remove);
    }
    card.append(el('small',post.author+'　·　'+new Date(post.created*1000).toLocaleString()),
                el('h3',post.title),el('p',post.summary),details,row);
    feed.append(card);
  }
  $('newer').hidden = history.length < 2;
  $('older').hidden = !next;
}
for (let path of ['login','register']) act($(path), async () => {
  const form = {name:$('name').value.trim(),password:$('password').value};
  if (path==='register') form.invite = $('invite').value.trim();
  $('password').value = $('invite').value = '';
  account(await api(path,form));
  await load([0]);
});
act($('pair'), async () => {
  const paired = await api('pair',{});
  const box = $('pairCode');
  const message = '一次性配对码 ' + paired.code.match(/.{4}/g).join(' ') + '　2 分钟内有效。设备登录最长 1 小时，电脑退出登录会一并解除。';
  box.textContent = message;
  setTimeout(() => { if (box.textContent===message) box.textContent=''; }, 120000);
});
act($('logout'),async () => {
  try { await api('logout',{}); }
  finally { account({}); $('name').value=''; await load([0]); }
});
act($('review'),async () => {
  const form = {title:$('title').value,summary:$('summary').value,prompt:$('prompt').value};
  const p = await api('preview',form);
  nonce = p.nonce;
  $('previewText').textContent = [p.author,p.title,p.summary,p.prompt].join('\n\n');
  $('agree').checked = false;
  $('publish').disabled = true;
  $('check').showModal();
});
$('agree').onchange = () => $('publish').disabled = !$('agree').checked;
$('cancel').onclick = () => $('check').close();
act($('publish'), async () => {
  if (!$('agree').checked) return;
  $('check').close();
  await api('publish',{nonce,confirm:true});
  for (let id of ['title','summary','prompt']) $(id).value = '';
  message('已公开发布');
  await load([0]);
});
act($('refresh'), () => load([0]));
act($('older'), () => load(cursors.concat(next)));
act($('newer'), () => load(cursors.slice(0,-1)));
load([0]).catch(() => message('请检查本机社区窗口是否仍在运行'));
"""
