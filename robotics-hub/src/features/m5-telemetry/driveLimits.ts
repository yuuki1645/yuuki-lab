import { holdRaw, holdDeg, feedbackDeg, commandDeg } from "./ver002Limits.ts";
import type { Ver002Drive, Ver002Node } from "./ver002Types";

const reasons: Record<string,string> = {
  none: "", lease: "操作リース切れ", feedback: "応答・電流・温度・電圧・トルク異常",
  range: "設計可動範囲外", not_stationary: "静止未確認", register: "設定・書込応答異常",
  following: "指令追従異常", rejected: "指令拒否", timeout: "監視・目標到達タイムアウト",
  hold_range:"保持開始範囲外", feedback_range:"実測角度異常", ramp_range:"中間指令の復帰経路異常",
  step_size:"指令変化量超過", collision:"左右脚の干渉のおそれ", pose_unknown:"両脚の姿勢を確認できません",
};

const degrees = (value: number) => ((value - 2048)*360/4096).toFixed(2) + "°";
const range = (limits: readonly number[]) => limits.join("〜") + "°";

export function holdProblem(node: Ver002Node): string | null {
  const id = "ID " + node.id + " ";
  const ch = node.ch % 5;
  const [lo, hi] = holdRaw[ch]!;
  if (node.status !== "ok" || node.raw == null || !Number.isInteger(node.raw)) return id + "未取得";
  if (node.raw < lo || node.raw > hi)
    return id + "実測 " + degrees(node.raw) + " / 保持範囲 " + range(holdDeg[ch]!);
  if (node.torque !== 0) return id + "トルクOFF未確認";
  if (node.moving !== 0 || node.speed_raw == null || (node.speed_raw & 0x7fff) !== 0) return id + "静止未確認";
  if (node.servo_status !== 0 || node.volt == null || node.volt < 10 || node.volt > 13 ||
      node.temp_c == null || node.temp_c > 55 || node.current_raw == null || node.current_raw > 230)
    return id + "電圧・電流・温度・サーボ状態を確認";
  return null;
}

export function faultMessage({fault, fault_ch, detail}: Ver002Drive): string {
  const label = reasons[fault] ?? fault;
  if (detail == null) return label;
  if (fault === "collision") return label + " · 推定間隔の下限 " + (detail/10).toFixed(1) + " mm";
  if (fault === "step_size") return label + " · " + detail + "カウント / 上限4カウント";
  if (fault_ch == null) return label;
  const ch = fault_ch % 5;
  if (fault === "ramp_range") return label + " · 中間指令 " + degrees(detail) + " / 通常指令 " + range(commandDeg[ch]!);
  if (fault === "hold_range" || fault === "feedback_range")
    return label + " · 実測 " + degrees(detail) + " / 許容 " + range((fault === "hold_range" ? holdDeg : feedbackDeg)[ch]!);
  return label;
}
