import type { FeedbackFault } from "./ver002Types";

const causes: Record<string, string> = {
  feedback_deadline_exceeded: "Feedback更新期限超過", bus_transaction_failed: "RS485通信失敗",
  communication_error: "応答異常", servo_status_error: "サーボ内部異常",
  undervoltage: "電圧不足", overvoltage: "過電圧", overtemperature: "温度超過",
  overcurrent: "電流超過", torque_mismatch: "トルク状態不一致",
  unexpected_torque_on: "非駆動軸のトルクON",
};
const stages: Record<string, string> = {
  idle: "非駆動軸の監視", preflight: "保持前の全軸確認", before_goal: "目標書込前",
  verify_goal: "目標書込直後", refresh: "保持開始中の再確認",
  holding: "現在位置保持", moving: "移動中", protective_hold: "保護姿勢保持",
};
const probes: Record<string, string> = {
  bus_transaction_failed: "有効な応答なし", timeout: "タイムアウト", device_error: "デバイスエラー", invalid_reply: "不正な応答",
};
const torque = (v: number) => v === 0 ? "OFF" : v === 1 ? "ON" : String(v);

export function FeedbackDiagnostic({ data }: { data: FeedbackFault }) {
  const { measurement: m, threshold: t } = data;
  return <>
    <strong>{data.reasons.map(key => causes[key] ?? key).join("・")}</strong>
    <div>{stages[data.phase] ?? data.phase}
      {data.elapsed_since_arm_ms != null && <> · 保持処理開始から {data.elapsed_since_arm_ms} ms</>}
    </div>
    {data.deadline_age_ms != null && <div>前回の取得から {data.deadline_age_ms} ms</div>}
    {m ? <>
      <div>検出時の電流 {m.current_a.toFixed(4)} A（上限 {t.current_a_max.toFixed(3)} A · raw {m.current_raw} / {t.current_raw_max}） ·
        電圧 {m.voltage_v.toFixed(1)} V（{t.voltage_min_v}〜{t.voltage_max_v} V） ·
        温度 {m.temperature_c} ℃（上限 {t.temperature_max_c} ℃）</div>
      <div>実測 {m.position_deg.toFixed(2)}° · 目標 {m.goal_deg == null ? "—" : m.goal_deg.toFixed(2) + "°"} ·
        検出時トルク {torque(m.torque)}（期待 {torque(data.expected_torque)}） ·
        サーボ状態 0x{m.servo_status.toString(16).padStart(2,"0")}</div>
    </> : <div>{probes[data.probe_status] ?? data.probe_status} · エラー {data.device_error} · 検出時の測定値なし</div>}
  </>;
}
