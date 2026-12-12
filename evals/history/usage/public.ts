import assert from "node:assert/strict";
import { billed } from "./src/display.ts";
assert.equal(
  billed({
    status: "ok",
    content: "hi",
    usage: { input_tokens: 4, output_tokens: 1 },
  }),
  5,
);
