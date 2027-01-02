import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Sparkline, type SparkSeries } from "./Sparkline";
import {
  barViewWindow,
  LEG_BAR,
  LEG_PLOT_ITEMS,
  jointAngleWindow,
  type LegBarVisibility,
  type LegPlotKey,
  type LegPlotVisibility,
  type RightLegJoint,
} from "./rightLeg";

import { holdDeg, feedbackDeg } from "./ver002Limits";
import type { CompareJoint, Ver002Node } from "./ver002Types";
import { relativeDragTarget, type RelativeDrag } from "./relativeDrag";

type Props = {
  physical?: boolean;
  compareEnabled?: boolean;
  comparison?: CompareJoint;
  comparisonHistory?: (CompareJoint | null)[];
  comparisonStatus?: "follow" | "reference";
  liveHardware?: boolean;
  feedback?: Ver002Node;
  joint: RightLegJoint;
  routeLabel: string;
  torqueSource?: "projected" | "estimated";
  torqueNm?: number | null;
  cmd: number | null | undefined;
  corr: number | null | undefined;
  historyCmd: Array<number | null | undefined>;
  historyCorr: Array<number | null | undefined>;
  historyVolt: Array<number | null | undefined>;
  historyAmp: Array<number | null | undefined>;
  volt: number | null | undefined;
  amp: number | null | undefined;
  /** 5 軸共通。指令・補正は左軸(°)、電圧・電流は右軸 */
  plotOn: LegPlotVisibility;
  /** 関節カードのバー。指令・生角・ズレ・補正を個別に出す */
  barOn: LegBarVisibility;
  selected: boolean;
  disabled: boolean;
  /** 歩行再生。バーは方策の目標で、ドラッグでは動かない */
  policyOwned?: boolean;
  /** 補正バーの名前。Isaac では「補正（シミュ）」 */
  corrLabel?: string;
  /** この関節のセンサが無い。枠は残し、操作と色だけ落とす */
  inactive?: boolean;
  onSelect: () => void;
  onCommand: (deg: number) => void;
};

/** つまみからの許容距離（px）。トラックの空き部分をタップしても指令しない */
const THUMB_HIT_PX = 28;

/** 指令は人間の可動範囲で止め、0.5° に揃える。表示用の余白までは出さない。 */
function clampMotion(v: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, Math.round(v * 2) / 2));
}

function pct(v: number, min: number, max: number): number {
  if (max <= min) return 0;
  const t = (v - min) / (max - min);
  return Math.min(100, Math.max(0, t * 100));
}

/** 表示範囲に入る 10° 刻み。中立が 10° の倍数でも、緑の中立線とは別に残す。 */
function decadeTicks(min: number, max: number): number[] {
  const ticks: number[] = [];
  const first = Math.ceil((min - 1e-6) / 10) * 10;
  for (let deg = first; deg <= max + 1e-6; deg += 10) ticks.push(deg);
  return ticks;
}

function fmtSigned(v: number | null | undefined): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  const sign = v > 0 ? "+" : "";
  return `${sign}${v.toFixed(1)}°`;
}

/**
 * グラフ上の現在値。整数部を左スペース埋めして小数点位置を固定する。
 */
function fmtLive(
  v: number | null | undefined,
  intWidth: number,
  frac: number,
  unit: string
): string {
  const bodyWidth = 1 + intWidth + 1 + frac; // 符号 + 整数 + 小数点 + 小数
  if (typeof v !== "number" || !Number.isFinite(v)) {
    return `${"—".padStart(bodyWidth, " ")} ${unit}`;
  }
  const sign = v < 0 ? "-" : " ";
  const [ip = "0", fp = ""] = Math.abs(v).toFixed(frac).split(".");
  const intPart = ip.length > intWidth ? ip.slice(-intWidth) : ip.padStart(intWidth, " ");
  const fracPart = (fp + "0".repeat(frac)).slice(0, frac);
  return `${sign}${intPart}.${fracPart} ${unit}`;
}

