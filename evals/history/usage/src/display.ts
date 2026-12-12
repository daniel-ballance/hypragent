import { message } from "./message.ts";
export function billed(raw: Parameters<typeof message>[0]) {
  const u = message(raw).usage;
  return u ? u.input + u.output + u.cacheRead : undefined;
}
