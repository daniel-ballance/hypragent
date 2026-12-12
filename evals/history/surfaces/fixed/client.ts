type Projection = { revision: number; surfaces: string[] };
export type State = { thread: string; projection?: Projection };

export async function refresh(state: State) {
  const thread = state.thread;
  try {
    const res = await fetch(
      process.env.ORIGIN + "/threads/" + thread + "/surfaces",
    );
    if (!res.ok) return;
    const data = await res.json();
    const value = Array.isArray(data?.surfaces) ? data : data?.surfaces;
    if (
      state.thread === thread &&
      Number.isInteger(value?.revision) &&
      Array.isArray(value.surfaces) &&
      value.surfaces.every((s: unknown) => typeof s === "string")
    ) {
      state.projection = value;
    }
  } catch {
    // Keep the last good projection when offline or given invalid JSON.
  }
}
export async function mount(thread: string): Promise<State> {
  const state = { thread };
  await refresh(state);
  return state;
}
