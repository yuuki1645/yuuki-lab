import { useEffect, useState } from "react";
import type { LiveFeet } from "./ver002Types";
import "./FootComparison.css";

const labels = {
  follow: "物理比較中", reference: "参考値・追従外", held: "姿勢固定・物理評価外",
  fallen: "Sim 転倒", waiting: "Sim データ待ち", outside_window: "時刻範囲外",
  stale_sim: "Sim 更新停止", no_recent_usb: "実機の時刻対応待ち",
};

type Reading = number | null | undefined;

function format(value: Reading, signed = false, digits = 2) {
  if (value == null || !Number.isFinite(value)) return "—";
  const rounded = Number(value.toFixed(digits));
  return (signed && rounded > 0 ? "+" : "") + rounded.toFixed(digits);
}

function Balance({ label, left }: { label: string; left: Reading }) {
  const valid = left != null && Number.isFinite(left);
  return <div className="m5-balance">
    <span>{label}</span>
    <span>{valid ? format(left, false, 1) + "%" : "—"}</span>
    <span className="m5-balance__track">
      {valid && <span className="m5-balance__mark" style={{ left: (100 - left) + "%" }} />}
    </span>
    <span>{valid ? format(100 - left, false, 1) + "%" : "—"}</span>
  </div>;
}

export function FootComparison({ data }: { data: LiveFeet }) {
  // Stop displaying the last pair if the Hub stream stalls between state updates.
  const [expired, setExpired] = useState<LiveFeet | null>(null);
  useEffect(() => {
    if (data.age_ms == null) return;
    const timer = window.setTimeout(() => setExpired(data), Math.max(0, 500 - data.age_ms));
    return () => window.clearTimeout(timer);
  }, [data]);

  const status = expired === data ? "stale_sim" : data.status;
  const paired = status === "follow" || status === "reference";
  const compare = status === "follow";
  const row: Partial<LiveFeet> = paired ? data : {};
  const incomplete = paired && (data.total == null || data.sim_total == null);
  return <section className="m5-compare" aria-label="実機とSimの足圧比較">
    <header><strong>足圧比較</strong><span>{labels[status]}</span></header>
    <table>
      <thead><tr><th>kg相当</th><th>左足</th><th>右足</th><th>合計</th></tr></thead>
      <tbody>
        <tr className="m5-real"><th>実機</th><td>{format(row.left)}</td><td>{format(row.right)}</td><td>{format(row.total)}</td></tr>
        <tr className="m5-sim"><th>Sim</th><td>{format(row.sim_left)}</td><td>{format(row.sim_right)}</td><td>{format(row.sim_total)}</td></tr>
        <tr><th>実−Sim</th>{(["left_diff", "right_diff", "total_diff"] as const).map(k =>
          <td key={k}>{format(compare ? data[k] : null, true)}</td>)}</tr>
      </tbody>
    </table>
    <div className="m5-compare__label"><span>左右荷重比</span>
      <span>左の差 {format(compare ? data.left_pct_diff : null, true, 1)} pt</span>
    </div>
    <div className="m5-real"><Balance label="実機" left={row.left_pct} /></div>
    <div className="m5-sim"><Balance label="Sim" left={row.sim_left_pct} /></div>
    <div className="m5-compare__note">
      {incomplete ? "欠測・飽和は —" : paired ? `時刻差 ${data.lag_ms} ms` : "比較不可"}
      <span>足裏4点は実機のみ</span>
    </div>
  </section>;
}
