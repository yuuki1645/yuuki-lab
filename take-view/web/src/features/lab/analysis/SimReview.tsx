import { useEffect, useState } from "react";
import { labApi } from "../api";
import type { LabAnalysis, LabWindow, SimSummary } from "../types";
import { jointLabel } from "./jointLabels";
import { formatOffset, type View } from "./plotMath";
import { TimePlot } from "./TimePlot";
import type { PlotLine } from "./panels";

type Props = {
  day: string; takeId: string; analysis: LabAnalysis; sim: SimSummary;
  joint: number; focusJoint: (j: number) => void;
  view: View; duration: number; hoverT: number | null; cursorT: number | null;
  onHover: (t: number | null) => void; onPick: (t: number) => void;
  onView: (v: View) => void; onReset: () => void;
};

const alerts: Record<string, string> = {
  fallen: "転倒判定", disconnected: "通信切断", off: "同期OFF", no_sample: "送信保留",
  stale: "同期切れ", waiting: "再生待ち", rejected: "接続拒否",
};
const modes: Record<string, string> = {
  preview: "実測姿勢再現", follow: "目標角追従", align: "実測から初期化",
  reset: "直立リセット", waiting: "待機", standby: "待機", unknown: "不明",
};
const tabs = ["関節角", "足裏荷重", "負荷", "腰・重心", "同期品質"];
const sources = ["重ね合わせ", "実機", "Sim"];
const fmt = (v: number | null, digits = 1) => v == null ? "—" : v.toFixed(digits);
const line = (key: string, label: string, color: string, dashed = false): PlotLine =>
  ({ key, label, color, dash: dashed ? [6, 3] : undefined });
const blue = "#64b5ff", green = "#48dfac", yellow = "#ffca68";

