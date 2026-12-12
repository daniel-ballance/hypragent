import assert from "node:assert/strict";
import { load } from "./src/client.ts";
assert.equal((await load("/simple")).pageRev, 1);