/**
 * 1 関節の指令・生角・ズレ・補正バーとスパークライン。
 */
export function JointTripleBar({
  joint,
  compareEnabled = false, comparison, comparisonHistory, comparisonStatus,
  physical = false,
  liveHardware = false,
  feedback,
  routeLabel,
  torqueSource,
  torqueNm,
  cmd,
  corr,
  historyCmd,
  historyCorr,
  historyVolt,
  historyAmp,
  volt,
  amp,
  plotOn,
  barOn,
  selected,
  disabled,
  policyOwned = false,
  corrLabel = "補正",
  inactive = false,
  onSelect,
  onCommand,
}: Props) {
  // ドラッグの端は人間の可動。バーの左右は、その外側 20° まで描く。
  const motion = jointAngleWindow(joint.ch, liveHardware);
  const angleMin = motion.min;
  const angleMax = motion.max;
  const { min: viewMin, max: viewMax } = barViewWindow(joint.ch, liveHardware);
  const [feedbackMin, feedbackMax] = liveHardware ? feedbackDeg[joint.ch % 5]! : [angleMin, angleMax];
  const [holdMin, holdMax] = liveHardware ? holdDeg[joint.ch % 5]! : [angleMin, angleMax];
  const hasCmd = typeof cmd === "number" && Number.isFinite(cmd);
  const cmdVal = hasCmd ? cmd : null;
  const corrVal = typeof corr === "number" && Number.isFinite(corr) ? corr : null;
  const err = corrVal != null && cmdVal != null ? corrVal - cmdVal : null;
  const fmtCmd = fmtSigned;

  const [drag, setDrag] = useState<number | null>(null);
  const shownCmd = drag ?? cmdVal;
  // SM105BL も、ロックと未接続のとき以外はつまみを動かせる。
  const lockCmd = disabled;
  const trackRef = useRef<HTMLDivElement>(null);
  const dragging = useRef<number | null>(null);
  const moved = useRef(false);
  const relative = useRef<RelativeDrag | null>(null);
  const clearDrag = useCallback(() => {
    const pointerId = dragging.current;
    dragging.current = null;
    relative.current = null;
    moved.current = false;
    setDrag(null);
    const el = trackRef.current;
    if (pointerId !== null && el?.hasPointerCapture(pointerId)) {
      el.releasePointerCapture(pointerId);
    }
  }, []);

  // A drag must never resume when a disabled/hidden bar is re-enabled.
  // Layout cleanup also runs when the live/replay source changes.
  useLayoutEffect(() => {
    if (lockCmd || !hasCmd || !barOn.cmd) clearDrag();
    return clearDrag;
  }, [lockCmd, hasCmd, barOn.cmd, liveHardware, clearDrag]);

  const thumbX = useCallback(
    (deg: number): number | null => {
      const el = trackRef.current;
      if (!el) return null;
      const r = el.getBoundingClientRect();
      if (r.width <= 0) return null;
      const t = (deg - viewMin) / (viewMax - viewMin);
      return r.left + Math.min(1, Math.max(0, t)) * r.width;
    },
    [viewMin, viewMax]
  );

  const applyX = useCallback(
    (clientX: number) => {
      const el = trackRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      if (r.width <= 0) return;
      const t = Math.min(1, Math.max(0, (clientX - r.left) / r.width));
      // ポインタは表示範囲（余白込み）から読み、指令は可動範囲で止める。
      const raw = viewMin + t * (viewMax - viewMin);
      const deg = clampMotion(raw, angleMin, angleMax);
      setDrag(deg);
      onCommand(deg);
    },
    [angleMin, angleMax, onCommand, viewMin, viewMax]
  );

  // iOS は CSS だけでは長押しメニューが残ることがある
  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    const block = (e: Event) => e.preventDefault();
    el.addEventListener("selectstart", block);
    el.addEventListener("contextmenu", block);
    return () => {
      el.removeEventListener("selectstart", block);
      el.removeEventListener("contextmenu", block);
    };
  }, [barOn.cmd]);

  return (
    <article
      className={
        "m5-jrow" +
        " m5-jrow--sm105" +
        (selected && !inactive ? " m5-jrow--on" : "") +
        (inactive ? " m5-jrow--idle" : "")
      }
      onClick={inactive ? undefined : onSelect}
      onContextMenu={(e) => e.preventDefault()}
    >
      <div className="m5-jrow__body">
        <div className="m5-jrow__left">
          <div className="m5-jrow__name">
            <header className="m5-jrow__head">
              <h2>{joint.label}</h2>
              <span>ch{joint.ch}{physical ? ` · ID ${joint.ch < 5 ? 11 + joint.ch : 16 + joint.ch}` : ""}</span>
              <span className="m5-jrow__kind">SM105BL</span>
              <span
                className={
                  "m5-jrow__pwm" +
                  (!inactive ? " m5-jrow__pwm--on" : "")
                }
              >
                {physical ? ({ok:"応答 OK", timeout:"タイムアウト", device_error:"機器エラー", invalid_reply:"応答異常", unknown:"未取得"})[feedback?.status ?? "unknown"] : inactive ? "未接続" : policyOwned ? "外部操作" : "受信中"}
              </span>
            </header>
            <p
              className="m5-jrow__route"
              title={liveHardware ? `指令範囲 ${angleMin}〜${angleMax}° / 保持範囲 ${holdDeg[joint.ch % 5]!.join("〜")}° / 実測監視範囲 ${feedbackDeg[joint.ch % 5]!.join("〜")}°` : "論理関節番号とURDFの指令範囲。全軸0°が中立です。"}
            >
              {liveHardware ? "指令 " : ""}{routeLabel}
              {torqueSource && (
                <strong style={{ marginLeft: 12, color: "#c4a7ff", fontVariantNumeric: "tabular-nums" }}>
                  {torqueSource === "estimated" ? "推定トルク" : "トルク"} 目盛 ±{TORQUE_SCALE_NM} N·m
                </strong>
              )}
            </p>
          </div>
          <div className="m5-jrow__bars">
            {barOn.cmd ? (
            <BarRow label="指令" value={fmtCmd(shownCmd)} color={LEG_BAR.cmd}>
            <div className="m5-barhost">
            <div
              ref={trackRef}
              className={"m5-bar m5-bar--cmd" + (lockCmd && !policyOwned ? " m5-bar--off" : "")}
              title={liveHardware ? "相対ドラッグ：10pxで1°、タップのみでは動きません" : undefined}
              onContextMenu={(e) => e.preventDefault()}
              onPointerDown={(e) => {
                if (lockCmd || shownCmd == null || dragging.current !== null || !e.isPrimary || e.button !== 0) return;
                if (liveHardware) {
                  // The entire command track is a relative drag surface.
                  // Start from the current final target, never the touch location.
                  if (!Number.isFinite(e.clientX)) return;
                  relative.current = {
                    pointerId: e.pointerId, startX: e.clientX,
                    startDeg: shownCmd, lastDeg: shownCmd,
                  };
                } else {
                  const tx = thumbX(shownCmd);
                  if (tx == null || Math.abs(e.clientX - tx) > THUMB_HIT_PX) return;
                }
                e.currentTarget.setPointerCapture(e.pointerId);
                e.preventDefault();
                dragging.current = e.pointerId;
                moved.current = false;
                onSelect();
                setDrag(shownCmd);
              }}
              onPointerMove={(e) => {
                if (lockCmd || dragging.current !== e.pointerId) return;
                if (liveHardware) {
                  const session = relative.current;
                  if (!session || session.pointerId !== e.pointerId) return;
                  const deg = relativeDragTarget(session, e.clientX, angleMin, angleMax);
                  if (deg == null) return;
                  session.lastDeg = deg;
                  setDrag(deg);
                  onCommand(deg);
                } else {
                  moved.current = true;
                  applyX(e.clientX);
                }
              }}
              onPointerUp={(e) => {
                if (dragging.current !== e.pointerId) return;
                // Releasing a real robot bar keeps the last submitted target.
                // Do not send another target from a pointer-up coordinate.
                if (!liveHardware && !lockCmd && moved.current) applyX(e.clientX);
                clearDrag();
              }}
              onPointerCancel={(e) => {
                if (dragging.current !== e.pointerId) return;
                clearDrag();
              }}
              onLostPointerCapture={(e) => {
                if (dragging.current !== e.pointerId) return;
                clearDrag();
              }}
            >
              <i
                className="m5-bar__fill m5-bar__fill--hatch-cmd"
                style={{ width: shownCmd != null ? `${pct(shownCmd, viewMin, viewMax)}%` : "0%" }}
              />
              <AngleScale
                viewMin={viewMin}
                viewMax={viewMax}
                neutral={motion.neutral}
                limitMin={angleMin}
                limitMax={angleMax}
                limitLabel={liveHardware ? "指令範囲" : undefined}
              />
              {shownCmd != null ? (
                <b
                  className={
                    "m5-bar__thumb" +
                    (shownCmd < holdMin || shownCmd > holdMax ? " m5-bar__thumb--danger" : "")
                  }
                  style={{ left: `${pct(shownCmd, viewMin, viewMax)}%` }}
                />
              ) : null}
            </div>
            <DangerRails
              viewMin={viewMin}
              viewMax={viewMax}
              limitMin={angleMin}
              limitMax={angleMax}
                limitLabel={liveHardware ? "指令範囲" : undefined}
              neutral={motion.neutral}
            />
            </div>
          </BarRow>
            ) : null}

            {barOn.err ? (
          <BarRow label="ズレ" value={fmtSigned(err)} color={LEG_BAR.err}>
            <div className="m5-barhost">
            <div className="m5-bar m5-bar--err">
              {corrVal != null && shownCmd != null ? (
                <i
                  className="m5-bar__fill m5-bar__fill--err"
                  style={{
                    left: `${Math.min(pct(shownCmd, viewMin, viewMax), pct(corrVal, viewMin, viewMax))}%`,
                    width: `${Math.max(0.8, Math.abs(pct(corrVal, viewMin, viewMax) - pct(shownCmd, viewMin, viewMax)))}%`,
                  }}
                />
              ) : null}
              <AngleScale
                viewMin={viewMin}
                viewMax={viewMax}
                neutral={motion.neutral}
                limitMin={feedbackMin}
                limitMax={feedbackMax}
                limitLabel={liveHardware ? "実測監視範囲" : undefined}
              />
            </div>
            <DangerRails
              viewMin={viewMin}
              viewMax={viewMax}
              limitMin={feedbackMin}
              limitMax={feedbackMax}
                limitLabel={liveHardware ? "実測監視範囲" : undefined}
              neutral={motion.neutral}
            />
            </div>
          </BarRow>
            ) : null}

            {barOn.corr ? (
          <BarRow label={compareEnabled ? "実機" : corrLabel} value={fmtSigned(corrVal)} color={compareEnabled ? "var(--m5-real)" : LEG_BAR.corr}>
            <div className="m5-barhost">
            <div className="m5-bar">
              <i
                className={"m5-bar__fill m5-bar__fill--hatch-corr" + (compareEnabled ? " m5-bar__fill--real" : "")}
                style={{ width: corrVal != null ? `${pct(corrVal, viewMin, viewMax)}%` : "0%" }}
              />
              <AngleScale
                viewMin={viewMin}
                viewMax={viewMax}
                neutral={motion.neutral}
                limitMin={feedbackMin}
                limitMax={feedbackMax}
                limitLabel={liveHardware ? "実測監視範囲" : undefined}
              />
            </div>
            <DangerRails
              viewMin={viewMin}
              viewMax={viewMax}
              limitMin={feedbackMin}
              limitMax={feedbackMax}
                limitLabel={liveHardware ? "実測監視範囲" : undefined}
              neutral={motion.neutral}
            />
            </div>
          </BarRow>
            ) : null}
            {compareEnabled && barOn.corr && <>
              <BarRow label="Sim" value={fmtSigned(comparison?.sim_deg)} color="var(--m5-sim)">
                <div className="m5-bar" aria-label="Sim角度（表示専用）">
                  {comparison?.sim_deg != null && <i className="m5-bar__fill m5-bar__fill--sim"
                    style={{width: `${pct(comparison.sim_deg, viewMin, viewMax)}%`}} />}
                  <AngleScale viewMin={viewMin} viewMax={viewMax} neutral={motion.neutral}
                    limitMin={feedbackMin} limitMax={feedbackMax} />
                </div>
              </BarRow>
              <div className="m5-jrow__compare">
                <span className="m5-real">実機（対応） {fmtSigned(comparison?.real_deg)}</span>
                <span>{comparisonStatus === "follow" ? "実−Sim " + fmtSigned(comparison?.real_deg != null && comparison.sim_deg != null ? comparison.real_deg - comparison.sim_deg : null) : comparison ? "参考値・追従外" : "比較待ち"}</span>
                <span className="m5-sim">Sim追従差 {fmtSigned(comparison?.sim_deg != null && comparison.sim_goal_deg != null ? comparison.sim_deg - comparison.sim_goal_deg : null)}</span>
              </div>
            </>}
            {torqueSource && <TorqueBar value={inactive ? null : torqueNm} />}
          </div>
        </div>

        <div className="m5-jrow__plot">
          <PlotLiveReadout
            plotOn={plotOn}
            cmd={inactive ? null : shownCmd}
            corr={inactive ? null : corrVal}
            corrLabel={compareEnabled ? "実機角" : corrLabel}
            comparing={compareEnabled}
            volt={volt}
            amp={amp}
          />
          {compareEnabled && plotOn.corr && <div className="m5-jrow__compare-legend">
            <span className="m5-real">━ 実機角</span> <span className="m5-sim">━ Sim角</span>
            <span>{comparisonHistory ? (comparison ? "時刻対応" : "比較履歴・更新待ち") : "実機 live"}{comparisonStatus === "reference" ? "・参考" : ""}</span>
            <span>電圧・電流は実機のみ</span>
          </div>}
          <Sparkline
            className="m5-spark m5-spark--row"
            height={112}
            breakOnMissing={physical}
            showAxes
            series={buildPlotSeries(
              plotOn,
              comparisonHistory ? comparisonHistory.map(v => v?.real_goal_deg) : historyCmd,
              comparisonHistory ? comparisonHistory.map(v => v?.real_deg) : historyCorr,
              comparisonHistory ? comparisonHistory.map(v => v?.volt) : historyVolt,
              comparisonHistory ? comparisonHistory.map(v => v?.amp) : historyAmp,
              feedbackMin,
              feedbackMax,
              comparisonHistory?.map(v => v?.sim_deg), compareEnabled
            )}
          />
        </div>
      </div>
    </article>
  );
}

