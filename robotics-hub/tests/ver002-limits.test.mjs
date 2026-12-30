import test from "node:test";
import assert from "node:assert/strict";
import { holdProblem, faultMessage } from "../src/features/m5-telemetry/driveLimits.ts";
import { commandDeg, commandRaw, feedbackRaw, holdRaw } from "../src/features/m5-telemetry/ver002Limits.ts";

test("both knees can hold slightly outside commands without relaxing feedback checks",()=>{
  assert.deepEqual(commandDeg[2],[0,110]);
  assert.deepEqual(commandRaw[2],[2048,3299]);
  assert.deepEqual(holdRaw[2],[2026,3310]);
  assert.deepEqual(feedbackRaw[2],[2014,3333]);
  for (const ch of [2,7]) {
    const node={ch,id:ch===2?13:23,status:"ok",raw:2037,torque:0,moving:0,speed_raw:0,servo_status:0,
      volt:12,temp_c:32,current_raw:0};
    for (const raw of [2026,2037,2047,2048,3310]) assert.equal(holdProblem({...node,raw}),null);
    for (const patch of [{raw:2025},{raw:3311},{raw:null},{status:"timeout"},{temp_c:56},{moving:1},
      {speed_raw:1},{torque:1},{volt:9},{current_raw:231}]) assert.ok(holdProblem({...node,...patch}));
    assert.match(faultMessage({fault:"feedback_range",fault_ch:ch,detail:2013}),/-3.08°.*-3〜113/);
    assert.match(faultMessage({fault:"feedback_range",fault_ch:ch}),/^実測角度異常$/);
  }
  assert.match(faultMessage({fault:"collision",detail:-100}),/-10.0 mm/);
  assert.match(faultMessage({fault:"step_size",detail:6}),/6カウント/);
});
