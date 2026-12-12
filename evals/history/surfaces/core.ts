import assert from "node:assert/strict";
import { mount } from "./src/client.ts";
assert.deepEqual((await mount("legacy")).projection, {
  revision: 1,
  surfaces: ["old"],
});
