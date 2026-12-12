type Projection = { revision: number; surfaces: string[] };
export type State = { thread: string; projection?: Projection };

export async function refresh(state: State) {
  const res = await fetch(
    process.env.ORIGIN + "/threads/" + state.thread + "/surfaces",
  );
  const data = await res.json();
  state.projection = data.surfaces;
}

export async function mount(thread: string): Promise<State> {
  const state = { thread };
  await refresh(state);
  return state;
}
