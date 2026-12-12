import { load } from "./src/client.ts";
console.log((await load("/context")).pageRev);
