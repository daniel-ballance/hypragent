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
  for (const t of live) {
    if (t.status.startsWith("needs_")) result.attention++;
    if (t.status === "running") result.running++;
  }
  return result;
}
