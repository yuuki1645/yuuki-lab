import { FeedbackDiagnostic, FaultEvidenceDiagnostic } from "./FeedbackDiagnostic";
import { commandDeg, holdDeg, feedbackDeg } from "./ver002Limits";
import { canSelect, selectedChannels, servoId, single, takeTargets } from "./jointControlRules";
import { JointSelection, jointList } from "./JointSelection";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { faultMessage, holdProblem } from "./driveLimits";
import type { DriveCommand, DriveReply, Ver002State } from "./ver002Types";

export type RightBarControl = {mask: number; targets: Array<number|null>; onTarget: (ch:number,deg:number)=>void};
type Props = {
  state: Ver002State | null;
  send: (command: DriveCommand, reply?: (result: DriveReply) => void) => void;
  owns: (owner: string | null) => boolean;
  children: (control?: RightBarControl) => ReactNode;
};
const labels = { idle: "停止", holding: "現在位置保持", moving: "低速移動中", fault: "異常停止", protective_hold: "保護姿勢保持" };
const touchDevice = () => navigator.maxTouchPoints > 0;
const foreground = () => !document.hidden && (touchDevice() || document.hasFocus());

export function RightDrivePanel({ state, send, owns, children }: Props) {
  const count = 10;
  const [mask, setMask] = useState(0);
  const title = "関節動作確認";
  const [optimistic, setOptimistic] = useState<Array<number|null>>(Array(10).fill(null));
  const queue = useRef(new Map<number,number>());
  const [enabledSeen, setEnabledSeen] = useState(Boolean(state?.control_enabled));
  const [requesting, setRequesting] = useState(false);
  const [error, setError] = useState("");
  const intent = useRef(false);
  const latest = useRef<{state: Ver002State | null; at: number}>({state:null,at:0});
  const session = useRef<string | null>(null);
  const awaiting = useRef<{previous: number | null; deadline: number; command: DriveCommand} | null>(null);
  const clearTargets = useCallback(() => {
    queue.current.clear();
    setOptimistic(Array(10).fill(null));
  }, []);
  const sendAction = useCallback((cmd: DriveCommand) => {
    setError(""); setRequesting(true);
    const wait = {previous: latest.current.state?.drive?.request_id ?? null, deadline: performance.now()+2000, command:cmd};
    awaiting.current = wait;
    send(cmd, result => {
      if (!result.ok && awaiting.current === wait) {
        // A lost target response is ambiguous. Wait for the firmware result
        // instead of assuming it was not applied; expiry stops the session.
        if ((cmd.op === "target" || cmd.op === "targets") && result.error?.includes("指令応答なし")) return;
        awaiting.current = null;
        setRequesting(false);
        setError(result.error ?? "操作失敗");
        // A preflight refusal has not queued a write. Keep a stationary hold.
        if (result.rejected && latest.current.state?.drive?.mode === "holding") {
          clearTargets();
          return;
        }
        if (cmd.op !== "stop" && intent.current) {
          intent.current = false; clearTargets(); send({op:latest.current.state?.protective_hold?"hold":"stop", reason:"UI_REJECTED"});
        }
      }
    });
  }, [send, clearTargets]);
  useEffect(() => {
    const prior = latest.current.state;
    if (prior?.session !== state?.session || prior?.protocol !== state?.protocol ||
        prior?.control_enabled !== state?.control_enabled) {
      setMask(0);
      clearTargets();
    }
    latest.current = {state, at: performance.now()};
    if (state?.control_enabled) setEnabledSeen(true);
    if (awaiting.current && (!state?.linked ||
        (state.drive && !state.control_pending && (state.drive.request_id !== awaiting.current.previous ||
          state.drive.mode === "fault")))) {
      awaiting.current = null;
      setRequesting(false);
    }
    // Keep the dragged endpoint visible until the matching firmware target
    // arrives. Do not confuse it with intermediate servo position commands.
    const targetRaw=state?.drive?.targets;
    if (targetRaw) setOptimistic(old => {
      const next=old.map((deg,ch)=>deg!=null && !queue.current.has(ch) &&
        targetRaw[ch]!=null && Math.abs((targetRaw[ch]!-2048)*360/4096-deg)<0.13 ? null : deg);
      return next.every((v,i)=>v===old[i])?old:next;
    });
    if ((state?.hold_latched || state?.drive?.mode==="protective_hold") &&
        awaiting.current?.command.op!=="resume") {
      if (intent.current || queue.current.size) { intent.current=false; clearTargets(); }
      awaiting.current=null; setRequesting(false);
    }
    if (intent.current && (!state?.linked || !state.streaming || !state.control_enabled ||
        state.session !== session.current || state.drive?.mode === "fault")) {
      intent.current = false; clearTargets();
      // On a fault, let the CoreS3 retain the reason; STOP is also the explicit reset.
      if (state?.drive?.mode !== "fault") send({op:prior?.protective_hold || state?.protective_hold?"hold":"stop", reason:"UI_LINK_LOST"});
    }
  }, [state, send, clearTargets]);
  useEffect(() => {
    const stopIfOwned = (reason:string, value_ms?:number) => {
      if (intent.current) {
        intent.current = false; clearTargets();
        send({op:latest.current.state?.protective_hold?"hold":"stop", reason, value_ms});
      }
    };
    let tickAt=performance.now();
    let lastRtt:number|undefined;
    const timer = window.setInterval(() => {
      const tickNow=performance.now();
      const late=Math.max(0,tickNow-tickAt-180);
      tickAt=tickNow;
      if (awaiting.current && performance.now() >= awaiting.current.deadline) {
        awaiting.current = null;
        setRequesting(false);
        setError("CoreS3の処理結果未確認 — 停止を試行します");
        stopIfOwned("UI_TIMEOUT");
      }
      if (!intent.current) return;
      const sample = latest.current;
      const elapsed = performance.now()-sample.at;
      if (!foreground()) return stopIfOwned("BACKGROUND");
      if (!sample.state?.streaming) return stopIfOwned("UI_LINK_LOST");
      if (elapsed > (sample.state?.protective_hold?900:650)) return stopIfOwned("UI_STATE_STALE", elapsed);
      if ((sample.state.age_ms ?? Infinity) >= 1000)
        return stopIfOwned("UI_FEEDBACK_STALE", sample.state.age_ms ?? undefined);
      // A target doubles as a lease renewal; only one volatile write per tick.
      // Polling may temporarily be non-writable while a POST is in flight.
      const current = sample.state;
      if (!awaiting.current && !current.control_pending && current.drive &&
          (current.drive.mode==="holding" || current.drive.mode==="moving") &&
          owns(current.control_owner)) {
        const next = takeTargets(queue.current, current.drive.mask, current.protocol);
        if (next) {
          sendAction(next);
          return;
        }
      }
      const sentAt=performance.now();
      send({op:"lease",timer_late_ms:late,rtt_ms:lastRtt}, result => {
        lastRtt=performance.now()-sentAt;
        if (!result.ok && intent.current && !result.error?.includes("指令応答なし") &&
            (!latest.current.state?.protective_hold || result.error?.includes("保持") || result.error?.includes("失効"))) {
          stopIfOwned("UI_LEASE_FAILED");
          setError(result.error ?? "操作リース切れ");
        }
      });
    }, 180);
    const onPage = () => stopIfOwned("PAGE_HIDE");
    const onHide = () => { if (document.hidden) stopIfOwned("HIDDEN"); };
    const onBlur = () => { if (!touchDevice()) stopIfOwned("BLUR"); };
    window.addEventListener("blur", onBlur);
    window.addEventListener("pagehide", onPage);
    document.addEventListener("visibilitychange", onHide);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("pagehide", onPage);
      document.removeEventListener("visibilitychange", onHide);
      stopIfOwned("UNMOUNT");
    };
  }, [send, owns, sendAction, clearTargets]);

  if (!state?.control_enabled || state.protocol !== 20) return <>
    {enabledSeen && !state ? <section className="m5__error" role="alert">駆動状態未確認 — 通信が回復するまでサーボ電源を遮断してください。</section> : null}
    {state?.protocol === 20 && <p className="m5__meta">監視専用 · 関節操作は無効です。</p>}
    {children()}
  </>;
  const drive = state.drive;
  const mine = owns(state.control_owner);
  const busy = state.control_pending || requesting;
  const selected = state.nodes.filter(n => n.kind === "servo" && n.ch < count && (mask & (1<<n.ch)));
  const blocked = selected.map(holdProblem).filter(Boolean);
  const locked = Boolean(state.control_owner || busy || drive?.mode !== "idle" || drive.unconfirmed);
  const canArm = Boolean(canSelect(state, mask) && state.streaming && (state.age_ms ?? Infinity) < 1000 && !busy &&
    !state.control_owner && drive?.mode === "idle" && !drive.unconfirmed &&
    !blocked.length && selected.length === selectedChannels(mask).length);
  const activeMask = !state.hold_latched && mine && intent.current && state.linked && session.current === state.session && state.streaming && (state.age_ms ?? Infinity) < 1000 &&
    (drive?.mode === "holding" || drive?.mode === "moving") ? drive.mask : 0;
  const canMove = Boolean(activeMask && !busy && !state.hold_latched);
  const canResume=Boolean(state.protective_hold && drive?.mode==="protective_hold" && state.resume_ready &&
    !busy && (!state.control_owner || mine));
  const resume=()=>{
    if (!canResume || !foreground() || awaiting.current) return;
    clearTargets(); intent.current=true; session.current=state.session; sendAction({op:"resume"});
  };
  const targets=Array.from({length:count},(_,ch)=>optimistic[ch] ??
    (drive?.targets[ch]!=null ? (drive.targets[ch]!-2048)*360/4096 : null));
  const onTarget = (ch:number,deg:number) => {
    if (!intent.current || !(activeMask & (1<<ch)) || !foreground()) return;
    queue.current.set(ch,deg);
    setOptimistic(old=>old.map((value,i)=>i===ch?deg:value));
  };
  const stop = () => {
    intent.current = false;
    clearTargets();
    sendAction({op:"stop", reason:"USER_STOP"});
  };
  const arm = () => {
    if (!canArm || !foreground() || intent.current || awaiting.current) return;
    intent.current = true;
    session.current = state.session;
    sendAction({op:"arm",mask});
  };
  return <><section className="m5__card m5-right-test" aria-label={title}>
    <div className="m5__card-head">
      <h2>{title}</h2>
      <strong role="status">{drive ? labels[drive.mode] : "状態未確認"}{drive?.mask ? " · ID " + selectedChannels(drive.mask).map(servoId).join(", ") : ""}{busy ? " · 応答待ち" : ""}</strong>
    </div>
    <p className="m5__meta">機体を確実に支持し、駆動部に触れず、サーボ電源を直ちに遮断できる状態で操作してください。選択した軸だけを保持します。</p>
    <JointSelection mask={locked && drive?.mask ? drive.mask : mask}
      nodes={state.nodes} locked={locked}
      change={next => { setMask(next); clearTargets(); }} />
    {!state.control_owner && blocked.length>0 && <p className="m5__meta" role="status">
      駆動不可 · {blocked.join("、")}
    </p>}
    <div className="m5__toolbar">
      {state.protective_hold && (state.hold_latched || drive?.mode==="protective_hold") &&
        <button type="button" className="m5__btn" disabled={!canResume} onClick={resume}>操作再開（姿勢保持のまま）</button>}
      <button type="button" className="m5__btn" disabled={!canArm} onClick={arm}>トルクON（現在位置保持）</button>
      <button type="button" className="m5__btn" disabled={!canMove} onClick={()=>{clearTargets();sendAction({op:"zero"});}}>ゆっくり 0° へ</button>
      <button type="button" className="m5__btn" disabled={!canMove || !single(activeMask)} onClick={()=>{clearTargets();sendAction({op:"minus"});}}>−約2°</button>
      <button type="button" className="m5__btn" disabled={!canMove || !single(activeMask)} onClick={()=>{clearTargets();sendAction({op:"plus"});}}>＋約2°</button>
      <button type="button" className="m5__btn m5-right-test__stop" onClick={stop}>停止・トルクOFF{drive?.mode==="fault"&&!drive.unconfirmed?" / 異常解除":""}</button>
    </div>
    <p className="m5__meta">トルクON後、選択した関節の指令バーを左右に相対ドラッグ（10pxで1°、タップでは動かない・移動中も更新可）。最大約6°/s · トルク制限設定25% · 指令バーは最終目標、グラフは実際の中間指令。通信断・画面離脱時は {state.protective_hold?"保護姿勢保持":"停止"} を試みます。</p>
    <details className="m5__meta">
      <summary>角度制限（左右共通）</summary>
      <table className="m5-limit-table">
        <thead><tr><th>関節</th><th>指令</th><th>保持</th><th>実測監視</th></tr></thead>
        <tbody>{["股ロール", "股ピッチ", "ひざ", "かかとピッチ", "かかとロール"].map((name, i) =>
          <tr key={name}><td>{name}</td>{[commandDeg, holdDeg, feedbackDeg].map((limits, j) =>
            <td key={j}>{limits[i]!.join("〜")}°</td>)}</tr>)}</tbody>
      </table>
      <p>指令バーの赤線は指令範囲外、実測・ズレの赤線は実測監視範囲外です。指令範囲外の保持からは明示操作で内向きに復帰します。</p>
    </details>
    {state.protective_hold && (state.hold_latched || drive?.mode==="protective_hold") &&
      <div className="m5__error" role="status">{drive?.mode==="protective_hold"?"保護姿勢保持中 — 移動指令は禁止。":"保護姿勢保持を要求中（機体応答未確認）"}{(state.hold_age_ms??0)>=30000?" 長時間保持中。実機を確認してください。":""} 通信復旧後、操作再開を押してください。</div>}
    {state.protective_hold && !state.hold_latched && ((state.owner_age_ms??0)>=500 || (state.age_ms??0)>=750) &&
      <p className="m5__meta" role="status">通信遅延 · 操作権 {Math.round(state.owner_age_ms??0)}ms · 実測 {Math.round(state.age_ms??0)}ms</p>}
    {drive?.fault && drive.fault!=="none" && <div className="m5__error" role="alert">
      {drive.fault_ch!=null ? jointList(1 << drive.fault_ch) + " · " : ""}
      {drive.fault === "feedback" && state.feedback_fault && state.feedback_fault.channel === drive.fault_ch
        ? <FeedbackDiagnostic data={state.feedback_fault} /> : faultMessage(drive)}
      {state.fault_evidence && state.fault_evidence.fault===drive.fault &&
        state.fault_evidence.channel===drive.fault_ch &&
        <FaultEvidenceDiagnostic data={state.fault_evidence} existingFeedback={drive.fault==="feedback" && state.feedback_fault?.channel===drive.fault_ch} />}
    </div>}
    {drive?.unconfirmed ? <div className="m5__error" role="alert">トルクOFF未確認 — 電源を遮断してください。{jointList(drive.unconfirmed)}</div> : null}
    {!state.streaming && <div className="m5__error">駆動状態未確認 — 電源遮断手段を使用してください。</div>}
    {error && <div className="m5__error">{error}</div>}
    {(mine || drive?.mode==="moving" || drive?.mode==="holding" || drive?.mode==="protective_hold" || state.hold_latched || (drive?.unconfirmed??0)>0) &&
      <button type="button" className="m5__btn m5-right-test__stop m5-right-test__stop-dock"
        aria-label="常時表示の停止・トルクOFF" onClick={stop}>停止・トルクOFF</button>}
  </section>{children({mask:activeMask,targets,onTarget})}</>;
}
