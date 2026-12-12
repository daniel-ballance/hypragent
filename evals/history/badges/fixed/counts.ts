export type Thread = {
  project: string;
  id: string;
  status: string;
  archived?: boolean;
  unseen?: boolean;
  snoozeUntil?: number;
};
export type Scope = {
  active?: [string, string];
  visible: string[];
  now: number;
};

export function counts(saved: Thread[], live: Thread[], scope: Scope) {
  const result = { attention: 0, running: 0, unread: 0 };
  const threads = new Map<string, Thread>();
  for (const thread of [...saved, ...live]) {
    const key = JSON.stringify([thread.project, thread.id]);
    threads.set(key, { ...threads.get(key), ...thread });
  }
  for (const [key, t] of threads) {
    if (t.archived || key === JSON.stringify(scope.active)) continue;
    if (scope.visible.length && !scope.visible.includes(t.project)) continue;
    if (["needs_approval", "needs_answer"].includes(t.status))
      result.attention++;
    else if (t.status === "running") result.running++;
    else if (
      t.status === "error" ||
      (t.unseen && ["done", "failed"].includes(t.status)) ||
      (t.snoozeUntil !== undefined && t.snoozeUntil <= scope.now)
    )
      result.unread++;
  }
  return result;
}
