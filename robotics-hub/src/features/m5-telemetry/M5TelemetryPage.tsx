import { WaistImu } from "./WaistImu";
import { useMemo, useRef, useState } from "react";
import { Sparkline } from "./Sparkline";
import "./M5TelemetryPage.css";
import { M5_COLORS, M5_POWER_CHS, M5_POWER_PLOT_COLORS, frameToHistory } from "./types";
import type { M5HistoryPoint } from "./types";
import type { Ver002Node } from "./ver002Types";
import { fmt, fmtMs, Metric } from "./m5Widgets";
import { jointList } from "./JointSelection";
import { RightDrivePanel, type RightBarControl } from "./RightDrivePanel";
import { RightLegTab } from "./RightLegTab";
import { legJoint, MANUAL_MODEL, barViewWindow } from "./rightLeg";
import { M5CameraPane } from "./M5CameraPane";
import { M5RecordBar } from "./M5RecordBar";
import { M5RecordLibrary } from "./M5RecordLibrary";
import { useM5Camera } from "./useM5Camera";
import { useM5Recording } from "./useM5Recording";
import { useM5TelemetryStream } from "./useM5TelemetryStream";
import { SimSync } from "./SimSync";
import { EventsLog } from "./EventsLog";

const TABS = [
  { id: "right-leg", label: "脚" },
  { id: "joint", label: "関節モニター" },
  { id: "power", label: "電源" },
  { id: "time", label: "周期" },
  { id: "topo", label: "トポロジ" },
  { id: "events", label: "イベント" },
] as const;
type TabId = typeof TABS[number]["id"];
const IDS = [11,12,13,14,15,21,22,23,24,25,19,29];
const label = (ch: number) => legJoint(ch < 5 ? "right" : "left", ch % 5).label;
const nodeLabel = (id: number, index: number) => index < 10 ? label(index) : id === 19 ? "右足裏" : "左足裏";
const text = (v: number | null | undefined) => v == null ? "—" : String(v);
const nodeStatus = (n?: Ver002Node) => ({
  ok: "応答 OK", timeout: "タイムアウト", device_error: "機器エラー",
  invalid_reply: "応答異常", unknown: "未取得",
})[n?.status ?? "unknown"];
const badge = (ok: boolean) => "m5__badge " + (ok ? "m5__badge--connected" : "m5__badge--disconnected");

