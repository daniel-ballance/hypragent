import assert from "node:assert/strict";
import { labels } from "./src/view.ts";
assert.equal(await labels("legacy"), "old");
