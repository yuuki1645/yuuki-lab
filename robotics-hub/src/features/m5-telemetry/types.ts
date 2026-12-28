/** lab_debug.py の Socket.IO 中継（:8794）と揃える型。 */

export const M5_JOINTS = 10;
/** Hub / PC 共通のイベントリング。追記配信 */
export const M5_EVENTS_MAX = 5000;
/** 電源監視枠。論理関節と同じ 8。未割当は欠測 */
export const M5_INA_CHS = 8;
/** 既定プロファイルで INA を付ける軸数（PaHub 0x71 CH0/CH1） */
export const M5_INA_DEFAULT_ASSIGNED = 2;
export const M5_PANEL_COUNT = 2;

/** 関節ごとの電源グラフ色 */
export const M5_INA_PLOT_COLORS = [
  "#feca57",
  "#e67e22",
  "#00d2d3",
  "#5f27cd",
  "#10ac84",
  "#ee5253",
  "#54a0ff",
  "#c8d6e5",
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
  /** 実機の方策。シミュの橋には無い。 */
  policy?: M5Policy;
};

/** 腰の USB 0x19。重力は体座標。直立なら z が約 -1。 */
export type M5Policy = {
  enable: boolean;
  ran: boolean;
  reason: number;
  reason_text: string;
  /** 0 なし、1 速度制限、2 直立へ戻している、3 目標を固定。 */
  safety?: number;
  safety_text?: string;
  gravity: number[];
  gyro: number[];
  vx: number;
};

export type M5Control = {
  out: boolean[];
  cmd: number[];
  rand: boolean[];
  amp_limit: number;
  auto_scan: boolean;
  rand_min: number;
  rand_max: number;
  rand_hold_min: number;
  rand_hold_max: number;
  rand_jump: number;
  /** かかとピッチ COP 中心化（lab_debug の PC 閉ループ） */
  cop?: M5CopState;
};

/** PC 側 CopCtrl.to_dict() と揃える */
export type M5CopState = {
  p_on: boolean;
  sweep_on: boolean;
  sign: number;
  kp: number;
  neutral_confirmed: number | null;
  neutral_estimated: number | null;
  neutral_display: number | null;
  cop_y: number | null;
  cop_x: number | null;
  force_kg: number;
  force_ok: boolean;
  held: boolean;
  status: string;
  cmd_min: number;
  cmd_max: number;
  p_slew_dps: number;
  sweep_slew_dps: number;
  heel_ch: number;
};

export const M5_COP_IDLE: M5CopState = {
  p_on: false,
  sweep_on: false,
  sign: 1,
  kp: 10,
  neutral_confirmed: null,
  neutral_estimated: null,
  neutral_display: null,
  cop_y: null,
  cop_x: null,
  force_kg: 0,
  force_ok: false,
  held: false,
  status: "待機",
  cmd_min: 100,
  cmd_max: 170,
  p_slew_dps: 5,
  sweep_slew_dps: 2,
  heel_ch: 3,
};

