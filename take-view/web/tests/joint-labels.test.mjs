import test from "node:test";
import assert from "node:assert/strict";
import { jointLabel, jointNumber, eventLabel } from "../src/features/lab/analysis/jointLabels.ts";
const ids=[11,12,13,14,15,21,22,23,24,25];
test("recorded servo IDs are labels only; channel indices and legacy display remain unchanged",()=>{
  for (let ch=0;ch<10;ch++) {
    assert.equal(jointLabel(ch,Array(10).fill("関節"),ids),`ID ${ids[ch]} 関節`);
    assert.equal(jointNumber(ch),String(ch));
  }
  assert.equal(eventLabel("reason=feedback_range ch=3 seq=543",ids),"reason=feedback_range ID 14 (ch=3) seq=543");
  assert.equal(eventLabel("ch=3"),"ch=3");
  assert.equal(eventLabel("ch=255",ids),"ch=255");
});
