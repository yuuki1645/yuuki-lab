import type { M5Frame, M5EventSnapshot, M5FootSample } from "./types";
/** v19/v20 bridge event. Assembly convention: 2048 = 0°, increasing = URDF positive. */
export type Ver002Node = {
  id: number;
  kind: "servo" | "foot";
  ch: number;
  name: string;
  status: "ok" | "timeout" | "device_error" | "invalid_reply" | "unknown";
  error: number | null;
  raw: number | null;
  delta_deg: number | null;
  goal_raw: number | null;
  goal_deg: number | null;
  volt: number | null;
  amp: number | null;
  watt: number | null;
  current_raw: number | null;
  speed_raw: number | null;
  load_raw: number | null;
  temp_c: number | null;
  torque: number | null;
  moving: number | null;
  servo_status: number | null;
};

export type Ver002Drive = {
  request_id: number;
  mode: "idle" | "holding" | "moving" | "fault" | "protective_hold";
  mask: number;
  unconfirmed: number;
  fault: string;
  detail?: number;
  fault_ch: number | null;
  targets: Array<number | null>;
};
export type DriveCommand = {op: "targets"; joints: {ch:number; deg:number}[]} | { op: "arm" | "zero" | "plus" | "minus" | "stop" | "hold" | "resume" | "lease" | "target"; reason?: string; value_ms?: number; timer_late_ms?: number; rtt_ms?: number; mask?: number; ch?: number; deg?: number };
export type DriveReply = { ok: boolean; error?: string; rejected?: boolean };

export type Ver002Timing = {
  boot_id: number; seq: number; control_ms: number; peak_control_ms: number;
  bus_failures: number; peak_transaction_us: number; stop_ms: number | null;
  age_ms: number[];
};

export type SimAction = "connect" | "off" | "standby" | "preview" | "follow" | "align" | "reset" | "crouch";
export type LiveFeet = {
  status: "follow" | "reference" | "held" | "fallen" | "waiting" | "outside_window" | "stale_sim" | "no_recent_usb";
  real_seq?: number;
  lag_ms?: number;
  age_ms?: number;
} & Partial<Record<"left" | "right" | "total" | "left_pct" |
  "sim_left" | "sim_right" | "sim_total" | "sim_left_pct" |
  "left_diff" | "right_diff" | "total_diff" | "left_pct_diff", number | null>>;

export type CompareJoint = {
  id: number; real_deg: number | null; real_goal_deg: number | null;
  sim_deg: number | null; sim_goal_deg: number | null; volt: number | null; amp: number | null;
};
export type LiveComparison = {
  connection: number; generation: number; revision: number; sim_seq: number;
  real_seq: number; aligned_ms: number; age_ms: number; lag_ms: number;
  status: "follow" | "reference";
  joints: CompareJoint[];
  soles: Record<"left" | "right", {real: M5FootSample | null; sim: M5FootSample | null}>;
};
export type ComparisonHistory = {key: string; samples: (LiveComparison | null)[]};
export const emptyComparisonHistory = (): ComparisonHistory => ({key: "", samples: []});

export function appendComparisonHistory(prev: ComparisonHistory, state: Ver002State): ComparisonHistory {
  if (!state.streaming || !state.sim_sync?.enabled || ["off", "disconnected", "connecting"].includes(state.sim_sync.state)) return emptyComparisonHistory();
  if (prev.key && !prev.key.startsWith(state.session + ":")) prev = emptyComparisonHistory();
  const p = state.sim_sync.comparison;
  const last = prev.samples[prev.samples.length - 1];
  if (!p || p.age_ms >= 500 || p.lag_ms < 0 || p.lag_ms > 150) {
    return last ? {...prev, samples: [...prev.samples, null].slice(-160)} : prev;
  }
  const key = [state.session, p.connection, p.generation, p.revision, p.status].join(":");
  if (key !== prev.key) return {key, samples: [p]};
  const prior = last ?? [...prev.samples].reverse().find(x => x !== null);
  if (prior && (p.sim_seq <= prior.sim_seq || p.aligned_ms <= prior.aligned_ms)) return prev;
  const gap = last && p.aligned_ms - last.aligned_ms > 500;
  return {key, samples: [...prev.samples, ...(gap ? [null] : []), p].slice(-160)};
}

