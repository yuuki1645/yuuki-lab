import { useEffect, useRef, useState } from "react";
import { jointAngleWindow, legJoint } from "./rightLeg";
import type { DriveCommand, DriveReply, Ver002State } from "./ver002Types";

type Props = {
  state: Ver002State | null;
  send: (command: DriveCommand, reply?: (result: DriveReply) => void) => void;
  owns: (owner: string | null) => boolean;
};
const reasons: Record<string, string> = {
  none: "", lease: "操作リース切れ", feedback: "応答・電流・温度・電圧・トルク異常",
  range: "設計可動範囲外", not_stationary: "静止未確認", register: "設定・書込応答異常",
  following: "指令追従異常", rejected: "指令拒否", timeout: "目標到達タイムアウト",
};
const labels = { idle: "停止", holding: "現在位置保持", moving: "低速移動中", fault: "異常停止" };
const local = () => ["localhost", "127.0.0.1"].includes(window.location.hostname) && window.location.port === "5173";

export function RightDrivePanel({ state, send, owns }: Props) {
  const [mask, setMask] = useState(1);
  const [confirmed, setConfirmed] = useState(false);
  const [enabledSeen, setEnabledSeen] = useState(Boolean(state?.control_enabled));
  const [requesting, setRequesting] = useState(false);
  const [error, setError] = useState("");
  const intent = useRef(false);
  const latest = useRef<{state: Ver002State | null; at: number}>({state:null,at:0});
  const session = useRef<string | null>(null);
  const awaiting = useRef<{previous: number | null; deadline: number} | null>(null);
  useEffect(() => {
    latest.current = {state, at: performance.now()};
    if (state?.control_enabled) setEnabledSeen(true);
    if (awaiting.current && (!state?.linked ||
        (state.drive && !state.control_pending && (state.drive.request_id !== awaiting.current.previous ||
          state.drive.mode === "fault")))) {
      awaiting.current = null;
      setRequesting(false);
    }
    if (intent.current && (!state?.linked || !state.streaming ||
        state.session !== session.current || state.drive?.mode === "fault")) {
      intent.current = false;
      // On a fault, let the CoreS3 retain the reason; STOP is also the explicit reset.
      if (state?.drive?.mode !== "fault") send({op:"stop"});
    }
  }, [state, send]);
  useEffect(() => {
    const stopIfOwned = () => {
      if (intent.current) {
        intent.current = false;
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
      if (!document.hasFocus() || document.hidden || !sample.state?.streaming ||
          performance.now()-sample.at > 650 || (sample.state.age_ms ?? Infinity) >= 1000) {
        stopIfOwned(); return;
      }
      send({op:"lease"}, result => {
        if (!result.ok && intent.current) {
          stopIfOwned();
          setError(result.error ?? "操作リース切れ");
        }
      });
    }, 200);
    const onHide = () => { if (document.hidden) stopIfOwned(); };
    window.addEventListener("blur", stopIfOwned);
    window.addEventListener("pagehide", stopIfOwned);
    document.addEventListener("visibilitychange", onHide);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("blur", stopIfOwned);
      window.removeEventListener("pagehide", stopIfOwned);
      document.removeEventListener("visibilitychange", onHide);
      stopIfOwned();
    };
  }, [send]);

  if (!local()) return null;
  if (!state?.control_enabled) return enabledSeen && !state ?
    <section className="m5__error" role="alert">右脚の駆動状態未確認 — 通信が回復するまでサーボ電源を遮断してください。</section> : null;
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
    confirmed && !blocked.length && selected.length === (mask === 31 ? 5 : 1));
  const canMove = Boolean(mine && intent.current && !busy && drive?.mode === "holding" && state.streaming && (state.age_ms ?? Infinity) < 1000);
  const sendAction = (cmd: DriveCommand) => {
    setError(""); setRequesting(true);
    const wait = {previous: state.drive?.request_id ?? null, deadline: performance.now()+2000};
    awaiting.current = wait;
    send(cmd, result => {
      if (!result.ok && awaiting.current === wait) {
        awaiting.current = null;
        setRequesting(false);
        setError(result.error ?? "操作失敗");
        if (cmd.op !== "stop" && intent.current) {
          intent.current = false; send({op:"stop"});
        }
      }
    });
  };
  const stop = () => {
    intent.current = false;
    setConfirmed(false);
    sendAction({op:"stop"});
  };
  const arm = () => {
    if (!canArm || !document.hasFocus() || document.hidden) return;
    intent.current = true;
    session.current = state.session;
    setConfirmed(false);
    sendAction({op:"arm",mask,confirmed:true});
  };
  return <section className="m5__card m5-right-test" aria-label="右脚 初期動作確認">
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
      <label><input type="checkbox" checked={confirmed} disabled={Boolean(state.control_owner || busy)}
        onChange={e => setConfirmed(e.target.checked)}/> 機体支持・退避・電源遮断手段を確認</label>
    </div>
    {!state.control_owner && blocked.length>0 && <p className="m5__meta" role="status">
      駆動不可: {blocked.map(n=>`ID ${n.id} (${n.delta_deg==null?"未取得":n.delta_deg.toFixed(1)+"°"})`).join("、")} — 可動範囲・静止・正常応答・トルクOFFを確認してください。
    </p>}
    <div className="m5__toolbar">
      <button type="button" className="m5__btn" disabled={!canArm} onClick={arm}>トルクON（現在位置保持）</button>
      <button type="button" className="m5__btn" disabled={!canMove} onClick={()=>sendAction({op:"zero"})}>ゆっくり 0° へ</button>
      <button type="button" className="m5__btn" disabled={!canMove || drive?.mask===31} onClick={()=>sendAction({op:"minus"})}>−約2°</button>
      <button type="button" className="m5__btn" disabled={!canMove || drive?.mask===31} onClick={()=>sendAction({op:"plus"})}>＋約2°</button>
      <button type="button" className="m5__btn m5-right-test__stop" onClick={stop}>停止・トルクOFF{drive?.mode==="fault"&&!drive.unconfirmed?" / 異常解除":""}</button>
    </div>
    <p className="m5__meta">最高指令速度 約2°/s · 低トルク設定 · 0° = 2048 · 移動中も実測値を表示。操作タブの離脱・通信断で停止を試みます。機械的な非常停止とは異なります。</p>
    {drive?.fault && drive.fault!=="none" && <div className="m5__error">{drive.fault_ch!=null?`ID ${11+drive.fault_ch}: `:""}{reasons[drive.fault]??drive.fault}</div>}
    {drive?.unconfirmed ? <div className="m5__error" role="alert">トルクOFF未確認 — 電源を遮断してください。ID {Array.from({length:5},(_,i)=>i).filter(i=>drive.unconfirmed&(1<<i)).map(i=>11+i).join(", ")}</div> : null}
    {!state.streaming && <div className="m5__error">駆動状態未確認 — 電源遮断手段を使用してください。</div>}
    {error && <div className="m5__error">{error}</div>}
    {(mine || drive?.mode==="moving" || drive?.mode==="holding" || (drive?.unconfirmed??0)>0) &&
      <button type="button" className="m5__btn m5-right-test__stop m5-right-test__stop-dock"
        aria-label="常時表示の停止・トルクOFF" onClick={stop}>停止・トルクOFF</button>}
  </section>;
}
