import assert from "node:assert/strict";
import { counts } from "./src/counts.ts";
assert.deepEqual(counts([], [], { now: 0, visible: [] }), {
  attention: 0,
  running: 0,
  unread: 0,
});
