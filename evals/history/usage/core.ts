import assert from "node:assert/strict";
import { message } from "./src/message.ts";
assert.equal(
  message({ status: "ok", content: "ok", usage: { input_tokens: 2 } }).usage
    ?.input,
  2,
);