/** トグルで選んだ系列だけ、物理単位のまま左右軸へ載せる */
function buildPlotSeries(
  plotOn: LegPlotVisibility,
  historyCmd: Array<number | null | undefined>,
  historyCorr: Array<number | null | undefined>,
  historyVolt: Array<number | null | undefined>,
  historyAmp: Array<number | null | undefined>,
  angleMin: number,
  angleMax: number,
  simAngles?: Array<number | null | undefined>, comparing = false
): SparkSeries[] {
  const series: SparkSeries[] = [];
  if (plotOn.cmd) {
    series.push({
      key: "cmd",
      color: LEG_BAR.cmd,
      values: historyCmd,
      yMin: angleMin,
      yMax: angleMax,
      axis: "left",
      unit: "°",
    });
  }
  if (plotOn.corr) {
    series.push({
      key: "corr",
      color: comparing ? "var(--m5-real)" : LEG_BAR.corr,
      values: historyCorr,
      yMin: angleMin,
      yMax: angleMax,
      axis: "left",
      unit: "°",
    });
  }
  if (plotOn.corr && simAngles) {
    series.push({key: "sim", color: "var(--m5-sim)", values: simAngles,
      yMin: angleMin, yMax: angleMax, axis: "left", unit: "°"});
  }
  if (plotOn.volt) {
    series.push({
      key: "volt",
      color: comparing ? "#fb923c" : LEG_BAR.volt,
      values: historyVolt,
      yMin: 0,
      yMax: 15,
      axis: "right",
      unit: "V",
    });
  }
  if (plotOn.amp) {
    series.push({
      key: "amp",
      color: comparing ? "#c4a7ff" : LEG_BAR.amp,
      values: historyAmp,
      yMin: 0,
      yMax: 8,
      axis: "right",
      unit: "A",
    });
  }
  return series;
}

