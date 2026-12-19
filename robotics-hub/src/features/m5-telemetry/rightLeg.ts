/** PR1_centered, logical channels only. RS485 IDs are assigned on hardware. */
export const MANUAL_MODEL = "PR1_centered";
export const SERVO_NEUTRAL_DEG = 0;
export const LEG_BAR = {
  cmd: "#f7c948",
  corr: "#3ee07f",
  err: "#ff4757",
  volt: "#ff6b6b",
  amp: "#4dabf7",
};

export type LegBarKey = "cmd" | "err" | "corr";

export type LegBarVisibility = Record<LegBarKey, boolean>;

export const LEG_BAR_ITEMS: { key: LegBarKey; label: string; color: string }[] = [
  { key: "cmd", label: "指令", color: LEG_BAR.cmd },
  { key: "err", label: "ズレ", color: LEG_BAR.err },
  { key: "corr", label: "補正", color: LEG_BAR.corr },
];

export const LEG_BAR_DEFAULT: LegBarVisibility = {
  cmd: true,
  err: true,
  corr: true,
};

/** 右脚 5 軸グラフで共通トグルする系列 */
export type LegPlotKey = "cmd" | "corr" | "volt" | "amp";

export type LegPlotVisibility = Record<LegPlotKey, boolean>;

export const LEG_PLOT_ITEMS: { key: LegPlotKey; label: string; color: string }[] = [
  { key: "cmd", label: "指令", color: LEG_BAR.cmd },
  { key: "corr", label: "補正", color: LEG_BAR.corr },
  { key: "volt", label: "電圧", color: LEG_BAR.volt },
  { key: "amp", label: "電流", color: LEG_BAR.amp },
];

export const LEG_PLOT_DEFAULT: LegPlotVisibility = {
  cmd: true,
  corr: true,
  volt: true,
  amp: true,
};

export type RightLegJointId =
  | "hipRoll"
  | "hipPitch"
  | "kneePitch"
  | "anklePitch"
  | "ankleRoll";

export type LegSide = "left" | "right";

export type RightLegJoint = {
  /** 左右で重ならない id。選択ハイライト用 */
  id: string;
  /** 右脚は実機ファームの論理関節 0〜4。左脚は 5〜9 */
  ch: number;
  label: string;
  short: string;
  side: LegSide;
};

/** 上から股ロール、股ピッチ、ひざ、かかとピッチ、かかとロール。左右で同じ順。 */
export const LEG_ROWS: { id: RightLegJointId; label: string; short: string }[] = [
  { id: "hipRoll", label: "股関節ロール", short: "HIP ROLL" },
  { id: "hipPitch", label: "股関節ピッチ", short: "HIP PITCH" },
  { id: "kneePitch", label: "ひざピッチ", short: "KNEE" },
  { id: "anklePitch", label: "かかとピッチ", short: "ANKLE" },
  { id: "ankleRoll", label: "かかとロール", short: "FOOT ROLL" },
];

/** 右脚 ch 0〜4、左脚 ch 5〜9。 */
export function legChannel(side: LegSide, row: number): number {
  return side === "right" ? row : 5 + row;
}

export function legJoint(side: LegSide, row: number): RightLegJoint {
  const def = LEG_ROWS[row];
  if (!def) {
    throw new Error(`脚の行番号が範囲外です: ${row}`);
  }
  const sideLabel = side === "left" ? "左" : "右";
  return {
    id: `${side}-${def.id}`,
    ch: legChannel(side, row),
    label: `${sideLabel} ${def.label}`,
    short: def.short,
    side,
  };
}

export const HUMAN_JOINT_LIMITS: Record<RightLegJointId, { min: number; max: number }> = {
  hipRoll: { min: -20, max: 45 },
  hipPitch: { min: -110, max: 30 },
  kneePitch: { min: 0, max: 130 },
  anklePitch: { min: -20, max: 90 },
  ankleRoll: { min: -30, max: 20 },
};

export const BAR_PAD_DEG = 20;

export type JointAngleWindow = { min: number; max: number; neutral: number };

/** 論理関節 0〜9 の人間の可動範囲と中立。左右は同じ行で同じ範囲。 */
export function jointAngleWindow(ch: number): JointAngleWindow {
  const joint = LEG_ROWS[ch % 5];
  if (!joint || ch >= 10) throw new RangeError(String(ch));
  const id = joint.id;
  const limits = HUMAN_JOINT_LIMITS[id];
  const neutral = SERVO_NEUTRAL_DEG;
  return { min: limits.min, max: limits.max, neutral };
}

/** 指令・補正バーの左右端。可動範囲の両側に BAR_PAD_DEG を足した表示範囲。 */
export function barViewWindow(ch: number): { min: number; max: number } {
  const motion = jointAngleWindow(ch);
  return { min: motion.min - BAR_PAD_DEG, max: motion.max + BAR_PAD_DEG };
}
