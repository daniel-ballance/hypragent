import { billed } from "./src/display.ts";
console.log(
  billed({
    status: "ok",
    content: "hi",
    usage: { input_tokens: 4, input_tokens_details: { cached_tokens: 3 } },
  }),
);
