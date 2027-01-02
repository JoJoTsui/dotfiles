import assert from "node:assert/strict";
import perspective from "@perspective-dev/client";

const table = await perspective.table([
  { batch: "a", n: 4 },
  { batch: "b", n: 7 },
  { batch: "a", n: 9 },
]);
const view = await table.view({
  group_by: ["batch"],
  columns: ["n"],
  filter: [["n", ">", 4]],
});
const rows = await view.to_json();
await view.delete();
await table.delete();

assert.deepEqual(rows, [
  { __ROW_PATH__: [], n: 16 },
  { __ROW_PATH__: ["a"], n: 9 },
  { __ROW_PATH__: ["b"], n: 7 },
]);
console.log(JSON.stringify(rows));
