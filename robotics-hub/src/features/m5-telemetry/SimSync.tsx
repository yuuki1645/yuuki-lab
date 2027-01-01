import { useState } from "react";
import type { SimAction, Ver002State } from "./ver002Types";

const states: Record<string, string> = {
  off: "切断中", connecting: "接続中", disconnected: "再接続待ち・接続先と許可IPを確認",
  waiting: "Sim 起動・再生待ち", ready: "接続済み", sent: "送信済み", fallen: "転倒・再同期が必要",
  no_sample: "送信保留・10軸の応答、角度範囲と駆動状態を確認",
  stale: "同期切れ・モードを再選択", config_error: "sim_compare.yaml と依存関係を確認",
};
const modes: Record<string, string> = {
  preview: "実測姿勢再現（評価対象外）", follow: "目標角追従", standby: "待機",
  reset: "直立リセット", align: "実測から初期化", waiting: "待機",
};

type Props = {
  sync: NonNullable<Ver002State["sim_sync"]>;
  fresh: boolean;
  send: (action: SimAction, reply: (ok: boolean) => void) => void;
};

export function SimSync({ sync, send, fresh }: Props) {
  const [error, setError] = useState(false);
  const ready = sync.sim_seq != null;
  const button = (action: SimAction, label: string, disabled = false) =>
    <button type="button" className="m5__btn" disabled={disabled}
      onClick={() => send(action, ok => setError(!ok))}>{label}</button>;
  return <section aria-label="Sim 同期">
    <div className="m5__meta">
      Sim 同期 · {states[sync.state] ?? sync.state} · 選択 {modes[sync.mode]}
      {sync.applied && <> · Sim 側 {modes[sync.applied]}</>}
      {ready && <> · #{sync.sim_seq} · RTT {sync.rtt_ms} ms · RTF {sync.rtf?.toFixed(2) ?? "—"}</>}
    </div>
    {sync.state !== "config_error" && <div className="m5__toolbar">
      {sync.enabled ? button("off", "Sim 切断") : button("connect", "Sim 接続")}
      {sync.enabled && <>
        {button("preview", "実測姿勢再現", !ready || !fresh)}
        {button("align", "実測から初期化", !ready || !fresh)}
        {button("follow", "目標角追従", !ready || !fresh || sync.state === "fallen")}
        {button("standby", "追従停止")}
        {button("reset", "Sim のみ直立", !ready)}
      </>}
    </div>}
    {sync.reason && sync.reason !== sync.state && <div className="m5__meta">{states[sync.reason]}</div>}
    {error && <div className="m5__error">Sim 設定の応答を確認できません。接続状態を確認してください。</div>}
  </section>;
}
