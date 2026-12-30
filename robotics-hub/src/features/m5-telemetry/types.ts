import type { Ver002Node, Ver002Drive, Ver002Timing } from "./ver002Types";
/** Ver_002 と Isaac Sim の表示・記録用の型。旧記録のフィールド名は保存形式としてのみ残す。 */

/** Hub / PC 共通のイベントリング。追記配信 */
export const M5_EVENTS_MAX = 5000;
/** 全10軸のサーボ報告電源値。 */
export const M5_POWER_CHS = 10;

/** 関節ごとの電源グラフ色 */
export const M5_POWER_PLOT_COLORS = [
  "#feca57",
  "#e67e22",
  "#00d2d3",
  "#5f27cd",
  "#10ac84",
  "#ee5253",
  "#54a0ff",
  "#c8d6e5",
  "#a29bfe",
  "#ff9ff3",
];

export type M5Status = {
  manual_model?: string | null;
  ipad_clients: number;
  pc_locked: boolean;
  connected: boolean;
  port: string;
  name: string;
  hello: string;
  /** ATOM USB プロトコル版。HELLO の ver=。0 / 未指定は未受信 */
  fw_ver?: number;
  mode: string;
  bridge_port: number;
};

export type M5Frame = {
  t: number;
  seq: number;
  /** Physical RS485 nodes (absent in simulation and historical recordings). */
  rs485_nodes?: Ver002Node[];
  rs485_protocol?: 19 | 20;
  rs485_timing?: Ver002Timing | null;
  rs485_drive?: Ver002Drive | null;
  period_us: number;
  loop_us: number;
  sense_us: number;
  /**
   * 1 周期の内訳 [µs]。受信時刻から左へ、センサ → 状態+政策 → 指令送信、と積む。
   * 古い中継や Isaac では欠ける。欠けるときは 0 扱いで、印は受信時刻の点だけ。
   */
  state_us?: number;
  policy_us?: number;
  act_us?: number;
  jitter_us: number;
  overrun: boolean;
  cmd: Array<number | null>;
  raw: Array<number | null>;
  unwrap: Array<number | null>;
  corr: Array<number | null>;
  as_ok: boolean[];
  mag: number[];
  agc: number[];
  torque_source?: "projected" | "estimated";
  torque_nm?: Array<number | null> | null;
  volt: Array<number | null>;
  amp: Array<number | null>;
  watt: Array<number | null>;
  ina_ok: boolean[];
  i2c_err: number;
  servo_ok: boolean;
  mode: string;
  out_mask: number;
  map_ok?: boolean[];
  /** 右足 DF9-40（足裏センサー）。未割当・欠測なら ok=false */
  foot?: M5FootSample | null;
  /**
   * 左足。現行実機では足圧未取得。
   * Isaac は右足と同じ四隅を入れる。無いときは左足裏を未検出のままにする。
   */
  foot_left?: M5FootSample | null;
  /**
   * 歩行再生の左スティック。実機と、バーで関節を動かす再生には無い。
   * x は右が正、y は奥が正。vx は方策が受け取った前進 [m/s]。
   */
  stick?: M5Stick | null;
  /**
   * 歩行再生で、方策が見ている関節以外の観測。
   * 関節の度は cmd と corr。ここには重力、角速度、位相、生の出力だけが入る。
   */
  policy?: M5PolicyObs | null;
  /**
   * Isaac の出し元。heel は手動の踵操作、walk は歩行再生。
   * 実機と、バーで関節を動かす再生には無い。
   */
  drive?: "heel" | "walk" | null;
};

/**
 * 歩行再生の policy 観測。体座標は前が +x、左が +y、上が +z。
 * 関節角はこの中に無い。画面の度はフレームの cmd（目標）と corr（今の角）。
 */
export type M5PolicyObs = {
  /** 体から見た重力。直立は z が約 −1。 */
  gravity: number[];
  /** 体座標の角速度 [rad/s]。軸は重力と同じ。 */
  ang_vel: number[];
  phase_sin: number;
  phase_cos: number;
  /** 1 ストライドの秒。左右 1 歩ずつ。 */
  period_s: number;
  /** 方策が見ている前進 [m/s] とヨー [rad/s]。 */
  vx: number;
  yaw: number;
  /**
   * 生の出力 1 が、直立からこのラジアンだけ目標を動かす。
   * 画面の度は、この値ではなく cmd を見る。
   */
  action_scale: number;
  /** 画面の関節順（右 5、左 5）。ネットワークの生出力。 */
  last_action: Array<number | null>;
};

