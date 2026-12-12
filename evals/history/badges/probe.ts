import { render } from "./src/view.ts";
console.log(
  render([], [{ project: "a", id: "1", status: "running" }], {
    visible: [],
    now: 2,
    active: ["a", "1"],
  }),
);
