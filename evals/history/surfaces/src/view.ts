import { mount } from "./client.ts";
export async function labels(thread: string) {
  return (await mount(thread)).projection?.surfaces?.join(",") ?? "";
}