/** 歩行再生で、指の位置と方策への速度を分ける */
export type M5Stick = {
  x: number;
  y: number;
  vx: number;
  max_vx: number;
  dead_zone: number;
};

/** 右足スレーブ 1 隅（Hub の PressureCornerSample と同じ形） */
export type M5FootCorner = {
  force_kg: number;
  force_pct?: number;
  voltage_v?: number;
  rs_ohm?: number;
  saturated?: boolean;
};

export type M5FootCorners = {
  top_left: M5FootCorner | null;
  top_right: M5FootCorner | null;
  bottom_right: M5FootCorner | null;
  bottom_left: M5FootCorner | null;
};

export type M5FootSample = {
  ok: boolean;
  seq: number;
  mask: number;
  force_kg: number;
  corners: M5FootCorners;
};

export type M5EventSnapshot = {
  seq: number;
  lines: string[];
};

export type M5EventAppend = {
  lines: { seq: number; text: string }[];
};

export type M5Hello = {
  status?: M5Status;
  frame?: M5Frame | null;
  events?: M5EventSnapshot | string[];
  record?: M5RecordStatus;
};

/** CoreS3 本記録のライブ状態（Socket.IO m5/record） */
export type M5RecordStatus = {
  recording: boolean;
  id: string | null;
  name: string;
  notes?: string;
  started_at?: string | null;
  sample_count: number;
  elapsed_sec: number;
  error?: string;
};

/** PC ディスク上の 1 本（一覧・詳細） */
export type M5RecordMeta = {
  format_id: string;
  id: string;
  name: string;
  notes: string;
  started_at: string;
  ended_at: string | null;
  started_unix: number;
  ended_unix: number | null;
  duration_sec: number | null;
  sample_count: number;
  hz: number;
  port: string;
  atom_name: string;
  mode: string;
  hello: string;
  recording: boolean;
  bytes?: number;
  /** robot-recorder の take。映像が無い記録は null */
  camera?: M5RecordCamera | null;
};

/** M5 本記録と実機カメラ take の結び */
export type M5RecordCamera = {
  experiment_id?: string;
  take_id?: string;
  video_t0_unix?: number | null;
  mp4_url?: string | null;
  hls_url?: string | null;
  ok?: boolean;
  error?: string;
};

export type M5RecordDetail = M5RecordMeta;

/** グラフ用のリングバッファ 1 点 */
export function frameToHistory(frame: M5Frame): M5HistoryPoint {
  return {
    t: frame.t,
    cmd: frame.cmd,
    raw: frame.raw,
    unwrap: frame.unwrap,
    corr: frame.corr,
    volt: frame.volt,
    amp: frame.amp,
    watt: frame.watt,
    period_ms: frame.period_us / 1000,
    loop_ms: frame.loop_us / 1000,
    sense_ms: frame.sense_us / 1000,
    state_ms: (frame.state_us ?? 0) / 1000,
    policy_ms: (frame.policy_us ?? 0) / 1000,
    act_ms: (frame.act_us ?? 0) / 1000,
    overrun: Boolean(frame.overrun),
  };
}

/** グラフ用のリングバッファ 1 点 */
export type M5HistoryPoint = {
  t: number;
  cmd: Array<number | null>;
  raw: Array<number | null>;
  unwrap: Array<number | null>;
  corr: Array<number | null>;
  volt: Array<number | null>;
  amp: Array<number | null>;
  watt: Array<number | null>;
  period_ms: number;
  loop_ms: number;
  sense_ms: number;
  /** シミュレーションまたは旧記録の状態処理 */
  state_ms: number;
  /** 角度を決める処理。いまのファームは 0 */
  policy_ms: number;
  /** 指令を脚へ送る処理 */
  act_ms: number;
  overrun: boolean;
};

export type M5Cmd = Record<string, unknown> & { op: string };

export const M5_COLORS = {
  cmd: "#ff9f43",
  raw: "#54a0ff",
  unwrap: "#1dd1a1",
  corr: "#ff4757",
  volt: "#feca57",
  amp: "#00d2d3",
  watt: "#ff6b81",
  period: "#f5f6fa",
  loop: "#ff9f43",
  sense: "#54a0ff",
};
