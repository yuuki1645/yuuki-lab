import { commandDeg, feedbackDeg } from "./ver002Limits";
import urdf from "../../../../fusion-urdf-export/Ver_002/PR1_centered/BipedAssembly2_description/urdf/BipedAssembly2.urdf?raw";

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

export const BAR_PAD_DEG = 20;

export type JointAngleWindow = { min: number; max: number; neutral: number };

function degrees(raw: string | null): number {
  if (!raw?.trim()) throw new Error("Missing URDF limit");
  const deg = Number(raw) * 180 / Math.PI;
  if (!Number.isFinite(deg)) throw new Error("Invalid URDF limit");
  // Six decimal places in the exported radians.
  return Math.abs(deg - Math.round(deg)) < 0.00003 ? Math.round(deg) : deg;
}

export function readJointWindows(xml: string): JointAngleWindow[] {
  const robot = new DOMParser().parseFromString(xml, "application/xml").documentElement;
  const joints = robot.querySelectorAll(":scope > joint");
  if (robot.tagName !== "robot" || joints.length !== 10) throw new Error("Expected ten URDF joints");
  return ["right", "left"].flatMap(side => LEG_ROWS.map(({ id }) => {
    const name = side + "_" + id.replace(/[A-Z]/g, c => "_" + c.toLowerCase());
    const joint = Array.from(joints).find(j => j.getAttribute("name") === name);
    const limits = joint?.querySelectorAll(":scope > limit");
    const limit = limits?.item(0);
    if (joint?.getAttribute("type") !== "revolute" || limits?.length !== 1 || !limit)
      throw new Error("Missing revolute limit: " + name);
    const min = degrees(limit.getAttribute("lower"));
    const max = degrees(limit.getAttribute("upper"));
    if (min > 0 || max < 0 || min >= max) throw new Error("Invalid limits: " + name);
    return { min, max, neutral: SERVO_NEUTRAL_DEG };
  }));
}

const windows = readJointWindows(urdf);

export function jointAngleWindow(ch: number, liveHardware = false): JointAngleWindow {
  const window = windows[ch];
  if (!Number.isInteger(ch) || !window) throw new RangeError(String(ch));
  if (liveHardware) {
    const [min, max] = commandDeg[ch % 5]!;
    return { min, max, neutral: SERVO_NEUTRAL_DEG };
  }
  return { ...window };
}

/** 指令・補正バーの左右端。可動範囲の両側に BAR_PAD_DEG を足した表示範囲。 */
export function barViewWindow(ch: number, liveHardware = false): { min: number; max: number } {
  const motion = jointAngleWindow(ch, liveHardware);
  const [min, max] = liveHardware ? feedbackDeg[ch % 5]! : [motion.min, motion.max];
  return { min: min - BAR_PAD_DEG, max: max + BAR_PAD_DEG };
}
