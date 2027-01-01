import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

test("feedback shows all causes, captured values and no placeholder readings on timeout", async () => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
  try {
    const { FeedbackDiagnostic } = await server.ssrLoadModule("/src/features/m5-telemetry/FeedbackDiagnostic.tsx");
    const render = data => renderToStaticMarkup(createElement(FeedbackDiagnostic, { data }));
    const data = {
      reasons: ["overtemperature", "overcurrent"], phase: "holding", elapsed_since_arm_ms: 108,
      expected_torque: 1, measurement: {current_raw:248, current_a:1.612, temperature_c:56,
        voltage_v:11.8, position_deg:2.02, goal_deg:2.02, servo_status:0, torque:1},
      threshold: {current_a_max:1.495, current_raw_max:230, voltage_min_v:10, voltage_max_v:13, temperature_max_c:55},
    };
    const html = render(data);
    assert.match(html, /温度超過・電流超過/);
    assert.match(html, /108 ms.*1\.6120 A.*248.*230.*11\.8 V.*56 ℃/);
    const late = render({...data, reasons:["feedback_deadline_exceeded"], deadline_age_ms:125});
    assert.match(late, /Feedback更新期限超過.*125 ms.*11.8 V/);
    const failed = render({...data, reasons:["bus_transaction_failed"], probe_status:"bus_transaction_failed",
      device_error:0, measurement:null});
    assert.match(failed, /RS485通信失敗.*有効な応答なし.*測定値なし/);
    const missing = render({reasons:["communication_error"], phase:"preflight",
      probe_status:"timeout", device_error:0, measurement:null});
    assert.match(missing, /タイムアウト.*測定値なし/);
    assert.doesNotMatch(missing, /0 V|0 A|0 ℃|NaN/);
  } finally { await server.close(); }
});