export default function M5TelemetryPage() {
  const stream = useM5TelemetryStream(true);
  const physical = stream.source !== "isaac";
  const camera = useM5Camera({ recordStatus: stream.recordStatus });
  const rec = useM5Recording({ recordStatus: stream.recordStatus, send: stream.send,
    startCamera: camera.startCapture, stopCamera: camera.stopCapture });
  const replaying = rec.mode === "replay";
  const state = physical && stream.ver002Fresh ? stream.ver002 : null;
  const linked = Boolean(state?.linked && stream.wsStatus === "connected");
  const fresh = Boolean(linked && state?.streaming);
  const frame = replaying ? rec.frame : physical ? (fresh ? state?.frame ?? null : null) : stream.frame;
  const history = useMemo((): M5HistoryPoint[] => {
    if (replaying) return rec.history ?? [];
    if (!physical) return stream.history;
    if (!fresh) return [];
    // A missing sweep is a gap, not a line between two valid measurements.
    const points: M5HistoryPoint[] = [];
    for (const sample of stream.ver002History) {
      if (sample?.frame) points.push(frameToHistory(sample.frame));
      else if (points.length) {
        const p = points[points.length - 1]!;
        points.push({ ...p, t: p.t + 0.001, cmd: Array(10).fill(null), corr: Array(10).fill(null),
          raw: Array(10).fill(null), unwrap: Array(10).fill(null), volt: Array(10).fill(null),
          amp: Array(10).fill(null), watt: Array(10).fill(null),
          period_ms: NaN, loop_ms: NaN, sense_ms: NaN });
      }
    }
    return points;
  }, [physical, fresh, replaying, rec.history, stream.history, stream.ver002History]);
  const nodes = frame?.rs485_nodes ?? (replaying ? [] : fresh ? state?.nodes ?? [] : []);
  const protocol = replaying ? frame?.rs485_protocol ?? (frame?.rs485_nodes ? 19 : null) : state?.protocol;
  const timing = frame?.rs485_timing;
  const drive = frame?.rs485_drive;
  const nodeAt = (ch: number) => nodes.find(n => n.kind === "servo" && n.ch === ch);
  const manualCmd = !physical && !replaying && stream.wsStatus === "connected" &&
    Boolean(stream.status?.connected) && stream.status?.manual_model === MANUAL_MODEL;
  const [tab, setTab] = useState<TabId>("right-leg");
  const [panels, setPanels] = useState([0, 1]);
  const [plotJoint, setPlotJoint] = useState(0);
  const [plot, setPlot] = useState({ cmd: true, corr: true, volt: true, amp: true, watt: false });
  const pinEvents = useRef(true);
  const select = (ch: number, onChange: (ch: number) => void) => (
    <select value={ch} onChange={e => onChange(Number(e.target.value))}>
      {Array.from({length: 10}, (_, i) => <option key={i} value={i}>{label(i)} (ch{i})</option>)}
    </select>);
  const plots = (keys: ("cmd" | "corr" | "volt" | "amp" | "watt")[]) =>
    keys.filter(k => plot[k]).map(k => ({ key: k, color: M5_COLORS[k], values: history.map(h => h[k][plotJoint]) }));
  const plotLabels = { cmd: "指令", corr: "実測角", volt: "電圧", amp: "電流", watt: "電力" };
  const range = barViewWindow(plotJoint, physical && !replaying);
  const events = stream.events;
  const auto = physical && stream.wsStatus === "connected" ? state?.auto_record : undefined;

  const copyLabel = auto?.copy_state && ({
    copying: "コピー中", retrying: "再試行中", complete: "コピー完了", failed: "コピー失敗",
  })[auto.copy_state];

  return <div className="m5">
    <header className="m5__header">
      <div className="m5__header-title"><h1>実機テレメトリ（M5）</h1></div>
      <p>{physical ? `Ver_002 · CoreS3 USB${protocol ? " v" + protocol : ""} · SM105BL × 10` : `Isaac Sim · ${MANUAL_MODEL} · SM105BL × 10`}</p>
    </header>
    <div className="m5__status">
      <span className={badge(stream.wsStatus === "connected")}>{stream.wsStatus === "connected" ? "ブリッジ接続" : stream.wsStatus === "connecting" ? "接続中" : "未接続"}</span>
      <span className="m5__url">{stream.url}</span>
      {physical ? <>
        <span className={badge(linked)}>CoreS3 USB {linked ? state?.port : "未接続"}</span>
        <span className={badge(fresh)}>{fresh ? `RS485 ${state?.found} / 12 応答` : "RS485 未取得"}</span>
      </> : <span className={badge(Boolean(stream.status?.connected))}>Isaac Sim</span>}
      {auto && <span className={badge(auto.active)}>{auto.active ? `自動記録中 · ${auto.folder} · ${auto.frames}件` : auto.error ? "自動記録エラー" : "自動記録待機"}</span>}
      {copyLabel && <span className={auto?.copy_state === "failed" ? badge(false) : "m5__badge"}
        title="PCのDropbox同期フォルダへのコピー状況です。クラウド同期はDropboxで確認できます。">
        Dropboxフォルダへ{copyLabel}{auto?.copy_folder && ` · ${auto.copy_folder}`}
      </span>}
      {replaying && <span className="m5__badge m5__badge--replay">再生表示</span>}
      {stream.recordStatus?.recording && <span className="m5__badge m5__badge--rec">記録中</span>}
    </div>
    {replaying && frame && !frame.rs485_nodes && <p className="m5__meta">旧記録の角度・電源の定義は記録当時のものです。現行実機と直接比較しないでください。</p>}
    {auto?.error && <div className="m5__error">{auto.error}</div>}
    {auto?.copy_error && <div className="m5__error">{auto.copy_error}</div>}
    {!!auto?.dropped && <div className="m5__error">自動記録の欠落 {auto.dropped}件</div>}
    {stream.lastError && <div className="m5__error">{stream.lastError}</div>}
    {state?.error && <div className="m5__error">{state.error}</div>}
    {linked && state?.bus_state !== "ready" && <div className="m5__error">RS485 初期化異常: {state?.bus_state}</div>}
    {stream.recordStatus?.error && <div className="m5__error">{stream.recordStatus.error}</div>}
    <div className="m5__toolbar">
      <a className="m5__btn" href="?source=ver002">Ver_002 実機</a>
      <a className="m5__btn" href="?source=isaac">Isaac Sim</a>
      <button type="button" className="m5__btn" onClick={stream.reconnect}>再接続</button>
    </div>
    {!replaying && state?.sim_sync && stream.wsStatus === "connected" &&
      <SimSync sync={state.sim_sync} send={stream.sendSim} fresh={fresh} />}
    {!replaying && linked && state?.protocol === 20 && stream.wsStatus === "connected" &&
      <WaistImu key={state.session} session={state.session} link={stream} error={state.imu_error} />}
    <M5RecordBar rec={rec} camera={camera} atomOk={physical && fresh && !replaying} />
    <M5RecordLibrary open={rec.libraryOpen} onClose={() => rec.setLibraryOpen(false)}
      rows={rec.library} loading={rec.libraryLoading} error={rec.libraryError} busy={rec.busy}
      playingId={replaying ? rec.meta?.id ?? null : null} onRefresh={() => void rec.refreshLibrary()}
      onPlay={id => void rec.loadReplay(id)} onSave={(id, name, notes) => rec.saveMeta(id, name, notes)}
      onDelete={id => rec.removeRecording(id)} />
    <div className="m5__tabs" role="tablist">
      {TABS.map(t => <button key={t.id} type="button" role="tab" aria-selected={tab === t.id}
        className={"m5__tab" + (tab === t.id ? " m5__tab--on" : "")} onClick={() => setTab(t.id)}>{t.label}</button>)}
    </div>
    {replaying && drive && <div className="m5__meta">
      記録時の状態 · {({idle:"停止", holding:"保持", moving:"移動", fault:"異常停止", protective_hold:"保護姿勢保持"})[drive.mode]}
      {drive.mask ? " · " + jointList(drive.mask) : ""}
      {drive.fault !== "none" && <div>異常 {drive.fault} {drive.fault_ch != null && jointList(1 << drive.fault_ch)}</div>}
      {drive.unconfirmed > 0 && <div>トルクOFF未確認 · {jointList(drive.unconfirmed)}</div>}
    </div>}
    {tab === "right-leg" && (() => {
      const renderLeg = (control?: RightBarControl) => <RightLegTab physicalControl={control} canCmd={manualCmd} frame={frame} history={history} send={stream.send}
      physical={physical || Boolean(frame?.rs485_nodes)}
      liveFeet={!replaying && linked && state?.sim_sync?.enabled ? state.sim_sync.feet : undefined}
      comparison={!replaying && fresh && state?.sim_sync?.enabled ? state.sim_sync.comparison : undefined}
      comparisonHistory={stream.comparisonHistory.samples}
      sweepClockSec={replaying ? frame?.t ?? null : null} sweepLive={!replaying}
      cameraPane={<M5CameraPane camera={camera} replaying={replaying} replayCamera={rec.meta?.camera}
        playheadSec={replaying && rec.frame && typeof rec.meta?.camera?.video_t0_unix === "number"
          ? Math.max(0, rec.frame.t - rec.meta.camera.video_t0_unix) : rec.tNow} playing={rec.playing} />} />;
      return physical && !replaying
        ? <RightDrivePanel state={state} send={stream.sendDrive} owns={stream.ownsDrive}>{renderLeg}</RightDrivePanel>
        : renderLeg();
    })()}
    {tab === "joint" && <section className="m5__section">
      <div className="m5__panels">{panels.map((j, p) => {
        const n = nodeAt(j);
        return <article key={p} className="m5__card">
          <div className="m5__card-head"><label>関節 {select(j, ch => setPanels(old => old.map((a, i) => i === p ? ch : a)))}</label>
            {physical && <span className={badge(n?.status === "ok")}>ID {IDS[j]} · {nodeStatus(n)}</span>}
          </div>
          <div className="m5__metrics">
            <Metric title="実測角" color={M5_COLORS.corr} text={fmt(frame?.corr[j], "°")} />
            <Metric title="指令" color={M5_COLORS.cmd} text={fmt(frame?.cmd[j], "°")} />
            <Metric title="電圧" color={M5_COLORS.volt} text={fmt(frame?.volt[j], "V")} />
            <Metric title="電流" color={M5_COLORS.amp} text={fmt(frame?.amp[j], "A")} />
            <Metric title="電力（算出）" color={M5_COLORS.watt} text={fmt(frame?.watt[j], "W")} />
            {physical && <>
              <Metric title="最終目標" color={M5_COLORS.cmd}
                text={fmt(drive?.targets[j] != null ? (drive.targets[j]! - 2048) * 360 / 4096 : null, "°")} />
              {timing && <Metric title="取得から送信準備まで" color={M5_COLORS.period} text={fmt(timing.age_ms[j],"ms")} />}
              <Metric title="位置カウント" color="#8b9bb0" text={text(n?.raw)} />
              <Metric title="目標カウント" color="#8b9bb0" text={text(n?.goal_raw)} />
              <Metric title="温度" color="#8b9bb0" text={fmt(n?.temp_c, "°C")} />
              <Metric title="速度（Raw）" color="#8b9bb0" text={text(n?.speed_raw)} />
              <Metric title="負荷（Raw）" color="#8b9bb0" text={text(n?.load_raw)} />
              <Metric title="トルク状態（Raw）" color="#8b9bb0" text={text(n?.torque)} />
              <Metric title="動作状態（Raw）" color="#8b9bb0" text={text(n?.moving)} />
              <Metric title="機器エラー / 状態" color="#8b9bb0" text={text(n?.error) + " / " + text(n?.servo_status)} />
            </>}
          </div>
        </article>;
      })}</div>
      <div className="m5__plot-bar"><label>グラフ関節 {select(plotJoint, setPlotJoint)}</label>
        {(Object.keys(plot) as (keyof typeof plot)[]).map(k =>
          <label key={k} style={{color:M5_COLORS[k]}}><input type="checkbox" checked={plot[k]}
            onChange={() => setPlot(o => ({...o,[k]:!o[k]}))}/>{plotLabels[k]}</label>)}
      </div>
      <Sparkline breakOnMissing series={plots(["cmd","corr"])} yMin={range.min} yMax={range.max} />
      <Sparkline breakOnMissing series={plots(["volt","amp","watt"])} autoScale height={100} />
    </section>}
    {tab === "power" && <section className="m5__section">
      {physical && <p className="m5__meta">SM105BL報告値。電力は電圧×報告電流から算出した値です。</p>}
      <div className="m5__panels">{Array.from({length:M5_POWER_CHS}, (_, i) => <article key={i} className="m5__card">
        <h2>{label(i)} {physical ? `(ID ${IDS[i]})` : ""}</h2>
        <Metric title="電圧" color={M5_COLORS.volt} text={fmt(frame?.volt[i],"V")} large />
        <Metric title="電流" color={M5_COLORS.amp} text={fmt(frame?.amp[i],"A")} large />
        <Metric title="電力（算出）" color={M5_COLORS.watt} text={fmt(frame?.watt[i],"W")} large />
      </article>)}</div>
      {(["watt","volt","amp"] as const).map(k => <div key={k}><h3>{k === "watt" ? "電力 [W]" : k === "volt" ? "電圧 [V]" : "電流 [A]"}</h3>
        <Sparkline breakOnMissing autoScale series={Array.from({length:10},(_,i)=>({key:k+i,color:M5_POWER_PLOT_COLORS[i]!,values:history.map(h=>h[k][i])}))}/></div>)}
    </section>}
    {tab === "time" && <section className="m5__section">
      <div className="m5__time-row">
        <Metric title={physical ? "RS485スイープ周期" : "周期"} color={M5_COLORS.period} text={fmtMs(physical && !replaying ? state?.period_us ?? undefined : frame?.period_us)} />
        <Metric title={physical ? "RS485読取時間" : "ループ"} color={M5_COLORS.loop} text={fmtMs(frame?.loop_us)} />
        {timing && <>
          <Metric title="制御周期" color={M5_COLORS.period} text={fmt(timing.control_ms || null,"ms")} />
          <Metric title="最大制御周期" color={M5_COLORS.period} text={fmt(timing.peak_control_ms || null,"ms")} />
          <Metric title="RS485通信失敗累計" color={M5_COLORS.loop} text={text(timing.bus_failures)} />
          <Metric title="最大通信時間" color={M5_COLORS.loop} text={fmtMs(timing.peak_transaction_us)} />
          <Metric title="直近のOFF確認時間" color={M5_COLORS.sense} text={fmt(timing.stop_ms,"ms")} />
        </>}
        {physical && !replaying ? <>
          <Metric title="USB PING RTT" color={M5_COLORS.sense} text={fmt(linked ? state?.rtt_ms : null,"ms")} />
          <Metric title="受信欠落 / 重複・逆順" color={M5_COLORS.period} text={state ? `${state.rx_gaps} / ${state.duplicates}` : "—"} />
          <Metric title="USB送信落ち" color={M5_COLORS.period} text={text(state?.tx_drops)} />
          <Metric title="CRC / ヘッダー / 内容異常" color={M5_COLORS.period} text={state ? `${state.crc_errors} / ${state.header_errors} / ${state.invalid_payloads}` : "—"} />
          <Metric title="サンプル受信から" color={M5_COLORS.period} text={fmt(fresh ? state?.age_ms : null,"ms")} />
        </> : <Metric title="センサ" color={M5_COLORS.sense} text={fmtMs(frame?.sense_us)} />}
      </div>
      <Sparkline breakOnMissing autoScale series={[
        {key:"period",color:M5_COLORS.period,values:history.map(h=>h.period_ms)},
        {key:"loop",color:M5_COLORS.loop,values:history.map(h=>h.loop_ms)},
        ...(!physical ? [{key:"sense",color:M5_COLORS.sense,values:history.map(h=>h.sense_ms)}] : [])
      ]}/>
    </section>}
    {tab === "topo" && <section className="m5__section">
      {physical ? <>
        <div className="m5__card"><h2>CoreS3 → PORT.B → 絶縁RS485 → 共通バス</h2>
          <p className="m5__meta">115200 bps · {fresh ? state?.found : "—"} / 12 応答 · 左右足裏は各4点の足圧を取得</p></div>
        <div className="m5__panels">{IDS.map((id,i) => {
          const n = nodes.find(x => x.id === id);
          return <article className="m5__card" key={id}><h2>{nodeLabel(id,i)} · ID {id}</h2>
            <span className={badge(n?.status === "ok")}>{nodeStatus(n)}</span>
            <p className="m5__meta">{i < 10 ? `SM105BL · ch${i}` : "ATOM S3 Lite · DF9-40"} · エラー {text(n?.error)}</p></article>;
        })}</div>
      </> : <p className="m5__meta">Isaac Simでは実機RS485トポロジを取得しません。</p>}
    </section>}
    {tab === "events" && <section className="m5__section">
      <EventsLog className="m5__events" lines={events} headSeq={stream.eventHeadSeq}
        tailSeq={stream.eventTailSeq} pinBottom={pinEvents}/>
      <p className="m5__meta">本記録は <code>link/data/recordings</code> に保存します。</p>
    </section>}
  </div>;
}
