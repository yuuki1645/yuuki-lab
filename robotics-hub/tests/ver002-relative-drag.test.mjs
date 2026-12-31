import test from "node:test";
import assert from "node:assert/strict";
import { relativeDragTarget } from "../src/features/m5-telemetry/relativeDrag.ts";

function gesture(startDeg = -3, startX = 100, min = -20, max = 45) {
  const drag = { pointerId: 1, startX, startDeg, lastDeg: startDeg };
  return dx => {
    const next = relativeDragTarget(drag, startX + dx, min, max);
    if (next !== null) drag.lastDeg = next;
    return next;
  };
}

test("contact, vertical jitter and movement below 5 CSS px never send a target", () => {
  const move = gesture(-3.076171875);
  for (const dx of [0, 1, 4.99, -1, -4.99, 0]) assert.equal(move(dx), null);
});

test("relative half-degree increments are independent of track position and joint limits", () => {
  for (const startX of [10, 100, 900]) {
    for (const [min,max] of [[-20,45],[-110,30],[-30,20]]) {
      const move = gesture(-3, startX, min, max);
      assert.equal(move(5), -2.5);
      assert.equal(move(9), null);
      assert.equal(move(10), -2);
      assert.equal(move(30), 0);
      assert.equal(move(-20), -5);
      assert.equal(move(0), -3);
      assert.equal(move(0), null);
    }
  }
});

test("limits clamp without duplicate writes and allow reversal", () => {
  const move = gesture(44.8);
  assert.equal(move(10), 45);
  assert.equal(move(100), null);
  assert.equal(move(-10), 43.8);
  const negative = gesture(-19.8);
  assert.equal(negative(-10), -20);
  assert.equal(negative(-100), null);
  assert.equal(negative(10), -18.8);
});

test("out-of-range hold requires enough inward drag to enter the command range", () => {
  const knee = gesture(-9, 100, 0, 110);
  for (const dx of [0, -50, 5, 85, 89]) assert.equal(knee(dx), null);
  assert.equal(knee(90), 0);
  assert.equal(knee(100), 1);
  assert.equal(knee(10), 0);
  assert.equal(knee(-10), null);
  const upper = gesture(111, 100, 0, 110);
  assert.equal(upper(10), null);
  assert.equal(upper(-5), null);
  assert.equal(upper(-10), 110);
});

test("fresh drag starts at last known target and rejects nonfinite coordinates", () => {
  const first = gesture(-3);
  assert.equal(first(20), -1);
  const next = gesture(-1, 350);
  assert.equal(next(0), null);
  assert.equal(next(-10), -2);
  assert.equal(next(NaN), null);
  assert.equal(next(Infinity), null);
});

// All axes now support a hold just outside the command range. No jump on touch.
import { commandDeg, holdDeg } from "../src/features/m5-telemetry/ver002Limits.ts";
test("new all-axis margins keep hold until intentional inward motion", () => {
  for (let ch=0; ch<10; ch++) {
    const [min,max]=commandDeg[ch%5], [lower,upper]=holdDeg[ch%5];
    const low=gesture(lower,100,min,max);
    assert.equal(low(0),null); assert.equal(low(-100),null);
    assert.equal(low((min-lower)*10),min);
    const high=gesture(upper,100,min,max);
    assert.equal(high(0),null); assert.equal(high(100),null);
    assert.equal(high((max-upper)*10),max);
  }
});
