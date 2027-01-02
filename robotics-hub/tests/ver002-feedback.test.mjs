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

test("following detail labels trigger vs cached samples, exact thresholds and unknown values", async () => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
  try {
    const { FaultEvidenceDiagnostic } = await server.ssrLoadModule("/src/features/m5-telemetry/FeedbackDiagnostic.tsx");
    const render = data => renderToStaticMarkup(createElement(FaultEvidenceDiagnostic, { data }));
    const data={fault:"following",cause:"sustained_lag",phase:"holding",measurement_source:"cached_reply",
      sample_age_ms:25,lag_ms:4000,target_deg:30,commanded_deg:18,error_deg:4.2,error_raw:48,
      threshold:{follow_counts:91,pause_counts:34,stall_ms:4000,deadline_ms:125,step_counts:4},
      measurement:{position_deg:22.2,goal_deg:18,current_a:1.28,voltage_v:11.8,temperature_c:34,torque:1,
        torque_limit_raw:250,speed_raw:0,load_raw:20,setting_speed_raw:69,acceleration_raw:1}};
    const html=render(data);
    assert.match(html,/継続的な追従遅れ/);
    // Old saved faults keep the historical 2.99°, new events use 5.98°.
    assert.match(html,/瞬間上限 8\.00°.*遅れ閾値 2\.99°/);
    assert.match(render({...data,threshold:{...data.threshold,pause_counts:68}}),/瞬間上限 8\.00°.*遅れ閾値 5\.98°/);
    assert.match(html,/4000 ms.*直前取得値（キャッシュ）.*25 ms/);
    assert.match(html,/1\.2800 A.*250\/1000/);
    assert.match(render({...data,cause:"goal_mismatch"}),/サーボ目標レジスタ不一致/);
    assert.match(render({...data,cause:"hard_following"}),/瞬間的な追従誤差超過/);
    const missing=render({...data,measurement:null,commanded_deg:null,error_deg:null,error_raw:null});
    assert.match(missing,/測定値なし/);
    assert.doesNotMatch(missing,/NaN|0 A|0 V/);
  } finally { await server.close(); }
});
