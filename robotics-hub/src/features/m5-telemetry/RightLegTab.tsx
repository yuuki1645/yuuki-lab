import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { RightLegSchematic } from "./RightLegSchematic";
import { JointTripleBar } from "./JointTripleBar";
import { FootComparison } from "./FootComparison";
import type { LiveFeet, LiveComparison } from "./ver002Types";
import { RightFootSole } from "./RightFootSole";
import { PolicyObservePanel } from "./PolicyObservePanel";
import { StickCommandPad } from "./StickCommandPad";
import {
  LEG_BAR_DEFAULT,
  LEG_BAR_ITEMS,
  LEG_PLOT_DEFAULT,
  LEG_PLOT_ITEMS,
  LEG_ROWS,
  MANUAL_MODEL,
  jointAngleWindow,
  legJoint,
  type LegBarKey,
  type LegPlotKey,
} from "./rightLeg";
import { servoId } from "./jointControlRules";
import { CycleSweep } from "./CycleSweep";
import type { M5Cmd, M5Frame, M5HistoryPoint } from "./types";

type Props = {
  canCmd: boolean;
  frame: M5Frame | null;
  history: M5HistoryPoint[];
  send: (cmd: M5Cmd) => void;
  liveFeet?: LiveFeet;
  comparison?: LiveComparison | null;
  comparisonHistory?: (LiveComparison | null)[];
  physical?: boolean;
  physicalControl?: {mask: number; targets: Array<number | null>; onTarget: (ch:number,deg:number)=>void};
  /** 再生中は記録の時刻。ライブは null で、タイムラインが壁時計で進む。 */
  sweepClockSec?: number | null;
  /** ライブなら true。再生は記録時刻に合わせ、壁時計では動かさない。 */
  sweepLive?: boolean;
  /** 左カラム上段。実機カメラ（ライブ／再生） */
  cameraPane: ReactNode;
};

/** 制御タイムラインの開閉。このタブを開いているあいだだけ残す。 */
const SWEEP_OPEN_KEY = "m5-sweep-open";

function loadSweepOpen(): boolean {
  try {
    const raw = sessionStorage.getItem(SWEEP_OPEN_KEY);
    if (raw === "0") return false;
    if (raw === "1") return true;
  } catch {
    // 保存が読めないときは、今までどおり開いた状態にする。
  }
  return true;
}

