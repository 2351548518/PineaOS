// node --test tests/send.test.cjs. No Bluetooth stack or real clock required.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const html = fs.readFileSync(path.join(__dirname, "../tools/send.html"), "utf8");
const source = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const uuid = (n) => "6e40000" + n + "-b5a3-f393-e0a9-e50e24dcca9e";

function fake({ secure = true, supported = true } = {}) {
  const log = [];
  const timers = new Map();
  function after(fn, ms) {
    timers.set(fn, ms);
    return fn;
  }
  function advance(ms) {
    for (const [fn, delay] of Array.from(timers)) {
      if (delay <= ms && timers.delete(fn)) fn();
      else if (timers.has(fn)) timers.set(fn, delay - ms);
    }
  }
  const target = () =>
    Object.assign(new EventTarget(), { value: "", dataset: {}, textContent: "" });
  const ids = Object.fromEntries(
    Array.from(html.matchAll(/ id="([a-z]+)"/g), (m) => [m[1], target()]),
  );
  const tx = target(),
    rx = target(),
    device = target();
  function notify(data) {
    const bytes = new TextEncoder().encode(data);
    tx.value = new DataView(bytes.buffer);
    tx.dispatchEvent(new Event("characteristicvaluechanged"));
  }
  tx.startNotifications = async () => {
    log.push("subscribe");
  };
  rx.writeValueWithResponse = async (bytes) => {
    log.push("write " + new TextDecoder().decode(bytes));
  };
  const service = {
    async getCharacteristic(id) {
      if (id === uuid(2)) return rx;
      assert.equal(id, uuid(3));
      return tx;
    },
  };
  device.name = "PineaCAM";
  device.gatt = {
    async connect() {
      log.push("connect");
      return this;
    },
    async getPrimaryService(id) {
      assert.equal(id, uuid(1));
      return service;
    },
    disconnect() {
      log.push("disconnect");
    },
  };
  const bluetooth = {
    async requestDevice(options) {
      assert.deepEqual(JSON.parse(JSON.stringify(options)), { filters: [{ services: [uuid(1)] }] });
      log.push("choose");
      return device;
    },
  };
  const context = {
    TextEncoder,
    TextDecoder,
    window: Object.assign(target(), { isSecureContext: secure }),
    navigator: supported ? { bluetooth } : {},
    document: { getElementById: (id) => ids[id] },
    setTimeout: after,
    clearTimeout: (key) => timers.delete(key),
  };
  vm.runInNewContext(source, context);
  function type(text) {
    ids.text.value = text;
    ids.text.dispatchEvent(new Event("input"));
  }
  async function click(id) {
    if (!ids[id].disabled) ids[id].dispatchEvent(new Event("click"));
    await new Promise((done) => setImmediate(done));
  }
  return { log, ids, device, bluetooth, rx, tx, notify, type, click, advance };
}

test("no web bluetooth or no secure context", async () => {
  for (const opts of [{ secure: false }, { supported: false }]) {
    const a = fake(opts);
    a.type("hello");
    assert.ok(a.ids.connect.disabled && a.ids.send.disabled);
    assert.match(a.ids.status.textContent, /localhost|Web Bluetooth/);
    assert.deepEqual(a.log, []);
  }
});
test("only explicit actions, subscribed before writing, single flight, exact ACK and cooldown", async () => {
  const a = fake();
  a.type("你好呀");
  assert.deepEqual(a.log, []);
  await a.click("connect");
  assert.deepEqual(a.log, ["choose", "connect", "subscribe"]);
  a.notify("OK");
  assert.equal(a.ids.text.value, "你好呀");
  await a.click("send");
  await a.click("send");
  assert.deepEqual(a.log.slice(3), ["write 你好呀"]);
  a.notify("other");
  assert.equal(a.ids.text.readOnly, true);
  a.notify("OK");
  assert.equal(a.ids.text.value, "");
  assert.match(a.ids.status.textContent, /确认接收/);
  a.type("再试一次");
  assert.ok(a.ids.send.disabled);
  a.advance(1600);
  await a.click("send");
  a.notify("DECLINED");
  assert.equal(a.ids.text.value, "再试一次");
  assert.match(a.ids.status.textContent, /拒绝/);
  a.advance(31000);
  assert.equal(a.log.length, 5);
});
test("validates Unicode scalar and UTF8 byte limits independently", async () => {
  const a = fake();
  await a.click("connect");
  for (const invalid of ["", "   ", "A\nB", "A\0B", "A".repeat(37), "🎨".repeat(31)]) {
    a.type(invalid);
    assert.ok(a.ids.send.disabled);
  }
  for (const valid of ["字".repeat(36), "🎨".repeat(30)]) {
    a.type(valid);
    assert.equal(a.ids.send.disabled, false);
  }
  assert.match(a.ids.count.textContent, /30\/36.*120\/120/);
});
test("timeout never retries, stale ACK ignored, user can reconnect", async () => {
  const a = fake();
  await a.click("connect");
  a.type("超时");
  await a.click("send");
  a.advance(30000);
  a.notify("OK");
  assert.equal(a.ids.text.value, "超时");
  assert.match(a.ids.status.textContent, /未重发/);
  assert.deepEqual(a.log.slice(3), ["write 超时", "disconnect"]);
  await a.click("connect");
  assert.equal(a.ids.send.disabled, false);
  await a.click("connect");
  assert.ok(a.ids.send.disabled);
});
test("disconnection while writing and late write rejection cannot affect a new link", async () => {
  const a = fake();
  let fail;
  a.rx.writeValueWithResponse = () =>
    new Promise((_, reject) => {
      fail = reject;
    });
  await a.click("connect");
  a.type("重连");
  await a.click("send");
  a.device.dispatchEvent(new Event("gattserverdisconnected"));
  assert.match(a.ids.status.textContent, /未知/);
  await a.click("connect");
  fail(new Error("old session"));
  await new Promise((done) => setImmediate(done));
  assert.equal(a.ids.device.textContent, "PineaCAM");
  a.advance(31000);
  assert.equal(a.ids.send.disabled, false);
});
test("cancel, subscription error and write error leave draft editable", async () => {
  for (const failure of ["cancel", "subscribe", "write"]) {
    const a = fake();
    if (failure === "cancel")
      a.bluetooth.requestDevice = async () => {
        throw new DOMException("cancel", "NotFoundError");
      };
    if (failure === "subscribe")
      a.tx.startNotifications = async () => {
        throw Error("subscribe failed");
      };
    if (failure === "write")
      a.rx.writeValueWithResponse = async () => {
        throw Error("write failed");
      };
    a.type("草稿");
    await a.click("connect");
    await a.click("send");
    assert.ok(a.ids.send.disabled && !a.ids.connect.disabled && !a.ids.text.readOnly);
    assert.equal(a.ids.text.value, "草稿");
    assert.ok(!a.log.includes("write 草稿"));
  }
});
test("notification received while writing only clears draft once the write resolves", async () => {
  const a = fake();
  let resolve;
  a.rx.writeValueWithResponse = () =>
    new Promise((done) => {
      resolve = done;
    });
  await a.click("connect");
  a.type("收到");
  await a.click("send");
  a.notify("OK");
  assert.equal(a.ids.text.value, "收到");
  resolve();
  await new Promise((done) => setImmediate(done));
  assert.equal(a.ids.text.value, "");
});