export function SimReview({ day, takeId, analysis, sim, joint, focusJoint, ...shared }: Props) {
  const [tab, setTab] = useState(0);
  const [source, setSource] = useState(0);
  const [hidden, setHidden] = useState(new Set<string>());
  const [data, setData] = useState<LabWindow | null>(null);
  const [failed, setFailed] = useState(false);
  const { from, to } = shared.view;
  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setFailed(false);
    if (!sim.samples) return;
    const timer = setTimeout(() => {
      labApi.simWindow(day, takeId, joint, from, to, controller.signal)
        .then(result => { if (!controller.signal.aborted) setData(result); })
        .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    }, 100);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [day, takeId, joint, from, to, sim.samples]);
  const key = "j" + joint + ".";
  const mean = sim.joints[joint].mean_abs;
  const pair = (real: string, virtual: string, label = "") => [
    ...(source === 2 ? [] : [line(real, "実機" + label, green)]),
    ...(source === 1 ? [] : [line(virtual, "Sim" + label, blue, true)]),
  ];
  const charts: [string, string, PlotLine[]][] = [];
  if (tab === 0) {
    charts.push(["実測角", "°", pair(key+"actual", key+"sim")],
      ["目標角", "°", pair(key+"goal", key+"sim_goal")]);
    if (!source) charts.push(["角度差", "°", [line(key+"diff", "実機 − Sim", yellow)]]);
  } else if (tab === 1) {
    for (const [id, name] of [["left", "左足"], ["right", "右足"], ["total", "両足合計"], ["left_pct", "左足の荷重比"]])
      charts.push([name, id === "left_pct" ? "%" : "kg相当", pair(id, "sim_"+id)]);
    if (!source) charts.push(["合計荷重差", "kg相当", [line("total_diff", "実機 − Sim", yellow)]]);
  } else if (tab === 2) {
    if (source !== 2) charts.push(["実機 電流", "A", [line(key+"amp", "サーボ電流", green)]]);
    if (source !== 1) charts.push(["Sim トルク", "N·m", [line(key+"torque", "駆動トルク", blue)]]);
  } else if (tab === 3) {
    charts.push(["Sim 高さ", "m", [line("base_z", "腰", blue), line("com_z", "重心 Z", yellow)]],
      ["Sim 重心の水平位置", "m", [line("com_x", "X", blue), line("com_y", "Y", green)]]);
  } else {
    charts.push(["時間差と通信遅延", "ms", [line("lag_ms", "対応時間差", yellow), line("rtt_ms", "往復時間", blue)]],
      ["物理時間の進み", "倍", [line("rtf", "RTF", green)]]);
  }
  const markers = sim.alerts.map(a => ({ t: a.t, kind: a.kind === "fallen" ? "error" as const : "warn" as const }));
  const choose = (names: string[], value: number, change: (i: number) => void) =>
    <div className="lab-seg">{names.map((name, i) =>
      <button key={name} aria-pressed={i === value} className={i === value ? "is-on" : ""}
        onClick={() => { change(i); setHidden(new Set()); }}>{name}</button>)}</div>;
  return <section className="card lab-sim">
    <header className="lab-sim-row">
      <h3 className="lab-section-title">実機・Isaac Sim 比較</h3>
      <span className="lab-muted lab-small">実験全体　Sim {sim.samples.toLocaleString()} 件</span>
      <button className="btn btn-sm" onClick={shared.onReset}>全区間に戻す</button>
    </header>
    <dl className="lab-sim-kpis">
      <div><dt>時刻対応率</dt><dd>{sim.match_rate == null ? "—" : fmt(100*sim.match_rate, 2)+"%"}</dd></div>
      <div><dt>対応 / 未対応</dt><dd>{sim.matched} / {sim.samples - sim.matched}</dd></div>
      <div><dt>平均時間差</dt><dd>{fmt(sim.sync.lag_ms.mean)} ms</dd></div>
      <div><dt>平均 RTT</dt><dd>{fmt(sim.sync.rtt_ms.mean)} ms</dd></div>
      <div><dt>平均 RTF</dt><dd>{fmt(sim.sync.rtf.mean, 2)}</dd></div>
    </dl>
    {!!sim.alerts.length && <div className="lab-sim-alerts" aria-label="Sim イベント">
      {sim.alerts.map((a,i) => <button key={i} className={"btn btn-sm "+(a.kind === "fallen" ? "lab-cell-crit" : "lab-cell-warn")}
        onClick={() => { shared.onView({from:a.t-3,to:a.t+3}); shared.onPick(a.t); }}>
        {formatOffset(a.t, .1)}　{alerts[a.kind] ?? a.kind}</button>)}
    </div>}
    {!!sim.transitions.length && <details className="lab-small">
      <summary>Sim 側のモード履歴（{sim.transitions.length} 件）</summary>
      <div className="lab-sim-alerts">{sim.transitions.map((a,i) =>
        <button key={i} className="btn btn-sm" onClick={() => {
          shared.onView({from:a.t-3,to:a.t+3}); shared.onPick(a.t);
        }}>{formatOffset(a.t, .1)}　{modes[a.mode]}</button>)}</div>
    </details>}
    {!sim.samples ? <p>同期イベントのみ記録されています。</p> : <>
      <div className="lab-sim-row">
        {choose(tabs, tab, setTab)}
        {tab < 3 && choose(sources, source, setSource)}
        {(tab === 0 || tab === 2) && <select aria-label="比較する関節" className="btn btn-sm" value={joint}
          onChange={e => focusJoint(Number(e.target.value))}>{sim.joints.map((j,i) =>
          <option key={j.id} value={i}>{jointLabel(i, analysis.joint_names, analysis.joint_ids)}</option>)}</select>}
      </div>
      <p className="lab-muted lab-small">実機は時刻が対応した値のみ。実測姿勢再現 {sim.modes.preview ?? 0} 件は物理評価外。
        {sim.follow ? <>目標角追従の対応 {sim.follow} 件
          {tab === 0 && <> · 選択関節の平均絶対誤差 {fmt(mean, 2)}°</>}</> : "目標角追従の評価対象なし。"}
      </p>
      {failed ? <p role="alert">Sim データを取得できませんでした。</p> :
        charts.map(([title, unit, lines], i) => <TimePlot {...shared} key={title}
          title={title} unit={unit} lines={lines} digits={unit === "m" ? 3 : 2} height={138}
          data={data} hidden={hidden} loading={!data} bands={[]} markers={markers}
          showAxis={i === charts.length-1} onToggleLine={k => setHidden(prev => {
            const next = new Set(prev);
            if (next.has(k)) next.delete(k); else next.add(k);
            return next;
          })} />)}
    </>}
  </section>;
}