const LIVE_FMT: Record<LegPlotKey, { intWidth: number; frac: number; unit: string }> = {
  cmd: { intWidth: 3, frac: 1, unit: "°" },
  corr: { intWidth: 3, frac: 1, unit: "°" },
  volt: { intWidth: 2, frac: 2, unit: "V" },
  amp: { intWidth: 2, frac: 2, unit: "A" },
};

/** トグル中の系列の現在値。等幅固定桁でグラフの上に出す */
function PlotLiveReadout({
  plotOn,
  cmd,
  corr,
  corrLabel,
  comparing = false,
  volt,
  amp,
}: {
  corrLabel: string;
  comparing?: boolean;
  plotOn: LegPlotVisibility;
  cmd: number | null;
  corr: number | null;
  volt: number | null | undefined;
  amp: number | null | undefined;
}) {
  const values: Record<LegPlotKey, number | null | undefined> = { cmd, corr, volt, amp };
  const items = LEG_PLOT_ITEMS.filter((item) => plotOn[item.key]);
  if (!items.length) return null;
  return (
    <div className="m5-jrow__live">
      {items.map((item) => {
        const spec = LIVE_FMT[item.key];
        const value = values[item.key];
        // 数値が無い系列（シミュの電圧・電流など）は枠を残して色だけ落とす。
        const color = comparing ? ({corr: "var(--m5-real)", volt: "#fb923c", amp: "#c4a7ff", cmd: LEG_BAR.cmd})[item.key] : item.color;
        const idle = typeof value !== "number" || !Number.isFinite(value);
        return (
          <span
            key={item.key}
            className={"m5-jrow__live-item" + (idle ? " m5-jrow__live-item--idle" : "")}
          >
            <span className="m5-jrow__live-lab" style={idle ? undefined : { color }}>
              {item.key === "corr" ? corrLabel : item.label}
            </span>
            <span className="m5-jrow__live-val" style={idle ? undefined : { color }}>
              {fmtLive(value, spec.intWidth, spec.frac, spec.unit)}
            </span>
          </span>
        );
      })}
    </div>
  );
}