export type SimDetail = {
  age_ns?: number; limit_ns?: number; stage?: "bridge" | "isaac";
  waist?: "level" | "raw" | "calibrated"; command_id?: string; pose_held?: boolean;
  issue?: string; axis?: number; degrees?: number;
  corrections?: {axis: number; measured: number; simulated: number}[];
};
export type FeedbackFault = {
  channel: number; servo_id: number; reasons: string[]; phase: string;
  elapsed_since_arm_ms: number | null; expected_torque: number;
  probe_status: string; device_error: number; deadline_age_ms?: number;
  measurement: {
    position_deg: number; goal_deg: number | null; current_raw: number; current_a: number;
    voltage_v: number; temperature_c: number; torque: number; servo_status: number;
  } | null;
  threshold: {
    voltage_min_v: number; voltage_max_v: number; temperature_max_c: number;
    current_raw_max: number; current_a_max: number;
  };
};
export type FaultEvidence = {
  fault: string; cause: string; channel: number | null; phase: string;
  measurement_source: "none" | "trigger_reply" | "cached_reply";
  sample_age_ms: number | null; lag_ms: number | null; value_raw: number;
  target_deg: number | null; commanded_deg: number | null; error_deg: number | null;
  error_raw: number | null; probe_status: string | null; device_error: number | null;
  measurement: { position_deg: number; goal_deg: number | null; voltage_v: number;
    current_a: number; temperature_c: number; torque: number; speed_raw: number;
    load_raw: number; torque_limit_raw: number; setting_speed_raw: number; acceleration_raw: number; } | null;
  register: {address: number; size: number; expected_raw: number} | null;
  threshold: { follow_counts: number; pause_counts: number; stall_ms: number; deadline_ms: number;
    step_counts: number; range_low_raw: number | null; range_high_raw: number | null; };
};
export type Ver002State = {
  fault_evidence?: FaultEvidence | null;
  feedback_fault?: FeedbackFault | null;
  imu_error?: string | null;
  sim_sync?: SimDetail & {
    feet?: LiveFeet;
    comparison?: LiveComparison | null;
    result?: (SimDetail & {action: SimAction; state: string}) | null;
    enabled: boolean; state: string; reason?: string | null; mode: SimAction; applied?: string;
    rtt_ms?: number; offset_ms?: number; sim_seq?: number; rtf?: number | null;
  };
  timing?: Ver002Timing | null;
  protocol: 19 | 20;
  mode: "read_only" | "right_test" | "joint_control";
  control_enabled: boolean;
  protective_hold?: boolean;
  hold_latched?: boolean;
  owner_age_ms?: number | null;
  hold_age_ms?: number | null;
  resume_ready?: boolean;
  control_owner: string | null;
  control_pending: boolean;
  drive: Ver002Drive | null;
  auto_record?: { active:boolean; frames:number; folder:string|null; pending:number; dropped:number; error:string|null; copy_error:string|null;
    copy_state?: "copying" | "retrying" | "complete" | "failed" | null; copy_folder?: string|null };
  session: string;
  port: string;
  usb_open: boolean;
  linked: boolean;
  streaming: boolean;
  bus_state: "ready" | "grove_error" | "checksum_error" | null;
  rtt_ms: number | null;
  seq: number | null;
  uptime_ms: number | null;
  period_us: number | null;
  scan_us: number | null;
  age_ms: number | null;
  tx_drops: number | null;
  rx_gaps: number;
  duplicates: number;
  crc_errors: number;
  header_errors: number;
  invalid_payloads: number;
  dropped_bytes: number;
  found: number | null;
  expected: number;
  nodes: Ver002Node[];
  error: string | null;
  frame: M5Frame | null;
  events?: M5EventSnapshot;
};

export type Ver002History = { session: string; seq: number; nodes: Ver002Node[]; frame: M5Frame | null };

/** One history sample per complete RS485 sweep, not per Socket.IO update. */
export function appendVer002History(
  previous: (Ver002History | null)[], state: Ver002State
): (Ver002History | null)[] {
  if (!state.streaming || state.seq === null) return [];
  const sample = { session: state.session, seq: state.seq, nodes: state.nodes, frame: state.frame };
  const last = previous[previous.length - 1];
  if (!last || last.session !== state.session) return [sample];
  const delta = (sample.seq - last.seq) >>> 0;
  if (delta === 0 || delta >= 0x80000000) return previous;
  return [...previous, ...(delta > 1 ? [null] : []), sample].slice(-160);
}
