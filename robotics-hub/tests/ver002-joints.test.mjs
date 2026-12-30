import test from "node:test";
import assert from "node:assert/strict";
import { ALL, LEFT, RIGHT, compatible, permitted, selectedChannels, servoId, single,
  canSelect, takeTargets } from "../src/features/m5-telemetry/jointControlRules.ts";

const state = {
  protocol:20, mode:"joint_control", linked:true, streaming:true, control_enabled:true,
  bus_state:"ready", seq:4, age_ms:10, nodes:[],
  timing:{seq:4, verified:ALL, age_ms:Array(10).fill(20)},
};
const legacy = {...state,protocol:19,mode:"right_test"};

test("selection covers exactly ten servo IDs and never includes either foot",()=>{
  assert.deepEqual(selectedChannels(RIGHT).map(servoId),[11,12,13,14,15]);
  assert.deepEqual(selectedChannels(LEFT).map(servoId),[21,22,23,24,25]);
  for(let mask=1;mask<=ALL;mask++){
    assert.equal(canSelect(state,mask),true);
    assert.equal(single(mask),selectedChannels(mask).length===1);
    assert.equal(canSelect(legacy,mask),[1,2,4,8,16,31].includes(mask));
  }
  for(const mask of [0,1024,1025,-1,1.1,NaN]) assert.equal(canSelect(state,mask),false);
});

test("unsupported modes, old samples, unexpected torque or missing permissions block ARM",()=>{
  assert.equal(compatible({...state,mode:"right_test"}),false);
  assert.equal(compatible({...legacy,mode:"joint_control"}),false);
  for (const patch of [{linked:false},{streaming:false},{control_enabled:false},
                       {bus_state:"unknown"},{timing:null},{seq:5}])
    assert.equal(permitted({...state,...patch}),0);
  const partial={...state,timing:{...state.timing,verified:512}};
  assert.equal(canSelect(partial,512),true);
  assert.equal(canSelect(partial,513),false);
  assert.equal(canSelect({...state,age_ms:105},1),false);
  assert.equal(canSelect({...state,nodes:[{kind:"servo",torque:1}]},1),false);
});

test("latest endpoint per selected channel, one frame per tick, no left commands in v19",()=>{
  const queue=new Map([[0,2],[9,-7],[4,1]]);
  queue.set(0,5);
  assert.deepEqual(takeTargets(queue,513,20),{op:"targets",joints:[{ch:0,deg:5},{ch:9,deg:-7}]});
  assert.equal(queue.size,0);
  assert.deepEqual(takeTargets(new Map([[9,0]]),512,20),{op:"target",ch:9,deg:0});
  assert.equal(takeTargets(new Map([[9,0]]),ALL,19),null);
  const old=new Map([[0,1],[1,2]]);
  assert.deepEqual(takeTargets(old,31,19),{op:"target",ch:0,deg:1});
  assert.deepEqual(takeTargets(old,31,19),{op:"target",ch:1,deg:2});
});