/**
 * 可動範囲の外側 20° を、バーの直下にある細い赤線で示す。
 * 左端から下限までと、上限から右端まで。正常に動かせる区間には線を引かない。
 * バー本体は角丸のまま残すため、線と丸はトラックの外（m5-barhost）に置く。
 */
function DangerRails({
  viewMin,
  viewMax,
  limitMin,
  limitMax,
  neutral,
  limitLabel = "可動範囲",
}: {
  viewMin: number;
  viewMax: number;
  limitMin: number;
  limitMax: number;
  neutral: number;
  limitLabel?: string;
}) {
  const limitLeft = pct(limitMin, viewMin, viewMax);
  const limitRight = pct(limitMax, viewMin, viewMax);
  return (
    <>
      <span
        className="m5-bar__danger"
        style={{ left: 0, width: `${Math.max(0, limitLeft)}%` }}
        title={limitLabel + "の外側"}
      />
      <span
        className="m5-bar__danger"
        style={{ left: `${limitRight}%`, width: `${Math.max(0, 100 - limitRight)}%` }}
        title={limitLabel + "の外側"}
      />
      <span
        className="m5-bar__neutral-dot"
        style={{ left: `${pct(neutral, viewMin, viewMax)}%` }}
        title="中立"
      />
    </>
  );
}

