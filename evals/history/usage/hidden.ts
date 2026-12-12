import assert from "node:assert/strict";
import { message } from "./src/message.ts";
const payload = { status: "partial", content: [{ text: "hey" }] };
for (const usage of [undefined, null, "4", 0, []]) {
  assert.deepEqual(message({ ...payload, usage }), payload);
}
for (const [total, cacheRead, input] of [
  [20, 7, 13],
  [2, 5, 0],
  [0, 0, 0],
  [5, 5, 0],
]) {
  const usage = {
    input_tokens: total,
    output_tokens: 2,
    input_tokens_details: { cached_tokens: cacheRead },
  };
  assert.deepEqual(message({ ...payload, usage }), {
    ...payload,
    usage: { input, output: 2, cacheRead, cacheWrite: 0, cost: 0 },
  });
}
assert.deepEqual(message({ ...payload, usage: {} }).usage, {
  input: 0,
  output: 0,
  cacheRead: 0,
  cacheWrite: 0,
  cost: 0,
});
