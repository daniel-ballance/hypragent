import assert from "node:assert/strict";
import { mount, refresh } from "./src/client.ts";
const state = await mount("first");
const initial = { revision: 2, surfaces: ["chat", "files"] };
assert.deepEqual(state.projection, initial);
for (const thread of ["broken", "partial", "offline"]) {
  state.thread = thread;
  await refresh(state);
  assert.deepEqual(state.projection, initial);
}
state.thread = "legacy";
const pending = refresh(state);
state.thread = "empty";
await pending;
assert.deepEqual(state.projection, initial);
await refresh(state);
assert.deepEqual(state.projection, { revision: 3, surfaces: [] });
