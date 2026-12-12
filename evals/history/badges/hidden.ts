import assert from "node:assert/strict";
import { counts, type Thread } from "./src/counts.ts";
const t = (id: string, status: string, project = "p"): Thread => ({
  project,
  id,
  status,
});
const scope = {
  active: ["p", "a"] as [string, string],
  visible: ["p", "q"],
  now: 5,
};
const saved = [
  t("a", "error"),
  t("a", "error", "q"),
  { ...t("z", "running"), archived: true },
  { ...t("s", "idle"), snoozeUntil: 4 },
  { ...t("x", "done"), unseen: true },
  { ...t("y", "failed"), unseen: true },
  { ...t("f", "idle"), snoozeUntil: 6 },
  t("b", "error"),
  t("w", "running", "outside"),
  t("n", "done"),
];
const live = [
  t("b", "running"),
  t("b", "running"),
  t("z", "running"),
  t("s", "needs_answer"),
  t("v", "needs_approval"),
];
assert.deepEqual(counts(saved, live, scope), {
  attention: 2,
  running: 1,
  unread: 3,
});
assert.deepEqual(counts(saved, [], { ...scope, visible: [] }), {
  attention: 0,
  running: 1,
  unread: 5,
});
