import assert from "node:assert/strict";
import { render } from "./src/view.ts";
assert.equal(
  render([], [{ project: "a", id: "1", status: "running" }], {
    visible: [],
    now: 2,
  }),
  "0/1/0",
);
