import { Context } from "@deepseek-ai/cordis";
import { defineTool } from "@deepseek-ai/dsh-tools";
import prettyMs from "pretty-ms";

export const name = "pineacam-duration";
export const inject = ["tools"];
export async function apply(ctx, config) {
  if (!Context.is(ctx)) throw Error("Cordis required");
  const formatter = ctx.plugin({
    name: "elapsed-formatter",
    apply(child) {
      child.provide("elapsedFormatter", {
        duration(ms) {
          return prettyMs(ms, { secondsDecimalDigits: config.digits });
        },
      });
    },
  });
  await formatter.await();
  const consumer = ctx.inject(["tools", "elapsedFormatter"], (scope) => {
    scope.tools.register(
      defineTool({
        name: "duration",
        description: "将毫秒数转换为可读的时长",
        parameters: {
          milliseconds: { type: "integer", required: true, description: "请输入毫秒数" },
        },
        output: { schema: { type: "string" }, render: (_, text) => [{ type: "text", text }] },
        execute({ milliseconds }) {
          const elapsed = scope.elapsedFormatter.duration(milliseconds);
          return "# 计时结果\n\n- 输入毫秒数 " + milliseconds + "\n- 换算时长 " + elapsed;
        },
      }),
    );
  });
  await consumer.await();
}
