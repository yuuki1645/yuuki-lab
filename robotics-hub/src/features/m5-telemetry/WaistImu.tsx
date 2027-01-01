import { useEffect, useState } from "react";
import "./WaistImu.css";

export type ImuReading = {
  session: string; valid: boolean; issue?: string; hz: number;
  roll_deg: number; pitch_deg: number; yaw_deg: number;
  accel_m_s2: number[]; gyro_rad_s: number[]; projected_gravity: number[];
  gaps: number; errors: number; calibration: {level: boolean; forward: boolean; gyro: boolean};
};
export type ImuLink = {
  subscribeImu: (receive: (v: ImuReading) => void) => () => void;
  calibrateImu: (session: string, action: string, done: (message: string) => void) => void;
};

const actions = [["gyro", "ジャイロ補正"], ["level", "水平補正"], ["forward", "前方補正"],
  ["yaw", "Yaw リセット"], ["clear", "補正解除"]] as const;
const issues: Record<string, string> = {
  init: "初期化を再試行中", read: "読み取り待ち", gravity: "静止待ち", stale: "受信停止",
};
function gauge(label: string, deg: number, front = false) {
  return <div>{label} <b>{deg.toFixed(1)}°</b>
    <svg viewBox="-90 -42 180 84" aria-hidden="true">
      <path d="M-80 0H80 M0 -35V35" stroke="#55657c" strokeDasharray="3 4" />
      <g transform={`rotate(${front ? -deg : deg})`}>
        <path d="M-44 0H44" stroke="#47dcc3" strokeWidth="7" strokeLinecap="round" />
        <circle cx="44" r="5" fill="#ffbc4d" />
      </g>
    </svg>
  </div>;
}

export function WaistImu({session, link, error}: {session: string; link: ImuLink; error?: string | null}) {
  const [reading, setReading] = useState<ImuReading>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const {subscribeImu} = link;
  useEffect(() => {
    let timer: number;
    const unsubscribe = subscribeImu(v => {
      if (v.session !== session) return;
      setReading(v);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setReading(undefined), 600);
    });
    return () => { window.clearTimeout(timer); unsubscribe(); };
  }, [subscribeImu, session]);
  const v = reading?.valid ? reading : null;
  const apply = (action: string) => {
    setBusy(true);
    setMessage("");
    link.calibrateImu(session, action, msg => { setMessage(msg); setBusy(false); });
  };
  return <details className="waist-imu">
    <summary>腰・IMU {v ? <>
      Roll {v.roll_deg.toFixed(1)}° Pitch {v.pitch_deg.toFixed(1)}° Yaw {v.yaw_deg.toFixed(1)}° ·
      <small>{v.hz.toFixed(0)} Hz · {v.calibration.forward ? "前方補正済み" : "前方未確認"}</small>
    </> : issues[reading?.issue ?? ""] ?? "データ待ち"}</summary>
    {error && <div className="m5__error">{error}</div>}
    {v && <>
      <div className="waist-imu__gauges">
        {gauge("正面 · Roll", v.roll_deg, true)}
        {gauge("側面 · Pitch", v.pitch_deg)}
      </div>
      <div className="m5__meta">橙点は正面図で機体左、側面図で前方。Yaw は相対角です。</div>
      <table><thead><tr><th>機体座標</th><th>X 前</th><th>Y 左</th><th>Z 上</th></tr></thead>
        <tbody>{([["比力 m/s²", v.accel_m_s2], ["角速度 rad/s", v.gyro_rad_s],
          ["重力方向", v.projected_gravity]] as const).map(([name, values]) =>
          <tr key={name}><th>{name}</th>{values.map((n,i) => <td key={i}>{n.toFixed(3)}</td>)}</tr>)}</tbody>
      </table>
      <div className="m5__meta">ジャイロ {v.calibration.gyro ? "補正済み" : "未補正"} · 水平 {v.calibration.level ? "補正済み" : "未補正"} · 読取エラー {v.errors} · 欠落バッチ {v.gaps}</div>
    </>}
    <p>各姿勢で約1秒静止して操作。① ジャイロ補正 ② 腰を水平にして水平補正 ③ 腰の前側を20〜45°下げて前方補正</p>
    <div className="m5__toolbar">{actions.map(([action, label]) =>
      <button className="m5__btn" type="button" key={action}
        disabled={busy || (action !== "clear" && !v) || (action === "forward" && !v?.calibration.level)}
        onClick={() => apply(action)}>{label}</button>)}</div>
    <div role="status">{busy ? "処理中…" : message}</div>
  </details>;
}
