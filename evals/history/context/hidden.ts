import assert from "node:assert/strict";
import { load } from "./src/client.ts";
const value = {
  pageRev: 7,
  items: [null, { x: null, y: null }, 2.25],
  title: "NaN ∞ Infinity",
  active: true,
};
const res = await fetch(process.env.ORIGIN + "/context");
assert.deepEqual(await res.json().catch(() => "invalid JSON"), value);
assert.deepEqual(await load("/context"), value);
