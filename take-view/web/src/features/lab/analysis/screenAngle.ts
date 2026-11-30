/**
 * 実験画面で関節角を読むときの単位。
 *
 * 記録と方策の中は、直立を 0 としたラジアンのまま。
 * 画面に出すときだけ、その関節の真下を足して度にする。
 * RDS51150 の真下は 135°、SM105BL の真下は 0°。
 * 頭打ちのような差には真下を足さない。
 */

import type { LabTakeContext, LabWindow, LabWindowSeries } from "../types";
import { formatNumber } from "./plotMath";

/** 絶対角（真下を足す）か、差（足さない）か。 */
export type AngleDisplay = "screen" | "delta";

const RAD_TO_DEG = 180 / Math.PI;
const DEG_TO_RAD = Math.PI / 180;

/**
 * 契約が直立を書いていないときの並び。
 * 右 0–4、左 5–9。ひざとかかとピッチだけ SM105BL で 0°。
 */
const DEFAULT_UPRIGHT_DEG = [135, 135, 0, 0, 135, 135, 135, 0, 0, 135];

/** このチャンネルが、画面で度に直すラジアンならその種類。すでに度の欄は null。 */
const RADIAN_FIELDS: Record<string, AngleDisplay> = {
  obs: "screen",
  action_rad: "screen",
  cmd_rad: "screen",
  corr_rad: "screen",
  clip: "delta",
};

export function angleDisplayOf(channel: string): AngleDisplay | null {
  const field = channel.split(".")[1] ?? "";
  return RADIAN_FIELDS[field] ?? null;
}

/** 論理軸の真下。契約の upright_deg、無ければサーボ名、それも無ければ既定の並び。 */
export function uprightDegOf(joint: number, context: LabTakeContext | null | undefined): number {
  const listed = context?.upright_deg?.[joint];
  if (typeof listed === "number" && Number.isFinite(listed)) return listed;
  const servo = context?.servos?.[joint] ?? "";
  if (servo === "SM105BL") return 0;
  if (servo === "RDS51150") return 135;
  return DEFAULT_UPRIGHT_DEG[joint] ?? 135;
}

/** 直立 0 のラジアンを、描画用の度へ。差のときは uprightDeg を無視する。 */
export function radiansToDisplayDeg(rad: number, display: AngleDisplay, uprightDeg: number): number {
  const degrees = rad * RAD_TO_DEG;
  return display === "screen" ? uprightDeg + degrees : degrees;
}

/** 描画用の度から、括弧に添える元のラジアンへ戻す。 */
export function displayDegToRadians(deg: number, display: AngleDisplay, uprightDeg: number): number {
  const fromUpright = display === "screen" ? deg - uprightDeg : deg;
  return fromUpright * DEG_TO_RAD;
}

/** 「28.65°」。度の数値の直後に記号を付ける。無ければダッシュ。 */
export function formatDegrees(value: number | null | undefined, digits: number): string {
  if (value == null || !Number.isFinite(value)) return "\u2014";
  return `${formatNumber(value, digits)}\u00b0`;
}

/** 「28.4–29.1°」。範囲のうしろに一度だけ付ける。 */
export function formatDegreeSpan(min: number, max: number, digits: number): string {
  return `${formatNumber(min, digits)}\u2013${formatNumber(max, digits)}\u00b0`;
}

/** 「30.0° (0.524 rad)」。度が無ければダッシュ。ラジアンが無ければ度だけ。 */
export function formatAnglePair(deg: number | null | undefined, rad: number | null | undefined): string {
  if (deg == null || !Number.isFinite(deg)) return "\u2014";
  const head = formatDegrees(deg, 1);
  if (rad == null || !Number.isFinite(rad)) return head;
  return `${head} (${formatNumber(rad, 3)} rad)`;
}

/** バケットの最小と最大。度を主にして、ラジアンは括弧にまとめる。 */
export function formatAngleSpan(
  minDeg: number,
  maxDeg: number,
  minRad: number,
  maxRad: number
): string {
  return `${formatDegreeSpan(minDeg, maxDeg, 1)} (${formatNumber(minRad, 3)}\u2013${formatNumber(maxRad, 3)} rad)`;
}

/**
 * 凡例の1系列を、見出しごとのマスへ分ける。
 *
 * 間引き中は4マス。[度の最小, 度の最大, radの最小, radの最大]。
 * 1点のときは2マス。[度, rad]。
 * カーソルが無いときは空文字。欠測はダッシュ。マス数はモードで固定し、桁で変えない。
 */
export function formatAngleCells(
  point: { value: number | null; min?: number | null; max?: number | null } | null,
  envelope: boolean,
  display: AngleDisplay,
  uprightDeg: number
): string[] {
  const slots = envelope ? 4 : 2;
  if (!point) return Array.from({ length: slots }, () => "");
  const min = point.min;
  const max = point.max;
  if (envelope && min != null && max != null && Number.isFinite(min) && Number.isFinite(max)) {
    return [
      formatDegrees(min, 1),
      formatDegrees(max, 1),
      formatNumber(displayDegToRadians(min, display, uprightDeg), 3),
      formatNumber(displayDegToRadians(max, display, uprightDeg), 3),
    ];
  }
  if (!envelope && point.value != null && Number.isFinite(point.value)) {
    return [
      formatDegrees(point.value, 1),
      formatNumber(displayDegToRadians(point.value, display, uprightDeg), 3),
    ];
  }
  return Array.from({ length: slots }, () => "\u2014");
}

function mapValues(
  values: Array<number | null> | undefined,
  convert: (rad: number) => number
): Array<number | null> | undefined {
  if (!values) return values;
  return values.map((value) => (value == null || !Number.isFinite(value) ? value : convert(value)));
}

function mapSeries(series: LabWindowSeries, convert: (rad: number) => number): LabWindowSeries {
  return {
    v: mapValues(series.v, convert),
    min: mapValues(series.min, convert),
    max: mapValues(series.max, convert),
    mean: mapValues(series.mean, convert),
  };
}

/**
 * 指定したチャンネルだけを度へ写した窓。
 * 元の窓は変えない。重力や角速度など、渡していない欄はそのまま。
 */
export function presentWindow(
  data: LabWindow,
  display: AngleDisplay,
  uprightDeg: number,
  keys: readonly string[]
): LabWindow {
  const convert = (rad: number) => radiansToDisplayDeg(rad, display, uprightDeg);
  const series = { ...data.series };
  for (const key of keys) {
    const item = series[key];
    if (item) series[key] = mapSeries(item, convert);
  }
  return { ...data, series };
}
