import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

test("comparison history deduplicates aligned pairs, breaks gaps and resets sessions", async () => {
  const server = await createServer({server: {middlewareMode: true}, appType: "custom", optimizeDeps: {noDiscovery: true, include: []}});
  try {
    const {appendComparisonHistory: append, emptyComparisonHistory: empty} =
      await server.ssrLoadModule("/src/features/m5-telemetry/ver002Types.ts");
    const pair = {connection: 1, revision: 2, generation: 3, status: "follow", sim_seq: 10,
      real_seq: 7, aligned_ms: 1000, age_ms: 20, lag_ms: 50};
    const state = comparison => ({streaming: true, session: "a", sim_sync: {enabled: true, state: "ready", comparison}});
    let h = append(empty(), state(pair));
    assert.equal(append(h, state(pair)), h);
    h = append(h, state({...pair, sim_seq: 12, aligned_ms: 1200}));
    assert.equal(h.samples.length, 2); // same real seq, distinct Sim samples
    h = append(h, state(null));
    assert.equal(h.samples.at(-1), null);
    assert.equal(append(h, state(pair)), h);
    h = append(h, state({...pair, sim_seq: 14, aligned_ms: 1400}));
    assert.equal(h.samples.length, 4);
    h = append(h, state({...pair, sim_seq: 15, aligned_ms: 2001}));
    assert.equal(h.samples.at(-2), null);
    h = append(h, state({...pair, revision: 3}));
    assert.equal(h.samples.length, 1);
    assert.equal(append(h, {...state(null), session: "b"}).samples.length, 0);
    assert.equal(append(h, {...state(pair), sim_sync: {enabled: true, state: "disconnected"}}).samples.length, 0);
    assert.equal(append(h, state({...pair, age_ms: 501})).samples.at(-1), null);
  } finally { await server.close(); }
});

test("sole dual readings, units, overlapping dots and missing simulated load", async () => {
  const server = await createServer({server: {middlewareMode: true}, appType: "custom", optimizeDeps: {noDiscovery: true, include: []}});
  try {
    const {RightFootSole} = await server.ssrLoadModule("/src/features/m5-telemetry/RightFootSole.tsx");
    const sole = (kg) => ({ok: true, seq: 1, mask: 15, force_kg: kg*4,
      corners: Object.fromEntries(["top_left","top_right","bottom_left","bottom_right"].map(k => [k,{force_kg:kg}]))});
    const render = (sample, sim, compare = true) => renderToStaticMarkup(createElement(RightFootSole, {sample, sim, compare}));
    const html = render(sole(.1), sole(1.25));
    assert.match(html, /m5-real">0\.10<small> kg/);
    assert.match(html, /m5-sim">1\.25<small> kg/);
    assert.match(html, /m5-sim">5\.00<small>kg/);
    assert.match(html, /m5-foot__cop--real/);
    assert.match(html, /m5-foot__cop--sim/);
    assert.doesNotMatch(render(sole(.1), sole(0)), /m5-foot__cop--sim/);
    assert.doesNotMatch(render(sole(.1), null), /m5-foot__cop--sim|5\.00/);
    assert.match(render(null, sole(1.25)), /m5-foot__cop--sim/);
    assert.doesNotMatch(render(sole(.1), null, false), /m5-sim|m5-foot__cop--real/);
  } finally { await server.close(); }
});

test("servo live command and error stay independent of paired real/Sim values", async () => {
  // SSR has no DOM. Adapt the actual exported URDF to the small DOM API used
  // by readJointWindows; browser builds continue to use native DOMParser.
  const previous = globalThis.DOMParser;
  globalThis.DOMParser = class {
    parseFromString(xml) {
      const attrs = src => Object.fromEntries([...src.matchAll(/([\w-]+)="([^"]*)"/g)].map(m => [m[1],m[2]]));
      const joints = [...xml.matchAll(/<joint\b([^>]*)>([\s\S]*?)<\/joint>/g)].filter(m => attrs(m[1]).type === "revolute").map(m => {
        const a = attrs(m[1]);
        const limits = [...m[2].matchAll(/<limit\b([^>]*)\/?>/g)].map(x => {
          const l = attrs(x[1]); return {getAttribute: k => l[k] ?? null};
        });
        limits.item = i => limits[i];
        return {getAttribute: k => a[k] ?? null, querySelectorAll: () => limits};
      });
      return {documentElement: {tagName:"robot",querySelectorAll:()=>joints}};
    }
  };

  const server = await createServer({server: {middlewareMode: true}, appType: "custom", optimizeDeps: {noDiscovery: true, include: []}});
  try {
    const {JointTripleBar} = await server.ssrLoadModule("/src/features/m5-telemetry/JointTripleBar.tsx");
    const {legJoint} = await server.ssrLoadModule("/src/features/m5-telemetry/rightLeg.ts");
    const comparison = {id: 23, real_deg: 5, real_goal_deg: 6, sim_deg: 4.5, sim_goal_deg: 6, volt: 12, amp: .01};
    const props = {joint: legJoint("left",2), routeLabel:"0° … 110°", physical:true, liveHardware:true,
      cmd: 8, corr: 7, historyCmd:[8], historyCorr:[7], historyVolt:[12], historyAmp:[.01], volt:12, amp:.01,
      plotOn:{cmd:true,corr:true,volt:true,amp:true}, barOn:{cmd:true,err:true,corr:true},
      selected:false, disabled:false, onSelect:()=>{}, onCommand:()=>{throw Error("render must not command")},
      compareEnabled:true, comparison, comparisonHistory:[comparison,{...comparison,sim_deg:4.7}], comparisonStatus:"follow"};
    const render = patch => renderToStaticMarkup(createElement(JointTripleBar, {...props,...patch}));
    const html = render({});
    assert.match(html, /指令.*\+8\.0°/);
    assert.match(html, /ズレ.*-1\.0°/);
    assert.match(html, /実機（対応） \+5\.0°/);
    assert.match(html, /実−Sim \+0\.5°/);
    assert.match(html, /Sim追従差 -1\.5°/);
    assert.match(html, /m5-bar__fill--sim/);
    assert.doesNotMatch(render({comparisonStatus:"reference"}), /実−Sim \+0\.5°/);
    assert.doesNotMatch(render({comparison:undefined,comparisonHistory:undefined}), /m5-bar__fill--sim|実−Sim \+0\.5°/);
    assert.doesNotMatch(render({compareEnabled:false,comparison:undefined,comparisonHistory:undefined}), /実機（対応）/);
  } finally { globalThis.DOMParser = previous; await server.close(); }
});
