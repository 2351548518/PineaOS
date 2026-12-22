// A trusted, single-connection transport process. It never imports Cordis,
// package entry points, user code, session content, MAP tokens or host env.
import fs from "node:fs";
import net from "node:net";
import http from "node:http";
import https from "node:https";
import { createHash } from "node:crypto";
import { TextDecoder } from "node:util";

const versions = ["2025-11-25", "2025-06-18", "2025-03-26"];
const object = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
const alias = (x) =>
  typeof x === "string" &&
  /^[a-z][a-z0-9_-]{0,28}$/.test(x) &&
  !["constructor", "prototype", "list"].includes(x);
const limit = (s, max = 512) =>
  typeof s === "string" &&
  s.length > 0 &&
  Buffer.byteLength(s) <= max &&
  !/[\x00-\x1F\x7F]/.test(s);
const requireOK = (b, code = "invalid") => {
  if (!b) throw new SafeError(code);
};
class SafeError extends Error {}
function digest(value) {
  return createHash("sha256").update(value).digest("hex");
}
function file(name, length) {
  const fd = fs.openSync(
    new URL(name, import.meta.url),
    fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW ?? 0),
  );
  try {
    const st = fs.fstatSync(fd);
    requireOK(st.isFile() && st.size <= length && st.nlink === 1, "policy");
    if (process.platform !== "win32")
      requireOK(
        st.uid === 0 && !(st.mode & 0o022) && (name === "remote-policy.json" || !(st.mode & 0o007)),
        "policy",
      );
    return fs.readFileSync(fd, "utf8");
  } finally {
    fs.closeSync(fd);
  }
}
function grant(request) {
  requireOK(
    object(request) &&
      ["offer", "list", "call"].includes(request.action) &&
      alias(request.service) &&
      typeof request.sid === "string" &&
      /^[1-9]\d{0,17}$/.test(request.sid),
  );
  const policy = file("remote-policy.json", 32768);
  const config = JSON.parse(policy);
  requireOK(
    config.enabled === true &&
      object(config.servers) &&
      Object.hasOwn(config.servers, request.service),
    "disabled",
  );
  const server = config.servers[request.service];
  requireOK(
    object(server) &&
      server.enabled === true &&
      Array.isArray(server.sessions) &&
      server.sessions.includes(request.sid),
    "denied",
  );
  requireOK(limit(server.url, 512) && net.isIPv4(server.ip) && object(server.tools), "policy");
  const url = new URL(server.url);
  requireOK(
    !url.username &&
      !url.password &&
      !url.hash &&
      !url.search &&
      !server.url.includes("@") &&
      !server.url.includes("\\"),
    "endpoint",
  );
  const loop =
    url.protocol === "http:" &&
    url.hostname === "127.0.0.1" &&
    server.ip === "127.0.0.1" &&
    server.loopback === true;
  requireOK(
    loop ||
      (url.protocol === "https:" &&
        /^[a-z0-9][a-z0-9.-]*$/.test(url.hostname) &&
        !net.isIP(url.hostname)),
    "endpoint",
  );
  requireOK(!loop || !server.bearer, "endpoint");
  const secret = server.bearer === true ? file("secret." + request.service, 2048).trim() : "";
  if (server.bearer === true) requireOK(/^[A-Za-z0-9_.~+/=-]{8,2048}$/.test(secret), "credential");
  requireOK(!Object.hasOwn(server, "headers") && !Object.hasOwn(server, "command"), "policy");
  requireOK(
    Object.keys(server.tools).length > 0 && Object.keys(server.tools).length <= 8,
    "policy",
  );
  const keys = new Set();
  for (const [key, tool] of Object.entries(server.tools)) {
    requireOK(
      alias(key) &&
        object(tool) &&
        tool.readOnly === true &&
        limit(tool.description, 280) &&
        limit(tool.name, 128) &&
        /^[a-zA-Z0-9_.-]+$/.test(tool.name) &&
        !keys.has(tool.name) &&
        object(tool.fields),
      "policy",
    );
    keys.add(tool.name);
    requireOK(
      Object.keys(tool.fields).length <= 10 &&
        Object.entries(tool.fields).every(
          ([field, type]) =>
            /^[a-zA-Z][a-zA-Z0-9_-]{0,39}$/.test(field) &&
            !["constructor", "prototype"].includes(field) &&
            ["integer", "string", "number", "boolean"].includes(type),
        ),
      "policy",
    );
  }
  const data = request.granted;
  if (data !== null) {
    requireOK(
      object(data) && JSON.stringify(data).length <= 2400 && Object.keys(data).length <= 10,
      "arguments",
    );
    for (const [field, value] of Object.entries(data)) {
      requireOK(
        /^[a-zA-Z][a-zA-Z0-9_-]{0,39}$/.test(field) &&
          !["constructor", "prototype"].includes(field) &&
          (limit(value, 1000) ||
            typeof value === "boolean" ||
            (Number.isFinite(value) && Math.abs(value) <= Number.MAX_SAFE_INTEGER)),
        "arguments",
      );
    }
  }
  requireOK(
    request.action !== "call" ||
      (data !== null && alias(request.name) && Object.hasOwn(server.tools, request.name)),
    "arguments",
  );
  requireOK(request.action !== "list" || data === null, "arguments");
  const revision = digest(JSON.stringify([policy, secret]));
  function current() {
    requireOK(
      file("remote-policy.json", 32768) === policy &&
        (!secret || file("secret." + request.service, 2048).trim() === secret),
      "revoked",
    );
  }
  return { server, url, loop, secret, current, revision };
}
function eligible(rules, approved) {
  if (approved === null) return true;
  return (
    Object.keys(approved).length === Object.keys(rules).length &&
    Object.entries(rules).every(
      ([k, t]) =>
        Object.hasOwn(approved, k) &&
        (t === "integer" ? Number.isSafeInteger(approved[k]) : typeof approved[k] === t),
    )
  );
}
function matched(schema, fields) {
  if (
    !object(schema) ||
    schema.type !== "object" ||
    !object(schema.properties ?? {}) ||
    !Array.isArray(schema.required ?? []) ||
    (schema.required ?? []).some((k) => !Object.hasOwn(fields, k))
  )
    return false;
  return Object.entries(fields).every(([k, t]) => schema.properties?.[k]?.type === t);
}
function parsePacket(source, id) {
  const value = JSON.parse(source);
  requireOK(object(value) && value.jsonrpc === "2.0", "protocol");
  if (
    !Object.hasOwn(value, "id") &&
    typeof value.method === "string" &&
    value.method.startsWith("notifications/")
  ) {
    requireOK(value.method !== "notifications/tools/list_changed", "changed");
    return undefined;
  }
  requireOK(value.id === id && !Object.hasOwn(value, "error") && object(value.result), "response");
  return value.result;
}
async function decode(response, id) {
  const type = String(response.headers["content-type"] ?? "")
    .split(";")[0]
    .trim()
    .toLowerCase();
  const sse = type === "text/event-stream";
  requireOK(sse || type === "application/json", "content");
  const decoder = new TextDecoder("utf8", { fatal: true });
  let text = "",
    bytes = 0;
  for await (const chunk of response) {
    bytes += chunk.length;
    requireOK(bytes <= 131072, "size");
    text += decoder.decode(chunk, { stream: true });
    if (!sse) continue;
    let sep;
    while ((sep = text.match(/\r?\n\r?\n/))) {
      const lines = text.slice(0, sep.index).split(/\r?\n/);
      text = text.slice(sep.index + sep[0].length);
      const event = lines
        .filter((x) => x.startsWith("data:"))
        .map((x) => x.slice(5).trimStart())
        .join("\n");
      if (!event) continue;
      const parsed = parsePacket(event, id);
      if (parsed !== undefined) return parsed;
    }
  }
  text += decoder.decode();
  requireOK(!sse, "incomplete");
  const parsed = parsePacket(text, id);
  requireOK(parsed !== undefined, "incomplete");
  return parsed;
}
function connect(auth) {
  const { url, server, current, secret, loop } = auth;
  const end = Date.now() + 8700;
  let session = "",
    protocol = "",
    id = 0;
  // Pin an administrator-specified address without using DNS, environment
  // proxies, redirects, credential templates or a previous request's cookies.
  async function post(method, params = {}, notify = false, close = false) {
    current();
    const timeout = Math.min(close ? 500 : 3900, end - Date.now());
    requireOK(timeout > 0, "timeout");
    const packet = { jsonrpc: "2.0", method, params };
    if (!notify) packet.id = ++id;
    const body = close ? "" : JSON.stringify(packet);
    const headers = {
      Accept: "application/json, text/event-stream",
      "Content-Type": "application/json",
      "Content-Length": Buffer.byteLength(body),
      "Accept-Encoding": "identity",
    };
    if (session) headers["Mcp-Session-Id"] = session;
    if (protocol) headers["MCP-Protocol-Version"] = protocol;
    if (secret) headers["Authorization"] = "Bearer " + secret;
    const response = await new Promise((resolve, reject) => {
      const req = (loop ? http : https).request(
        url,
        {
          method: close ? "DELETE" : "POST",
          headers,
          agent: false,
          maxHeaderSize: 16384,
          signal: AbortSignal.timeout(timeout),
          family: 4,
          autoSelectFamily: false,
          lookup: (_name, _opts, cb) => cb(null, server.ip, 4),
          rejectUnauthorized: true,
          minVersion: "TLSv1.2",
        },
        resolve,
      );
      req.once("error", reject);
      req.end(body);
    });
    try {
      current();
      if (close) return;
      if (notify) {
        requireOK(response.statusCode === 202, "notification");
        return;
      }
      requireOK(response.statusCode === 200, "http");
      if (method === "initialize" && response.headers["mcp-session-id"] !== undefined) {
        session = response.headers["mcp-session-id"];
        requireOK(typeof session === "string" && /^[\x21-\x7e]{1,256}$/.test(session), "session");
      }
      const out = await decode(response, packet.id);
      current();
      return out;
    } finally {
      response.destroy();
    }
  }
  return {
    async init() {
      const ret = await post("initialize", {
        protocolVersion: versions[0],
        capabilities: {},
        clientInfo: { name: "MiniCPM-Go", version: "52" },
      });
      requireOK(
        versions.includes(ret.protocolVersion) &&
          object(ret.capabilities?.tools) &&
          limit(ret.serverInfo?.name),
        "protocol",
      );
      protocol = ret.protocolVersion;
      await post("notifications/initialized", {}, true);
    },
    async tools() {
      const table = new Map(),
        seen = new Set();
      for (let i = 0; i < 4; i++) {
        const page = await post("tools/list", i ? { cursor: [...seen].at(-1) } : {});
        requireOK(Array.isArray(page.tools) && page.tools.length <= 128, "directory");
        for (const tool of page.tools) {
          requireOK(limit(tool?.name, 128) && !table.has(tool.name), "directory");
          table.set(tool.name, tool);
        }
        if (page.nextCursor == null) return table;
        requireOK(limit(page.nextCursor, 512) && !seen.has(page.nextCursor), "cursor");
        seen.add(page.nextCursor);
      }
      throw new SafeError("pages");
    },
    async call(name, args) {
      const data = await post("tools/call", { name, arguments: args });
      requireOK(
        !data.isError &&
          Array.isArray(data.content) &&
          data.content.length >= 1 &&
          data.content.length <= 8,
        "tool",
      );
      const text = data.content
        .map((c) => {
          requireOK(c.type === "text" && typeof c.text === "string", "tool");
          return c.text;
        })
        .join("\n");
      requireOK(
        text.trim() &&
          Buffer.byteLength(text) <= 4600 &&
          !/[\x00-\x08\x0b\x0c\x0e-\x1F\x7F]/.test(text),
        "size",
      );
      requireOK(!secret || !text.includes(secret), "credential");
      return text;
    },
    async close() {
      if (session) await post("DELETE", {}, true, true).catch(() => {});
    },
  };
}
async function execute(req) {
  const auth = grant(req);
  const candidates = Object.entries(auth.server.tools).filter(([, t]) =>
    eligible(t.fields, req.granted),
  );
  requireOK(
    candidates.length && (!req.name || candidates.some(([key]) => key === req.name)),
    "arguments",
  );
  const client = connect(auth);
  try {
    await client.init();
    const remote = await client.tools();
    const visible = [],
      evidence = [];
    for (const [key, entry] of candidates) {
      const tool = remote.get(entry.name);
      if (
        !tool ||
        tool.annotations?.readOnlyHint === false ||
        tool.annotations?.destructiveHint === true ||
        !matched(tool.inputSchema, entry.fields)
      )
        continue;
      visible.push({ key, description: entry.description });
      evidence.push([key, tool.name, tool.inputSchema, tool.annotations]);
    }
    requireOK(visible.length, "unavailable");
    const lease = digest(
      JSON.stringify([req.sid, req.service, req.granted, auth.revision, evidence]),
    );
    auth.current();
    if (req.action === "offer") return { lease, tools: visible };
    requireOK(req.lease === lease, "changed");
    if (req.action === "list") return { tools: visible };
    requireOK(
      visible.some((v) => v.key === req.name),
      "denied",
    );
    const text = await client.call(auth.server.tools[req.name].name, req.granted);
    auth.current();
    return { text };
  } finally {
    await client.close();
  }
}
function load() {
  let used = 0;
  const bytes = Buffer.alloc(10000);
  while (used < bytes.length) {
    const n = fs.readSync(0, bytes, used, bytes.length - used, null);
    if (!n) break;
    used += n;
    const end = bytes.indexOf(10);
    if (end >= 0 && end < used)
      return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, end)));
  }
  throw new SafeError("packet");
}
let result;
try {
  result = await execute(load());
} catch (err) {
  result = { error: err instanceof SafeError ? err.message : "transport" };
}
const frame = Buffer.from(JSON.stringify(result) + "\n");
for (let off = 0; off < frame.length; ) off += fs.writeSync(1, frame, off, frame.length - off);