/**
 * 可動範囲の端を実線で示し、その上に 10° の点線と中立の緑線を載せる。
 * 外側 20° の危険域はバーの中には塗らず、DangerRails がバーの直下に赤線で示す。
 * 点線の間隔は軸ごとに変わる。可動範囲が広い関節ほど、同じバー幅で 10° が狭く見える。
 */
function AngleScale({
  viewMin,
  viewMax,
  neutral,
  limitMin,
  limitMax,
  limitLabel,
}: {
  viewMin: number;
  viewMax: number;
  neutral: number;
  limitMin: number;
  limitMax: number;
  limitLabel?: string;
}) {
  const limitLeft = pct(limitMin, viewMin, viewMax);
  const limitRight = pct(limitMax, viewMin, viewMax);
  return (
    <>
      <span className="m5-bar__limit" style={{ left: `${limitLeft}%` }} title={limitLabel ? limitLabel + "の下限" : "可動下限"} />
      <span className="m5-bar__limit" style={{ left: `${limitRight}%` }} title={limitLabel ? limitLabel + "の上限" : "可動上限"} />
      {decadeTicks(viewMin, viewMax).map((deg) => (
        <span
          key={deg}
          className="m5-bar__tick"
          style={{ left: `${pct(deg, viewMin, viewMax)}%` }}
        />
      ))}
      <span
        className="m5-bar__neutral"
        style={{ left: `${pct(neutral, viewMin, viewMax)}%` }}
        title="中立"
      />
    </>
  );
}

