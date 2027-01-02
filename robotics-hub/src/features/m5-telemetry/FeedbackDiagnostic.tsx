import type { FeedbackFault, FaultEvidence } from "./ver002Types";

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

const evidenceCauses: Record<string,string> = {
  goal_mismatch: "サーボ目標レジスタ不一致",
  hard_following: "瞬間的な追従誤差超過",
  goal_mismatch_and_hard_following: "目標レジスタ不一致・瞬間的な追従誤差超過",
  sustained_lag: "継続的な追従遅れ",
  hold_range: "保持範囲外", feedback_range: "実測監視範囲外",
  ramp_range: "中間指令の範囲異常", step_size: "中間指令の増分超過",
  deadline: "Feedback更新期限超過", not_stationary: "保持開始時に静止していない",
  register_read: "レジスタ読み取り・照合失敗", register_write: "レジスタ書き込み失敗",
  settings_readback: "サーボ設定の照合失敗", off_readback: "トルクOFF未確認",
};
const angle = (v: number | null) => v == null ? "—" : v.toFixed(2)+"°";
const countDeg = (v: number) => (v*360/4096).toFixed(2)+"°";

export function FaultEvidenceDiagnostic({ data, existingFeedback=false }: {data: FaultEvidence; existingFeedback?: boolean}) {
  const m=data.measurement, t=data.threshold;
  return <>
    {data.cause !== "original" && <strong>{evidenceCauses[data.cause] ?? data.cause}</strong>}
    <div>{stages[data.phase] ?? data.phase} · 最終目標 {angle(data.target_deg)} · 中間指令 {angle(data.commanded_deg)}</div>
    {data.fault === "following" && <div>追従誤差 {angle(data.error_deg)}（raw {data.error_raw ?? "—"}）
      · 瞬間上限 {countDeg(t.follow_counts)} · 遅れ閾値 {countDeg(t.pause_counts)} / {t.stall_ms} ms
      {data.lag_ms != null && <> · 遅れ継続 {data.lag_ms} ms</>}</div>}
    {data.cause === "deadline" && <div>監視間隔 {data.value_raw} ms / 期限 {t.deadline_ms} ms</div>}
    {data.cause === "step_size" && <div>増分 {data.value_raw} raw / 上限 {t.step_counts} raw</div>}
    {data.register && <div>レジスタ {data.register.address} · 期待値 {data.register.expected_raw} raw</div>}
    {m ? <>
      <div>{data.measurement_source==="cached_reply" ? "直前取得値（キャッシュ）" : "判定時取得値"}
        {data.sample_age_ms != null && <> · 取得から {data.sample_age_ms} ms</>}
        · 実測 {angle(m.position_deg)} · サーボ内部目標 {angle(m.goal_deg)}</div>
      <div>{!existingFeedback && <>電流 {m.current_a.toFixed(4)} A · 電圧 {m.voltage_v.toFixed(1)} V · 温度 {m.temperature_c} ℃
        · トルク {torque(m.torque)} · </>}制限設定 {m.torque_limit_raw}/1000</div>
      <div>速度 raw {m.speed_raw} · 負荷 raw {m.load_raw}
        · 設定速度 raw {m.setting_speed_raw} · 加速度 raw {m.acceleration_raw}</div>
    </> : <div>検出時の測定値なし{data.probe_status && <> · {probes[data.probe_status] ?? data.probe_status} · エラー {data.device_error}</>}</div>}
  </>;
}
