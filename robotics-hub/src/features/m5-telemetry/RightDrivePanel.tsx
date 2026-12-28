import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { jointAngleWindow, legJoint } from "./rightLeg";
import type { DriveCommand, DriveReply, Ver002State } from "./ver002Types";

export type RightBarControl = {mask: number; targets: Array<number|null>; onTarget: (ch:number,deg:number)=>void};
type Props = {
  state: Ver002State | null;
  send: (command: DriveCommand, reply?: (result: DriveReply) => void) => void;
  owns: (owner: string | null) => boolean;
  children: (control?: RightBarControl) => ReactNode;
};
const reasons: Record<string, string> = {
  none: "", lease: "操作リース切れ", feedback: "応答・電流・温度・電圧・トルク異常",
  range: "設計可動範囲外", not_stationary: "静止未確認", register: "設定・書込応答異常",
  following: "指令追従異常", rejected: "指令拒否", timeout: "目標到達タイムアウト",
};
const labels = { idle: "停止", holding: "現在位置保持", moving: "低速移動中", fault: "異常停止" };
const touchDevice = () => navigator.maxTouchPoints > 0;
const foreground = () => !document.hidden && (touchDevice() || document.hasFocus());
const local = () => ["localhost", "127.0.0.1"].includes(window.location.hostname) && window.location.port === "5173";