// Ver_002 URDF effort, shared across all ten joints. Display scale only.
const TORQUE_SCALE_NM = 4.9;

function TorqueBar({ value }: { value: number | null | undefined }) {
  const nm = value != null && Number.isFinite(value) ? value : null;
  const offset = Math.max(-1, Math.min(1, (nm ?? 0) / TORQUE_SCALE_NM)) * 50;
  const over = nm != null && Math.abs(nm) > TORQUE_SCALE_NM;
  const formatted = nm == null ? "—" : (nm > 0 ? "+" : "") + nm.toFixed(2);
  const description = nm == null ? "トルク未取得" : `${formatted} N·m${over ? "（表示範囲外）" : ""}`;
  return (
    <BarRow label="トルク" value={nm == null ? formatted : formatted + " N·m"} color="#c4a7ff">
      <div className="m5-bar" role="img" aria-label={description} title={description}>
        {nm != null && (
          <i className="m5-bar__fill" style={{
            left: `${50 + Math.min(0, offset)}%`,
            width: `${Math.abs(offset)}%`,
            background: "repeating-linear-gradient(120deg, #9562df 0 5px, #bb94fa 5px 9px)",
          }} />
        )}
        <i style={{ position: "absolute", inset: "0 auto 0 50%", width: 2, background: "#e1d5ff" }} />
        {over && <i style={{ position: "absolute", inset: offset < 0 ? "0 auto 0 0" : "0 0 0 auto", width: 4, background: "#ffc857" }} />}
      </div>
    </BarRow>
  );
}

function BarRow({
  label,
  value,
  color,
  children,
}: {
  label: string;
  value: string;
  color: string;
  children: ReactNode;
}) {
  return (
    <div className="m5-barrow">
      <span className="m5-barrow__lab" style={{ color }}>
        {label}
      </span>
      <span className="m5-barrow__val" style={{ color }}>
        {value}
      </span>
      {children}
    </div>
  );
}
