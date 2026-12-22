// Standard line-framed MCP over stdin/stdout. systemd may bind both to one AF_UNIX
// connection. Synchronous reads avoid loading Node's network layer in node-guard.
import { readFileSync, readSync, writeSync } from "node:fs";
import { TextDecoder } from "node:util";
import { Context } from "@deepseek-ai/cordis";
import { ToolsService, validateJsonSchemaValue } from "@deepseek-ai/dsh-tools";
const versions = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const policy = JSON.parse(readFileSync(new URL("./registry.json", import.meta.url), "utf8"));
const validName = (x) => typeof x === "string" && /^[a-z][a-z0-9_-]{0,45}$/.test(x);
const object = (x) => !!x && typeof x === "object" && !Array.isArray(x);
const decoder = new TextDecoder("utf-8", { fatal: true });
const registry = new Map();
const scopes = [];
const err = (code, message) => ({ error: { code, message } });
const ok = (result) => ({ result });
const answer = (text, isError = false) => ok({ content: [{ type: "text", text }], isError });
console.log = console.warn = console.info = () => {};
let phase = "new";
let ready = false;
function sanitize(v, depth = 0) {
  if (depth > 12) throw Error("depth");
  if (typeof v === "string" && (v.includes("\x00") || Buffer.byteLength(v) > 6500))
    throw Error("size");
  if (typeof v === "number" && !Number.isFinite(v)) throw Error("number");
  if (Array.isArray(v) && v.length > 256) throw Error("size");
  if (v && typeof v === "object") {
    for (const [k, item] of Object.entries(v)) {
      if (["__proto__", "prototype", "constructor"].includes(k) || k.length > 100)
        throw Error("key");
      sanitize(item, depth + 1);
    }
  }
}
async function loadPlugin(grant) {
  const ctx = new Context();
  // ToolsService requires a prompt sink. No plugin is allowed to alter the Agent prompt.
  ctx.provide("systemPrompt", {
    tools() {
      return () => {};
    },
  });
  scopes.push(ctx);
  const legacy = new WeakSet();
  class BoardTools extends ToolsService {
    register(spec) {
      if (!validName(spec?.name) || typeof spec.execute !== "function") throw Error("bad tool");
      if (!spec.output?.schema) {
        spec = {
          ...spec,
          output: {
            render: (_, v) => [{ type: "text", text: String(v) }],
            schema: { type: "string" },
          },
        };
        legacy.add(spec);
      }
      return super.register(spec);
    }
  }
  // Cordis' real plugin/injection lifecycle. No session, key, files or user
  // directory is provided to the plugin. A nested service stays in its own ctx.
  const defs = {
    include(d) {
      this.tools = d;
      return () => {
        delete this.tools;
      };
    },
    get(n, scope) {
      return this.tools.get(n, scope);
    },
    getAll(scope) {
      return this.tools.getAll(scope);
    },
  };
  const fiber = ctx.plugin(BoardTools, {});
  await fiber.await();
  ctx.tools.setRoot(defs);
  const base = new URL("./plugins/" + grant.package + "/", import.meta.url);
  const pkg = JSON.parse(readFileSync(new URL("package.json", base), "utf8"));
  const url = new URL(pkg.main || "index.js", base);
  if (pkg.name !== grant.package || !url.href.startsWith(base.href)) throw Error("entry");
  const mod = await import(url.href);
  const plugin = ctx.plugin(mod.apply ? mod : mod.default, pkg.pineacam?.config ?? {});
  await plugin.await();
  for (const runtime of ctx.registry.values()) for (const f of runtime.fibers) await f.await();
  if (plugin.state !== 2) throw Error("service unavailable");
  for (const permit of grant.tools) {
    const name = permit.name;
    const spec = ctx.tools.get(name);
    if (!validName(name) || registry.has(name) || !spec || registry.size >= 16)
      throw Error("tool grant");
    const schema = structuredClone(spec.parameters);
    if (!schema || !schema.type) {
      // Legacy dsh-tools definitions used a map of fields with required flags.
      if (!legacy.has(spec) || !object(schema)) throw Error("schema");
      const fields = {},
        required = [];
      for (const [key, item] of Object.entries(schema)) {
        if (item.required === true) required.push(key);
        fields[key] = { ...item };
        delete fields[key].required;
      }
      addTool({ type: "object", properties: fields, required });
    } else addTool(schema);
    function addTool(inputSchema) {
      if (
        inputSchema.type !== "object" ||
        !object(inputSchema.properties ?? {}) ||
        JSON.stringify(inputSchema).length > 1800
      )
        throw Error("unsupported schema");
      inputSchema.additionalProperties = false;
      registry.set(name, {
        ctx,
        spec,
        descriptor: {
          name,
          description: permit.description,
          inputSchema,
          annotations: {
            readOnlyHint: true,
            destructiveHint: false,
            idempotentHint: true,
            openWorldHint: false,
          },
        },
      });
    }
  }
}
async function init() {
  if (ready) return;
  if (policy.enabled !== true) throw Error("disabled");
  for (const grant of policy.packages) await loadPlugin(grant);
  ready = true;
}
async function request(method, params) {
  if (method === "ping") return ok({});
  if (method === "initialize") {
    if (phase !== "new") return err(-32600, "Already initialized");
    if (
      typeof params.protocolVersion !== "string" ||
      !object(params.capabilities) ||
      typeof params.clientInfo?.name !== "string" ||
      typeof params.clientInfo?.version !== "string"
    )
      return err(-32602, "Invalid initialization");
    phase = "starting";
    return ok({
      protocolVersion: versions.includes(params.protocolVersion)
        ? params.protocolVersion
        : versions[0],
      capabilities: { tools: { listChanged: false } },
      serverInfo: { name: "pineacam-cordis", version: "1.0.0" },
    });
  }
  if (phase !== "ready") return err(-32002, "Not initialized");
  if (!["tools/list", "tools/call"].includes(method)) return err(-32601, "Method not found");
  await init();
  if (method === "tools/list") {
    if (params.cursor != null) return err(-32602, "Invalid cursor");
    return ok({ tools: Array.from(registry.values(), (x) => x.descriptor) });
  }
  const name = params.name;
  const tool = registry.get(name);
  if (!tool) return err(-32602, "Unknown tool");
  const args = params.arguments === undefined ? {} : params.arguments;
  if (!object(args)) return err(-32602, "Invalid arguments");
  const { ctx, spec, descriptor } = tool;
  if (
    Object.keys(args).some((k) => !Object.hasOwn(descriptor.inputSchema.properties ?? {}, k)) ||
    validateJsonSchemaValue(descriptor.inputSchema, args).length
  )
    return answer("参数与工具定义不匹配。", true);
  const exec = { signal: AbortSignal.timeout(2200), sessionId: "mcp-temporary", name, args };
  if (ctx.tools.checkGuards(exec)) return answer("插件拒绝执行。", true);
  try {
    const value = await spec.execute(args, exec);
    if (exec.signal.aborted || validateJsonSchemaValue(spec.output.schema, value).length)
      return answer("插件超时或输出未通过校验。", true);
    const text = typeof value === "string" ? value : JSON.stringify(value);
    if (!text || Buffer.byteLength(text) > 5500 || text.includes("\x00"))
      return answer("插件未返回有效短文本。", true);
    return answer(text);
  } catch {
    return answer("插件执行失败。", true);
  }
}
async function line(bytes) {
  let r;
  try {
    r = JSON.parse(decoder.decode(bytes));
  } catch {
    return send(null, err(-32700, "Parse error"));
  }
  if (!object(r) || r.jsonrpc !== "2.0" || typeof r.method !== "string")
    return send(null, err(-32600, "Invalid Request"));
  if (!Object.hasOwn(r, "id")) {
    if (r.method === "notifications/initialized" && phase === "starting") phase = "ready";
    return;
  }
  if (!(Number.isSafeInteger(r.id) || (typeof r.id === "string" && r.id.length <= 128)))
    return send(null, err(-32600, "Invalid id"));
  if (r.params !== undefined && !object(r.params)) return send(r.id, err(-32602, "Invalid params"));
  try {
    sanitize(r.params);
  } catch {
    return send(r.id, err(-32602, "Invalid params"));
  }
  let response;
  try {
    response = await request(r.method, r.params ?? {});
  } catch {
    response = err(-32603, "Plugin runtime unavailable");
  }
  send(r.id, response);
}
function send(id, body) {
  let data = Buffer.from(JSON.stringify({ jsonrpc: "2.0", id, ...body }) + "\n");
  if (data.length > 32000)
    data = Buffer.from(
      JSON.stringify({ jsonrpc: "2.0", id, ...err(-32603, "Response too large") }) + "\n",
    );
  for (let i = 0; i < data.length; ) i += writeSync(1, data, i, data.length - i);
}
const block = Buffer.alloc(4096);
let pending = Buffer.alloc(0),
  frames = 0,
  size = 0;
try {
  while (frames < 24) {
    const n = readSync(0, block, 0, block.length, null);
    if (!n) break;
    size += n;
    if (size > 65536) break;
    pending = Buffer.concat([pending, block.subarray(0, n)]);
    let end;
    while ((end = pending.indexOf(10)) >= 0) {
      if (end > 12288 || ++frames > 24) throw Error("frame limit");
      if (end > 0) await line(pending.subarray(0, end));
      pending = pending.subarray(end + 1);
    }
    if (pending.length > 12288) break;
  }
} finally {
  for (const scope of scopes) await scope.fiber.dispose();
}
