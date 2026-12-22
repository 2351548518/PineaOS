// One request, one isolated process. The Kit validates the same manifest,
// action, data feed and effect contracts as the mobile bridge.
import { createTestHost } from "@dsh-go/plugin-kit/testing";
import { Context } from "@deepseek-ai/cordis";
import { ToolsService, validateJsonSchemaValue } from "@deepseek-ai/dsh-tools";
import { syncBuiltinESMExports } from "node:module";
import fs from "node:fs";
import { resolve, sep } from "node:path";
import { pathToFileURL } from "node:url";

const req = JSON.parse(fs.readFileSync("request.json", "utf8"));
const base = resolve("plugin");
const pkg = JSON.parse(fs.readFileSync(base + "/package.json", "utf8"));
const dst = resolve("data");
const notes = new Map();
// A small virtual outbox. Only the UI can turn these drafts into real files.
const append = (path, text, first = "") => {
  path = resolve(path);
  if (
    !path.startsWith(dst + sep) ||
    typeof text !== "string" ||
    Buffer.byteLength(first + text) > 16384 ||
    notes.size > 8
  )
    throw Error("outside-outbox");
  notes.set(path, first + text);
};
fs.mkdirSync = (path) => {
  if (resolve(path) !== dst && !resolve(path).startsWith(dst + sep)) throw Error("outside-outbox");
};
fs.appendFileSync = (path, text) => append(path, text, notes.get(resolve(path)) || "");
fs.writeFileSync = (path, text) => append(path, text);
syncBuiltinESMExports();
const out = process.stdout.write.bind(process.stdout);
console.log = console.info = console.warn = () => {};
const events = [];
const session = { id: "local", header: { cwd: dst }, snapshotEvents: () => events.slice() };
// The SDK supplies the native view protocol. Real Cordis owns every plugin,
// injected service, event and cleanup. This root has no model or remote host.
const digest = pkg.name === "dsh-go-example-files" && req.kind === "panels" && req.id === "files";
const host = createTestHost({ dir: base, pkg, caps: { features: digest ? ["files"] : [] } });
const ctx = new Context();
const legacy = new WeakSet();
class BoardTools extends ToolsService {
  register(spec) {
    if (!spec?.name || typeof spec.execute !== "function") throw Error("bad-tool");
    if (!spec.output?.schema) {
      // Existing 0.7 bundles did not have to declare output or argument schemas.
      spec = {
        ...spec,
        output: {
          render: (_, v) => [{ type: "text", text: JSON.stringify(v) }],
          ...spec.output,
          schema: { type: "string" },
        },
      };
      legacy.add(spec);
    }
    return super.register(spec);
  }
}
ctx.provide("sessions", { get: (id) => (id === session.id ? session : undefined) });
ctx.provide("dshGo", host.dshGo);
const contributions = new Set();
ctx.provide("systemPrompt", {
  tools(fn) {
    contributions.add(fn);
    return () => contributions.delete(fn);
  },
});
const toolsFiber = ctx.plugin(BoardTools, {});
await toolsFiber.await();
const registry = {
  include(r) {
    this.definitions = r;
    return () => {
      delete this.definitions;
    };
  },
  get(name, scope) {
    return this.definitions.get(name, scope);
  },
  getAll(scope) {
    return this.definitions.getAll(scope);
  },
};
ctx.tools.setRoot(registry);
const scope = { sessionId: session.id };
const input = req.text || "";
const context = { message: input, clipboard: input, draft: input };
const label = (x) => (typeof x === "string" ? x : x?.zh || x?.en);
function list() {
  const menu = [];
  for (const [surface, items] of Object.entries(host.parsed.items)) {
    if (
      ![
        "composer.actions",
        "composer.tools",
        "message.actions",
        "session.actions",
        "turn.note",
        "composer.strip",
        "panels",
      ].includes(surface)
    )
      continue;
    for (const it of items) {
      if (
        it.effect?.length === 1 &&
        it.effect[0].type === "open" &&
        it.effect[0].page?.startsWith("panel:")
      )
        continue;
      menu.push({ id: it.id, label: label(it.label) || label(it.title) || it.id, kind: surface });
    }
  }
  for (const tool of ctx.tools.getAll())
    menu.push({
      kind: "tool",
      id: tool.name,
      label: tool.name,
      description: tool.description?.slice(0, 200),
      parameters: tool.parameters,
    });
  return menu;
}
async function execute() {
  const mod = await import(pathToFileURL(resolve(base, pkg.main || "index.js")).href);
  const entry = mod.apply ? mod : mod.default;
  if (!entry) throw Error("no-apply");
  const plugin =
    entry.inject === undefined && typeof entry.apply === "function" && typeof entry !== "function"
      ? { ...entry, inject: ["tools", "sessions", "dshGo"] }
      : entry;
  const fiber = ctx.plugin(plugin, req.config ?? pkg.pineacam?.config ?? {});
  await fiber.await();
  // A plugin may use ctx.inject() without returning its child fiber.
  for (const runtime of ctx.registry.values()) {
    for (const child of runtime.fibers) await child.await();
  }
  if (fiber.state !== 2) throw Error("missing-service");
  const menu = list();
  if (req.kind === "list") return { menu };
  const { kind, id, action, value } = req;
  if (!menu.find((m) => m.kind === kind && m.id === id)) throw Error("unknown-action");
  for (const event of req.events || []) {
    events.push(event);
    await ctx.parallel("session/event", session, event);
  }
  if (kind === "tool") {
    const spec = ctx.tools.get(id);
    let args = { text: input };
    const keys = Object.keys(spec.parameters?.properties ?? {});
    if (input.trim().startsWith("{")) {
      try {
        args = JSON.parse(input);
      } catch {
        throw Error("bad-input");
      }
    } else if (!legacy.has(spec) && keys.length === 1) {
      const key = keys[0],
        type = spec.parameters.properties[key].type;
      let value = input;
      if (["integer", "number", "boolean", "array", "object"].includes(type)) {
        try {
          value = JSON.parse(input);
        } catch {
          throw Error("bad-input");
        }
      }
      args = { [key]: value };
    } else if (!legacy.has(spec) && !keys.length) args = {};
    if (
      !legacy.has(spec) &&
      spec.parameters?.type === "object" &&
      validateJsonSchemaValue(spec.parameters, args).length
    )
      throw Error("bad-input");
    const exec = {
      signal: AbortSignal.timeout(Math.min(spec.timeoutMs ?? 2600, 2600)),
      sessionId: session.id,
      name: id,
      args,
    };
    if (ctx.tools.checkGuards(exec)) throw Error("guard-denied");
    const result = await spec.execute(args, exec);
    if (!legacy.has(spec) && validateJsonSchemaValue(spec.output.schema, result).length)
      throw Error("invalid-output");
    return {
      result,
      rendered: await spec.output?.render?.(args, result),
      card: await spec.output?.presentationMeta?.(args, result),
    };
  }
  if (!action && ["panels", "turn.note", "composer.strip"].includes(kind)) {
    const feed = host.subscribe(id, scope);
    await feed.settled;
    if (feed.errors.length) throw Error("feed");
    const result = { data: feed.data };
    if (kind === "panels") result.view = (await host.view(id, scope)).view;
    return result;
  }
  const item = host.parsed.items[kind].find((it) => it.id === id);
  if (item.effect) return { effects: item.effect };
  let response;
  if (digest && action === "selected") {
    if (!Array.isArray(req.picked) || !req.picked.length || req.picked.length > 4)
      throw Error("invalid-selection");
    const opened = new Map();
    const files = req.picked.map((f, i) => {
      const bytes = Buffer.from(f.data, "base64"),
        handle = "once-" + i;
      if (bytes.length > 48000) throw Error("selection-too-large");
      opened.set(handle, bytes);
      return { handle, name: f.name, bytes: bytes.length, mediaType: "text/plain", access: "read" };
    });
    const original = host.dshGo.readPickedFile;
    host.dshGo.readPickedFile = (handle) => {
      const bytes = opened.get(handle);
      if (!bytes) throw Error("file-expired");
      return Buffer.from(bytes);
    };
    try {
      response = await host.invoke(id, {
        scope,
        context,
        action,
        value: { status: "selected", files },
      });
    } finally {
      opened.clear();
      host.dshGo.readPickedFile = original;
    }
  } else response = await host.invoke(id, { scope, context, userGesture: true, action, value });
  if (response.settled) response = await response.settled;
  if (!response.effects?.length && (response.issues?.length || response.t === "void"))
    throw Error("unsupported-effect");
  const result = { effects: response.effects, notes: [...notes.values()] };
  if (kind === "session.actions") {
    const panel = host.parsed.items.panels.find((it) => it.placement?.includes("plugin"));
    if (panel) result.view = (await host.view(panel.id, scope)).view;
  }
  return result;
}

let result;
try {
  result = await execute();
  await ctx.parallel("session/disposed", session);
} catch (e) {
  result = { error: String(e.code || e.message || "plugin-error").slice(0, 70) };
} finally {
  try {
    await ctx.fiber.dispose();
  } finally {
    host.dispose();
  }
}
const response = JSON.stringify(result);
out(Buffer.byteLength(response) > 64000 ? '{"error":"too-large"}' : response, () =>
  process.exit(0),
);
