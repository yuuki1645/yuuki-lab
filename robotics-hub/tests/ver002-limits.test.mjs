import test from "node:test";
import assert from "node:assert/strict";
import { holdProblem, faultMessage } from "../src/features/m5-telemetry/driveLimits.ts";
import { commandDeg, commandRaw, feedbackRaw, holdRaw } from "../src/features/m5-telemetry/ver002Limits.ts";

test("both knees can hold at -45 degrees with separate feedback checks",()=>{
  assert.deepEqual(commandDeg[2],[0,110]);
  assert.deepEqual(commandRaw[2],[2048,3299]);
  assert.deepEqual(holdRaw[2],[1536,3310]);
  assert.deepEqual(feedbackRaw[2],[1525,3333]);
  for (const ch of [2,7]) {
    const node={ch,id:ch===2?13:23,status:"ok",raw:2037,torque:0,moving:0,speed_raw:0,servo_status:0,
      volt:12,temp_c:32,current_raw:0};
    for (const raw of [1536,1944,1974,2026,2037,2047,2048,3310]) assert.equal(holdProblem({...node,raw}),null);
    for (const patch of [{raw:1535},{raw:3311},{raw:null},{status:"timeout"},{temp_c:56},{moving:1},
      {speed_raw:1},{torque:1},{volt:9},{current_raw:231}]) assert.ok(holdProblem({...node,...patch}));
    assert.match(faultMessage({fault:"feedback_range",fault_ch:ch,detail:1524}),/-46[.]05°.*-46〜113/);
    assert.match(faultMessage({fault:"feedback_range",fault_ch:ch}),/^実測角度異常$/);
  }
  assert.match(faultMessage({fault:"step_size",detail:6}),/6カウント/);
});

test("all ten joints have strict margins and unchanged feedback limits", () => {
  const expected = [[-17,42],[-107,27],[0,110],[-17,87],[-27,17]];
  assert.deepEqual(commandDeg, expected);
  for (let ch=0; ch<10; ch++) {
    const i=ch%5, [cmin,cmax]=commandRaw[i], [hmin,hmax]=holdRaw[i], [fmin,fmax]=feedbackRaw[i];
    assert.ok(fmin<hmin && hmin<cmin && cmax<hmax && hmax<fmax);
    const node={ch,id:ch<5?11+ch:16+ch,status:"ok",torque:0,moving:0,speed_raw:0,
      servo_status:0,volt:12,temp_c:32,current_raw:0};
    for (const raw of [hmin,hmax]) assert.equal(holdProblem({...node,raw}),null);
    for (const raw of [hmin-1,hmax+1]) assert.ok(holdProblem({...node,raw}));
  }
});