export function RightLegTab({
  canCmd,
  frame,
  history,
  send,
  liveFeet,
  comparison,
  comparisonHistory = [],
  physical = false,
  physicalControl,
  cameraPane,
  sweepClockSec = null,
  sweepLive = true,
}: Props) {
  const [expired, setExpired] = useState<LiveComparison | null>(null);
  useEffect(() => {
    if (!comparison) return;
    const timer = window.setTimeout(() => setExpired(comparison), Math.max(0, 500 - comparison.age_ms));
    return () => window.clearTimeout(timer);
  }, [comparison]);
  const pair = comparison && comparison !== expired && comparison.age_ms < 500
    && comparison.lag_ms >= 0 && comparison.lag_ms <= 150 ? comparison : null;
  const compareEnabled = Boolean(liveFeet);
  const compareHistory = compareEnabled && comparisonHistory.some(p => p !== null)
    ? (pair || comparisonHistory[comparisonHistory.length - 1] === null ? comparisonHistory : [...comparisonHistory, null])
    : undefined;
  const [selected, setSelected] = useState<string>("right-kneePitch");
  const [plotOn, setPlotOn] = useState(LEG_PLOT_DEFAULT);
  const [barOn, setBarOn] = useState(LEG_BAR_DEFAULT);
  const [sweepOpen, setSweepOpen] = useState(loadSweepOpen);
  const togglePlot = (key: LegPlotKey) => {
    setPlotOn((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const toggleBar = (key: LegBarKey) => {
    setBarOn((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const ready = LEG_ROWS.every((_, row) =>
    Number.isFinite(frame?.corr?.[row]) && Number.isFinite(frame?.corr?.[row + 5]));
  const policyOwned = frame?.stick != null;
  const heelOwned = frame?.drive === "heel";
  // シミュレーション中に別の制御経路がある場合はバーで操作しない。
  const remoteOwned = policyOwned || heelOwned;
  // 実機はサーボのフィードバック、Isaac はシミュレータの関節角。
  const corrLabel = "実測角";
  const enabled = canCmd && ready && !remoteOwned;
  const showSchematic = !physical && LEG_ROWS.every((_, row) => Number.isFinite(frame?.corr?.[row]));
  return (
    <section
      className="m5__section m5-leg"
      onContextMenu={(e) => e.preventDefault()}
    >
      <div className="m5-leg__toolbar">
        <p className="m5__meta">
          {physical ? physicalControl?.mask ? "SM105BL × 10 · 指令バーで選択軸の目標角を変更" : "SM105BL × 10 · 2048 = 0° · フィードバック表示" : enabled ? `Isaac Sim · ${MANUAL_MODEL} · SM105BL × 10 · 直立 0°` :
            `表示専用です。手動操作には ${MANUAL_MODEL} のシミュレーションを接続してください。`}
        </p>
        {!physical && <button type="button" className="m5__btn" disabled={!enabled}
          onClick={() => send({ op: "home", model: MANUAL_MODEL })}>全10軸を0°へ</button>}
        <div className="m5-leg__plot-togs" role="group" aria-label="バー表示項目">
          <span className="m5-leg__plot-togs-lab">バー</span>
          {LEG_BAR_ITEMS.map((item) => {
            const on = barOn[item.key];
            return (
              <button
                key={item.key}
                type="button"
                className={"m5-plot-tog" + (on ? " m5-plot-tog--on" : "")}
                style={{
                  color: compareEnabled ? (item.key === "corr" ? "var(--m5-real)" : item.color) : item.color,
                  borderColor: on ? (compareEnabled ? (item.key === "corr" ? "var(--m5-real)" : item.color) : item.color) : "rgba(255,255,255,0.18)",
                }}
                aria-pressed={on}
                onClick={() => toggleBar(item.key)}
              >
                {item.key === "corr" ? (compareEnabled ? "実機・Sim角" : corrLabel) : item.label}
              </button>
            );
          })}
        </div>
        <div className="m5-leg__plot-togs" role="group" aria-label="グラフ表示項目">
          <span className="m5-leg__plot-togs-lab">グラフ</span>
          {LEG_PLOT_ITEMS.map((item) => {
            const on = plotOn[item.key];
            return (
              <button
                key={item.key}
                type="button"
                className={"m5-plot-tog" + (on ? " m5-plot-tog--on" : "")}
                style={{
                  color: compareEnabled ? ({corr: "var(--m5-real)", volt: "#fb923c", amp: "#c4a7ff", cmd: item.color})[item.key] : item.color,
                  borderColor: on ? (compareEnabled ? ({corr: "var(--m5-real)", volt: "#fb923c", amp: "#c4a7ff", cmd: item.color})[item.key] : item.color) : "rgba(255,255,255,0.18)",
                }}
                aria-pressed={on}
                onClick={() => togglePlot(item.key)}
              >
                {item.key === "corr" ? (compareEnabled ? "実機・Sim角" : corrLabel) : item.label}
              </button>
            );
          })}
        </div>
        <div className="m5-leg__plot-togs" role="group" aria-label="制御タイムラインの表示">
          <span className="m5-leg__plot-togs-lab">タイムライン</span>
          <button
            type="button"
            className={"m5-plot-tog" + (sweepOpen ? " m5-plot-tog--on" : "")}
            style={{
              color: "#d6deea",
              borderColor: sweepOpen ? "#d6deea" : "rgba(255,255,255,0.18)",
            }}
            aria-pressed={sweepOpen}
            onClick={() => {
              const next = !sweepOpen;
              setSweepOpen(next);
              try {
                sessionStorage.setItem(SWEEP_OPEN_KEY, next ? "1" : "0");
              } catch {
                // 保存できなくても、この表示のあいだは押した状態のまま。
              }
            }}
          >
            表示
          </button>
        </div>
      </div>

      {sweepOpen ? (
        <CycleSweep history={history} clockSec={sweepClockSec} live={sweepLive} corrLabel={corrLabel} physical={physical} />
      ) : null}

      {frame?.policy ? <PolicyObservePanel frame={frame} /> : null}

      <div className="m5-leg__layout">
        {/* 左: 映像の下に足圧。中央バー／右グラフは従来幅をほぼ維持 */}
        <div className="m5-leg__sense">
          <div className="m5-leg__cam">{cameraPane}</div>
          {showSchematic && <RightLegSchematic
            angles={Object.fromEntries(LEG_ROWS.map(({id}, i) => [id, frame?.corr?.[i]]))}
            selected={LEG_ROWS.find(r => selected === "right-" + r.id)?.id ?? null}
            onSelect={id => setSelected("right-" + id)}
          />}
          {policyOwned && frame?.stick ? <StickCommandPad stick={frame.stick} /> : null}
          {liveFeet && <FootComparison data={liveFeet} />}
          {liveFeet && <div className="m5-sole-legend">
            <span className="m5-real">● 実機</span> <span className="m5-sim">● Sim（推定）</span>
            <span>{pair ? `時刻対応 ${pair.lag_ms} ms${pair.status === "reference" ? "・参考" : ""}` : "実機 live・Sim比較待ち"}</span>
          </div>}
          <div className="m5-leg__foot m5-leg__feet">
            <RightFootSole title="左足裏" sample={pair ? pair.soles.left.real : frame?.foot_left} sim={pair?.soles.left.sim} compare={Boolean(liveFeet)} identity={physical && !pair ? frame?.rs485_nodes?.find(n => n.id === 29) : undefined} large />
            <RightFootSole title="右足裏" sample={pair ? pair.soles.right.real : frame?.foot} sim={pair?.soles.right.sim} compare={Boolean(liveFeet)} identity={physical && !pair ? frame?.rs485_nodes?.find(n => n.id === 19) : undefined} large />
          </div>
        </div>
        <div className="m5-leg__rows">
          {LEG_ROWS.map((def, row) => (
            <div className="m5-leg__pair" key={def.id}>
              {(["left", "right"] as const).map((side) => {
                const j = legJoint(side, row);
                const live = Number.isFinite(frame?.corr?.[j.ch]);
                const physicalEnabled = Boolean(physical && physicalControl && j.ch < physicalControl.targets.length && (physicalControl.mask & (1<<j.ch)));
                const { min, max } = jointAngleWindow(j.ch, physical && sweepLive);
                const endpoint = frame?.rs485_drive?.targets[j.ch];
                const torque = frame?.rs485_nodes?.find(n => n.kind === "servo" && n.ch === j.ch)?.torque;
                const status = physical && frame?.rs485_protocol === 20
                  ? " · " + (torque === 1 ? "ON" : torque === 0 ? "OFF" : "未取得") +
                    (endpoint == null ? "" : " · 目標 " + ((endpoint - 2048)*360/4096).toFixed(1) + "°")
                  : "";
                return (
                  <JointTripleBar
                    key={j.id}
                    joint={j}
                    physical={physical}
                    liveHardware={physical && sweepLive}
                    feedback={frame?.rs485_nodes?.find(n => n.kind === "servo" && n.ch === j.ch)}
                    routeLabel={`${min}° … ${max}°${status}`}
                    cmd={physicalEnabled ? physicalControl?.targets[j.ch] : frame?.cmd?.[j.ch]}
                    corr={frame?.corr?.[j.ch]}
                    compareEnabled={compareEnabled}
                    comparison={pair?.joints.find(v => v.id === servoId(j.ch))}
                    comparisonHistory={compareHistory?.map(p => p?.joints.find(v => v.id === servoId(j.ch)) ?? null)}
                    comparisonStatus={pair?.status}
                    historyCmd={history.map(h => h.cmd[j.ch])}
                    historyCorr={history.map(h => h.corr[j.ch])}
                    historyVolt={history.map(h => h.volt?.[j.ch])}
                    historyAmp={history.map(h => h.amp?.[j.ch])}
                    torqueSource={frame?.torque_source}
                    torqueNm={frame?.torque_nm?.[j.ch]}
                    volt={frame?.volt?.[j.ch]}
                    amp={frame?.amp?.[j.ch]}
                    plotOn={plotOn}
                    barOn={barOn}
                    selected={selected === j.id}
                    inactive={!live}
                    policyOwned={remoteOwned && live}
                    corrLabel={corrLabel}
                    disabled={!live || (physical ? !physicalEnabled || torque !== 1 : !enabled)}
                    onSelect={() => setSelected(j.id)}
                    onCommand={(deg) => {
                      if (physical) {
                        if (physicalEnabled && torque === 1) physicalControl?.onTarget(j.ch, deg);
                      } else if (enabled) {
                        send({ op: "joint", model: MANUAL_MODEL, ch: j.ch, deg });
                      }
                    }}
                  />
                );
              })}
            </div>
          ))}
        </div>
      </div>

    </section>
  );
}
