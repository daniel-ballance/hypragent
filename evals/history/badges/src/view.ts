import { counts, type Thread, type Scope } from "./counts.ts";

export function render(saved: Thread[], live: Thread[], scope: Scope) {
  const { attention, running, unread } = counts(saved, live, scope);
  return [attention, running, unread].join("/");
}
