import { useState } from "react";
import type { SimAction, SimDetail, Ver002State } from "./ver002Types";

const states: Record<string, string> = {
  off: "切断中", connecting: "接続中", disconnected: "再接続待ち・接続先と許可IPを確認",
  waiting: "Sim 起動・再生待ち", ready: "接続済み", sent: "送信済み", fallen: "転倒・再同期が必要",
  no_sample: "送信保留・10軸の応答、角度範囲と駆動状態を確認",
  stale: "古い指令を破棄", applied: "反映済み", rejected: "接続拒否",
  link_lost: "Sim 接続が切れました。再接続後にモードを再選択してください",
  session: "USB または Sim が再初期化されました。モードを再選択してください", config_error: "sim_compare.yaml と依存関係を確認",
};
const modes: Record<string, string> = {
  preview: "実測姿勢再現（評価対象外）", follow: "目標角追従", standby: "待機",
  crouch: "浅いしゃがみ", reset: "直立リセット", align: "実測から初期化", waiting: "待機",
};

const issues: Record<string, string> = {
  waiting: "Sim 起動・再生待ち", placement: "Isaac の姿勢設定失敗", imu: "腰IMUの有効なデータ待ち", expired: "指令の期限切れ", duplicate: "受信済みの指令",
  schema: "Sim 指令形式の不一致", tcp: "Isaac への転送失敗", timeout: "Isaac の反映応答なし",
  link_lost: "通信切断", session: "セッション変更", usb: "新しい実機データ待ち", layout: "10軸の構成を確認", node: "応答異常",
  fault: "実機の異常・停止確認待ち", drive: "全10軸の保持待ち",
  missing: "角度データなし", feedback: "実測監視範囲外", range: "Sim で再現できない角度",
};

function issueText(data: SimDetail) {
  const { issue, age_ns, limit_ns, stage } = data;
  if (!issue) return "";
  if (issue !== "expired" || age_ns == null || limit_ns == null)
    return issues[issue] ?? issue;
  const where = stage === "bridge" ? "ブリッジ" : "Isaac Sim";
  const ms = (Math.abs(age_ns) / 1e6).toFixed(2);
  return age_ns < 0
    ? `${where}で指令時刻が ${ms} ms 未来です`
    : `${where}で指令の期限切れ · ${ms} ms 経過（上限 ${limit_ns / 1e6} ms）`;
}

function Detail({ data }: { data: SimDetail }) {
  return <>
    {data.waist && <> · 腰 {({ level: "水平（IMUなし）", raw: "IMU（未補正項目あり）", calibrated: "IMU（補正済み）" })[data.waist]}</>}
    {data.issue && <> · {data.axis != null && `ID ${data.axis} `}
      {data.degrees != null && `${data.degrees.toFixed(2)}° `}{issueText(data)}</>}
    {data.corrections?.map(c => <span key={c.axis}>
      {" · "}Sim のみ補正 ID {c.axis} 実測 {c.measured.toFixed(2)}° → {c.simulated.toFixed(2)}°
    </span>)}
  </>;
}

type Props = {
  sync: NonNullable<Ver002State["sim_sync"]>;
  fresh: boolean;
  send: (action: SimAction, reply: (ok: boolean) => void) => void;
};

export function SimSync({ sync, send, fresh }: Props) {
  const [error, setError] = useState(false);
  const ready = sync.sim_seq != null;
  // Wait for the new revision before sending another pose. Stop stays available.
  const placing = sync.result?.state === "sent" || ["align", "reset", "crouch"].includes(sync.mode);
  const continuous = sync.mode === "preview" || sync.mode === "follow";
  const pending = continuous && (sync.issue || !ready || sync.applied !== sync.mode || sync.state === "stale");
  const result = sync.result;
  const button = (action: SimAction, label: string, disabled = false) =>
    <button type="button" className="m5__btn" disabled={disabled || (placing && action !== "standby" && action !== "off" && action !== "connect")}
      aria-pressed={action === "preview" || action === "follow" ? action === sync.mode : undefined}
      style={action === sync.mode && continuous ? {boxShadow: "inset 0 0 0 2px #38bdf8"} : undefined}
      onClick={() => send(action, ok => setError(!ok))}>{label}</button>;
  return <section aria-label="Sim 同期">
    <div className="m5__meta">
      Sim 同期 · {pending ? "送信保留・選択を維持" : continuous && ready ? "接続済み" : states[sync.state] ?? sync.state} · 選択 {modes[sync.mode]}
      {sync.applied && <> · Sim 側 {modes[sync.applied]}</>}
      {sync.pose_held && " · 姿勢保持中（物理評価外）"}
      {ready && <> · #{sync.sim_seq} · RTT {sync.rtt_ms} ms · RTF {sync.rtf?.toFixed(2) ?? "—"}</>}
    </div>
    {continuous && <div className="m5__meta">
      {pending ? "有効なデータで自動再開" : "同期中"}<Detail data={sync} />
      {sync.state === "stale" && " · 古い指令を破棄"}
    </div>}
    {result && <div role="status" className="m5__meta">
      {modes[result.action]}（1回） · {result.state === "sent" ? "送信済み・反映未確認" :
        result.state === "applied" ? "反映済み" : result.state === "rejected" ? "反映拒否" :
        result.state === "timeout" ? "タイムアウト" : "未確認・必要なら再操作"}<Detail data={result} />
      {result.command_id && <> · 指令 #{result.command_id}</>}
    </div>}
    {sync.state !== "config_error" && <div className="m5__toolbar">
      {sync.enabled ? button("off", "Sim 切断") : button("connect", "Sim 接続")}
      {sync.enabled && <>
        {button("preview", "実測姿勢再現", !ready || !fresh)}
        {button("align", "実測から初期化", !ready || !fresh)}
        {button("follow", "目標角追従", !ready || !fresh || sync.state === "fallen")}
        {button("standby", "追従停止")}
        {button("reset", "Sim のみ直立", !ready)}
        {button("crouch", "Sim のみしゃがみ", !ready)}
      </>}
    </div>}
    {sync.reason && sync.reason !== sync.state && <div className="m5__meta">{states[sync.reason]}</div>}
    {error && <div className="m5__error">Sim 設定の応答を確認できません。接続状態を確認してください。</div>}
  </section>;
}