export type M5Frame = {
  t: number;
  seq: number;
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
  /** 右足 DF9-40（ATOM S3 Lite スレーブ）。未割当・欠測なら ok=false */
  foot?: M5FootSample | null;
  /**
   * 左足。CoreS3（USB ver 15）は両足を入れる。片脚の rt-usb（ver 14）では欠ける。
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

export type M5ScanNode = {
  hub: string;
  ch: number;
  addr: string;
  kind: string;
  mag: number;
  agc: number;
};

export type M5Scan = {
  nodes: M5ScanNode[];
};

/** 右足スレーブ 1 隅（Hub の PressureCornerSample と同じ形） */
export type M5FootCorner = {
  force_kg: number;
  force_pct?: number;
  voltage_v?: number;
  rs_ohm?: number;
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

export type M5FootRoute = {
  hub: number;
  ch: number;
  addr: number;
  /** false でも経路は残す。I2C から外すだけ */
  enabled?: boolean;
};

export type M5Route = {
  enc_hub: number;
  enc_ch: number;
  enc_addr: number;
  act_hub: number;
  act_ch: number;
  act_addr: number;
  servo_ch: number;
  ina_hub: number;
  ina_ch: number;
  ina_addr: number;
  /** false でも経路は残す。I2C から外すだけ */
  enabled?: boolean;
};

export type M5Profile = {
  routes: M5Route[];
  ina_options: string[];
  foot?: M5FootRoute;
  /** CoreS3 の左足。片脚ファームは欠ける。 */
  foot_left?: M5FootRoute | null;
  foot_options?: string[];
};

/** 校正マップ 1 点。as5600-servo-map-v1 の points[] と同じ */
export type M5CalPoint = {
  as5600: number;
  servo: number;
};

export type M5Cal = {
  status: string;
  map_ch: number;
  map_count: number;
  /** 最後に受信または送信した点列。未取得なら空 */
  map_points?: M5CalPoint[];
};

export type M5NvsEntry = {
  ns: string;
  key: string;
  type: number;
  size: number;
  /** 実バイトの hex（ファームが値を送ったとき） */
  data_hex?: string;
};

export type M5Nvs = {
  ok: boolean;
  entries: M5NvsEntry[];
  bytes: number;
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
  control?: M5Control;
  frame?: M5Frame | null;
  scan?: M5Scan;
  profile?: M5Profile;
  events?: M5EventSnapshot | string[];
  cal?: M5Cal;
  nvs?: M5Nvs;
  record?: M5RecordStatus;
};

/** lab_debug 本記録のライブ状態（Socket.IO m5/record） */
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

export type M5RecordDetail = M5RecordMeta & {
  profile?: M5Profile;
  scan?: M5Scan;
  control?: M5Control;
};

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

/** 再生中のスライダ 表示を、そのフレームの指令に合わせる */
export function controlFromFrame(frame: M5Frame, base?: M5Control | null): M5Control {
  const cmd = frame.cmd.map((v) => (typeof v === "number" && Number.isFinite(v) ? v : 0));
  // 再生でも 10 軸の出力ビットを落とさない。out_mask は uint16。
  const n = Math.max(M5_JOINTS, cmd.length);
  const out = Array.from({ length: n }, (_, i) => ((frame.out_mask >> i) & 1) === 1);
  return {
    out,
    cmd,
    rand: base?.rand ?? Array.from({ length: n }, () => false),
    amp_limit: base?.amp_limit ?? 8,
    auto_scan: false,
    rand_min: base?.rand_min ?? 40,
    rand_max: base?.rand_max ?? 230,
    rand_hold_min: base?.rand_hold_min ?? 0.7,
    rand_hold_max: base?.rand_hold_max ?? 1.4,
    rand_jump: base?.rand_jump ?? 25,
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
  /** アンラップと校正マップ。政策の前 */
  state_ms: number;
  /** 角度を決める処理。いまのファームは 0 */
  policy_ms: number;
  /** 指令を脚へ送る処理 */
  act_ms: number;
  overrun: boolean;
};

export type M5Cmd = Record<string, unknown> & { op: string };

export const MAG_LABEL: Record<number, string> = {
  0: "OK",
  1: "磁石なし",
  2: "弱い",
  3: "強い",
  4: "I2C",
  255: "—",
};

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

/** トポロジのユニット種類。PC の lab_debug 木と同じ色分け */
export const KIND_META: Record<string, { label: string; color: string }> = {
  pahub: { label: "PaHub", color: "#a29bfe" },
  servo: { label: "サーボ", color: "#ff9f43" },
  as5600: { label: "AS5600", color: "#54a0ff" },
  ina226: { label: "INA226", color: "#feca57" },
  foot: { label: "足圧", color: "#ff6b9d" },
};

export function kindMeta(kind: string): { label: string; color: string } {
  return KIND_META[kind] ?? { label: kind, color: "#8b9bb0" };
}
