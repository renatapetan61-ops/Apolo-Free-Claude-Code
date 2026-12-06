"use strict";

const { init } = require("@heyputer/puter.js/src/init.cjs");

function buildOptions(input) {
  const payload = input.payload || {};
  const source = input.source || {};
  const options = {
    model: payload.model,
    stream: Boolean(input.stream),
    normalize: true,
    fallback: false,
    provider: input.provider || "claude",
    max_tokens: payload.max_tokens,
    temperature: payload.temperature,
    top_p: payload.top_p,
    tools: payload.tools,
    parallelToolCalls: payload.parallel_tool_calls,
    streamToolInput: Boolean(input.stream),
  };
  if (payload.stop) options.stopSequences = payload.stop;
  if (payload.tool_choice === "auto" || payload.tool_choice === "none" ||
      payload.tool_choice === "required") {
    options.toolChoice = payload.tool_choice;
  } else if (payload.tool_choice?.type === "function") {
    options.toolChoice = {
      type: "tool",
      name: payload.tool_choice.function?.name,
    };
  }
  if (source.reasoning_effort) options.reasoning_effort = source.reasoning_effort;
  if (source.thinking) {
    options.thinking = {
      type: source.thinking.type,
      budgetTokens: source.thinking.budget_tokens,
      display: source.thinking.display,
    };
  }
  if (source.verbosity) options.verbosity = source.verbosity;
  return options;
}

async function main() {
  let raw = "";
  for await (const chunk of process.stdin) raw += chunk;
  const input = JSON.parse(raw);
  if (!input.token) throw new Error("PUTER_AUTH_TOKEN is missing");
  const puter = init(input.token);
  const options = buildOptions(input);
  const response = await puter.ai.chat(input.payload.messages, options);

  if (input.stream) {
    for await (const part of response) {
      process.stdout.write(JSON.stringify(part) + "\n");
      if (part?.type === "error") process.exitCode = 2;
    }
    return;
  }
  process.stdout.write(JSON.stringify(response) + "\n");
}

main().catch((error) => {
  const result = {
    message: error?.message || String(error),
    code: error?.code || null,
    status: error?.status || error?.statusCode || null,
  };
  process.stderr.write(JSON.stringify(result) + "\n");
  process.exitCode = 1;
});