export function RightDrivePanel({ state, send, owns, children }: Props) {
  const [mask, setMask] = useState(1);
  const [confirmed, setConfirmed] = useState(false);
  const [pin, setPin] = useState("");
  const [optimistic, setOptimistic] = useState<Array<number|null>>([null,null,null,null,null]);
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
    setOptimistic([null,null,null,null,null]);
  }, []);
  const sendAction = useCallback((cmd: DriveCommand) => {
    setError(""); setRequesting(true);
    const wait = {previous: latest.current.state?.drive?.request_id ?? null, deadline: performance.now()+2000, command:cmd};
    awaiting.current = wait;
    send(cmd, result => {
      if (!result.ok && awaiting.current === wait) {
        // A lost target response is ambiguous. Wait for the firmware result
        // instead of assuming it was not applied; expiry stops the session.
        if (cmd.op === "target" && result.error?.includes("指令応答なし")) return;
        awaiting.current = null;
        setRequesting(false);
        setError(result.error ?? "操作失敗");
        if (cmd.op !== "stop" && intent.current) {
          intent.current = false; clearTargets(); send({op:"stop"});
        }
      }
    });
  }, [send, clearTargets]);
  useEffect(() => {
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
    if (intent.current && (!state?.linked || !state.streaming ||
        state.session !== session.current || state.drive?.mode === "fault")) {
      intent.current = false; clearTargets();
      // On a fault, let the CoreS3 retain the reason; STOP is also the explicit reset.
      if (state?.drive?.mode !== "fault") send({op:"stop"});
    }
  }, [state, send, clearTargets]);
  useEffect(() => {
    const stopIfOwned = () => {
      if (intent.current) {
        intent.current = false; clearTargets();
        send({op:"stop"});
      }
    };
    const timer = window.setInterval(() => {
      if (awaiting.current && performance.now() >= awaiting.current.deadline) {
        awaiting.current = null;
        setRequesting(false);
        setError("CoreS3の処理結果未確認 — 停止を試行します");
        stopIfOwned();
      }
      if (!intent.current) return;
      const sample = latest.current;
      if (!foreground() || !sample.state?.streaming ||
          performance.now()-sample.at > 650 || (sample.state.age_ms ?? Infinity) >= 1000) {
        stopIfOwned(); return;
      }
      // A target doubles as a lease renewal; only one volatile write per tick.
      // Polling may temporarily be non-writable while a POST is in flight.
      const current = sample.state;
      if (!awaiting.current && !current.control_pending && current.drive &&
          (current.drive.mode==="holding" || current.drive.mode==="moving") &&
          owns(current.control_owner)) {
        const next=queue.current.entries().next();
        if (!next.done) {
          const [ch,deg]=next.value;
          queue.current.delete(ch);
          if (current.drive.mask & (1<<ch)) {
            sendAction({op:"target",ch,deg});
            return;
          }
        }
      }
      send({op:"lease"}, result => {
        if (!result.ok && intent.current && !result.error?.includes("指令応答なし")) {
          stopIfOwned();
          setError(result.error ?? "操作リース切れ");
        }
      });
    }, 180);
    const onHide = () => { if (document.hidden) stopIfOwned(); };
    const onBlur = () => { if (!touchDevice()) stopIfOwned(); };
    window.addEventListener("blur", onBlur);
    window.addEventListener("pagehide", stopIfOwned);
    document.addEventListener("visibilitychange", onHide);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("pagehide", stopIfOwned);
      document.removeEventListener("visibilitychange", onHide);
      stopIfOwned();
    };
  }, [send, owns, sendAction, clearTargets]);

  const isLocal=local();
  const permittedOrigin=isLocal || Boolean(state?.control_lan_origin && window.location.origin===state.control_lan_origin);
  if (!permittedOrigin || !state?.control_enabled) return <>
    {enabledSeen && !state ? <section className="m5__error" role="alert">右脚の駆動状態未確認 — 通信が回復するまでサーボ電源を遮断してください。</section> : null}
    {state?.control_enabled && !permittedOrigin && <p className="m5__meta">LANは監視専用です。iPad操作を許可するにはサブPCで VER002_LAN_CONTROL_ORIGIN を設定してください。</p>}
    {children()}
  </>;
  const drive = state.drive;
  const mine = owns(state.control_owner);
  const busy = state.control_pending || requesting;
  const selected = state.nodes.filter(n => n.kind === "servo" && n.ch < 5 && (mask & (1<<n.ch)));
  const blocked = selected.filter(n => {
    const w = jointAngleWindow(n.ch);
    return n.status !== "ok" || n.delta_deg == null || n.delta_deg < w.min - 0.00003 ||
      n.delta_deg > w.max + 0.00003 || n.torque !== 0 || n.moving !== 0 ||
      n.servo_status !== 0 || n.volt == null || n.volt < 10 || n.volt > 13 ||
      n.temp_c == null || n.temp_c > 55 || n.current_raw == null || n.current_raw > 230;
  });
  const canArm = Boolean(state.streaming && (state.age_ms ?? Infinity) < 1000 && !busy &&
    !state.control_owner && drive?.mode === "idle" && !drive.unconfirmed &&
    confirmed && (isLocal || pin.length===8) && !blocked.length && selected.length === (mask === 31 ? 5 : 1));
  const activeMask = mine && intent.current && state.streaming && (state.age_ms ?? Infinity) < 1000 &&
    (drive?.mode === "holding" || drive?.mode === "moving") ? drive.mask : 0;
  const canMove = Boolean(activeMask && !busy);
  const targets=Array.from({length:5},(_,ch)=>optimistic[ch] ??
    (drive?.targets[ch]!=null ? (drive.targets[ch]!-2048)*360/4096 : null));
  const onTarget = (ch:number,deg:number) => {
    if (!intent.current || !(activeMask & (1<<ch)) || !foreground()) return;
    queue.current.set(ch,deg);
    setOptimistic(old=>old.map((value,i)=>i===ch?deg:value));
  };
  const stop = () => {
    intent.current = false;
    setConfirmed(false); clearTargets();
    sendAction({op:"stop",pin});
  };
  const arm = () => {
    if (!canArm || !foreground()) return;
    intent.current = true;
    session.current = state.session;
    setConfirmed(false);
    sendAction({op:"arm",mask,confirmed:true,pin});
  };
  return <><section className="m5__card m5-right-test" aria-label="右脚 初期動作確認">
    <div className="m5__card-head">
      <h2>右脚 初期動作確認</h2>
      <strong role="status">{drive ? labels[drive.mode] : "状態未確認"}{drive?.mask ? " · ID " + Array.from({length:5},(_,i)=>i).filter(i=>drive.mask&(1<<i)).map(i=>11+i).join(", ") : ""}{busy ? " · 応答待ち" : ""}</strong>
    </div>
    <p className="m5__meta">機体を確実に支持し、駆動部に触れず、サーボ電源を直ちに遮断できる状態で操作してください。左脚・足圧は制御しません。</p>
    <div className="m5__toolbar">
      <label>対象 <select value={mask} disabled={Boolean(state.control_owner || busy || drive?.mode !== "idle")}
        onChange={e => {setMask(Number(e.target.value));setConfirmed(false);}}>
        {Array.from({length:5},(_,ch)=><option key={ch} value={1<<ch}>{legJoint("right",ch).label} (ID {11+ch})</option>)}
        <option value={31}>右脚5軸</option>
      </select></label>
      {!isLocal && <label>操作コード <input type="password" autoComplete="off" value={pin} maxLength={8} onChange={e=>setPin(e.target.value)} disabled={Boolean(state.control_owner || busy)} /></label>}
      <label><input type="checkbox" checked={confirmed} disabled={Boolean(state.control_owner || busy)}
        onChange={e => setConfirmed(e.target.checked)}/> 機体支持・退避・電源遮断手段を確認</label>
    </div>
    {!state.control_owner && blocked.length>0 && <p className="m5__meta" role="status">
      駆動不可: {blocked.map(n=>`ID ${n.id} (${n.delta_deg==null?"未取得":n.delta_deg.toFixed(1)+"°"})`).join("、")} — 可動範囲・静止・正常応答・トルクOFFを確認してください。
    </p>}
    <div className="m5__toolbar">
      <button type="button" className="m5__btn" disabled={!canArm} onClick={arm}>トルクON（現在位置保持）</button>
      <button type="button" className="m5__btn" disabled={!canMove} onClick={()=>{clearTargets();sendAction({op:"zero"});}}>ゆっくり 0° へ</button>
      <button type="button" className="m5__btn" disabled={!canMove || drive?.mask===31} onClick={()=>{clearTargets();sendAction({op:"minus"});}}>−約2°</button>
      <button type="button" className="m5__btn" disabled={!canMove || drive?.mask===31} onClick={()=>{clearTargets();sendAction({op:"plus"});}}>＋約2°</button>
      <button type="button" className="m5__btn m5-right-test__stop" onClick={stop}>停止・トルクOFF{drive?.mode==="fault"&&!drive.unconfirmed?" / 異常解除":""}</button>
    </div>
    <p className="m5__meta">トルクON後、選択した関節の指令バーをドラッグできます（移動中も更新可）。最大約6°/s · トルク制限設定25% · 指令バーは最終目標、グラフは実際の中間指令。通信断・画面離脱で停止を試みます。</p>
    {drive?.fault && drive.fault!=="none" && <div className="m5__error">{drive.fault_ch!=null?`ID ${11+drive.fault_ch}: `:""}{reasons[drive.fault]??drive.fault}</div>}
    {drive?.unconfirmed ? <div className="m5__error" role="alert">トルクOFF未確認 — 電源を遮断してください。ID {Array.from({length:5},(_,i)=>i).filter(i=>drive.unconfirmed&(1<<i)).map(i=>11+i).join(", ")}</div> : null}
    {!state.streaming && <div className="m5__error">駆動状態未確認 — 電源遮断手段を使用してください。</div>}
    {error && <div className="m5__error">{error}</div>}
    {(mine || drive?.mode==="moving" || drive?.mode==="holding" || (drive?.unconfirmed??0)>0) &&
      <button type="button" className="m5__btn m5-right-test__stop m5-right-test__stop-dock"
        aria-label="常時表示の停止・トルクOFF" onClick={stop}>停止・トルクOFF</button>}
  </section>{children({mask:activeMask,targets,onTarget})}</>;
}
