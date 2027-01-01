import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

test("live feet distinguish real, simulated, held and missing loads", async () => {
  const server = await createServer({ server: { middlewareMode: true }, appType: "custom" });
  try {
    const { FootComparison } = await server.ssrLoadModule("/src/features/m5-telemetry/FootComparison.tsx");
    const render = status => renderToStaticMarkup(createElement(FootComparison, { data: {
      status, left: 3, right: 2, total: 5, left_pct: 60, sim_left: 2.5, sim_right: 2.5,
      sim_total: 5, sim_left_pct: 50, left_diff: .5, right_diff: -.5, total_diff: 0, left_pct_diff: 10, lag_ms: 43,
    }}));
    const live = render("follow");
    assert.match(live, /m5-real.*実機.*3\.00.*m5-sim.*Sim.*2\.50/);
    assert.match(live, /\+0\.50.*-0\.50.*\+10\.0 pt/);
    assert.match(live, /60\.0%.*40\.0%/);
    assert.doesNotMatch(render("reference"), /\+0\.50/);
    for (const status of ["held", "stale_sim", "waiting", "fallen", "no_recent_usb", "outside_window"]) {
      assert.doesNotMatch(render(status), /2\.50|3\.00|60\.0%|NaN/);
    }
  } finally { await server.close(); }
});
