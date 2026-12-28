import test from "node:test";
import assert from "node:assert/strict";
import { appendVer002History } from "../src/features/m5-telemetry/ver002Types.ts";
const frame = (seq, session = "A", streaming = true) => ({ seq, session, streaming, nodes: [] });
test("dedup, missing sweep, backwards and wrap", () => {
  let h = appendVer002History([], frame(0xffffffff));
  h = appendVer002History(h, frame(0));
  h = appendVer002History(h, frame(0));
  h = appendVer002History(h, frame(2));
  assert.deepEqual(h.map(x => x?.seq ?? null), [0xffffffff, 0, null, 2]);
  assert.equal(appendVer002History(h, frame(1)), h);
});
test("reset after stale data, new session, bounded history", () => {
  let h = appendVer002History([], frame(1));
  h = appendVer002History(h, frame(2, "A", false));
  assert.deepEqual(h, []);
  for (let i = 0; i < 200; i++) h = appendVer002History(h, frame(i));
  assert.equal(h.length, 160);
  assert.deepEqual(appendVer002History(h, frame(7, "B")).map(x => x.seq), [7]);
});
