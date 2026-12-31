import { jointLabel } from "./jointLabels";
import type { LabAnalysis, LabReview, StopTrace } from "../types";
import type { PanelId } from "./panels";
import { formatOffset } from "./plotMath";

const reasons: Record<string, string> = {
  USER_STOP: "手動停止", PAGE_HIDE: "画面離脱", HIDDEN: "画面非表示", BLUR: "フォーカス喪失",
  UNMOUNT: "画面終了", BACKGROUND: "バックグラウンド移行", UI_STATE_STALE: "画面更新遅延",
  UI_FEEDBACK_STALE: "実測更新遅延", UI_TIMEOUT: "処理結果待ち", UI_LINK_LOST: "接続断",
  UI_REJECTED: "要求拒否", UI_LEASE_FAILED: "操作権更新失敗", SOCKET_DISCONNECT: "操作元切断",
  OWNER_DELAY: "操作更新遅延", OWNER_EXPIRED: "操作更新切れ", FEEDBACK_STALE: "実測更新遅延", COMMAND_TIMEOUT: "指令応答待ち",
  LINK_NOT_READY: "接続条件不足", HEARTBEAT_TIMEOUT: "ハートビート途絶",
};

const rangeReasons: Record<string, string> = {
  feedback_range: "実測角度範囲超過",
  hold_range: "保持開始範囲外",
  ramp_range: "中間指令の復帰経路異常",
};

function description(row: StopTrace, analysis: LabAnalysis) {
  if (row.off) {
    const fault = row.fault && row.fault !== "none" ? row.fault : null;
    return [
      row.mode, row.off.length ? "トルクOFFを観測 ID " + row.off.join(", ") : "制御状態の変化",
      row.ch != null ? jointLabel(row.ch, analysis.joint_names, analysis.joint_ids) + " (ch " + row.ch + ")" : "",
      (fault && (rangeReasons[fault] ? rangeReasons[fault] + " (" + fault + ")" : fault)) || (row.dispatch == null ? "原因不明" : "停止指令とID一致"), row.report,
      row.pending ? "OFF未確認マスク " + row.pending : "",
    ].filter(Boolean).join(" · ");
  }
  const label = row.reason ? [row.source, reasons[row.reason], row.reason].filter(Boolean).join(" ") : "理由不明";
  const dispatch = row.dispatch == null ? "送信記録なし" : "送信準備 +" + formatOffset(row.dispatch, 0.001);
  const response = row.observed == null ? "機体応答未確認" :
    "機体応答 +" + formatOffset(row.observed, 0.001) + " " + row.mode;
  return [label, dispatch, response].join(" → ");
}

function RangeFaultDetail({ row }: { row: StopTrace }) {
  const detail = row.range_fault;
  if (!detail) return null;
  const ramp = row.fault === "ramp_range";
  const label = ramp ? "異常時の中間指令" : "異常検出時の実測角";
  const range = row.fault === "hold_range" ? "保持範囲" : ramp ? "通常指令範囲" : "実測監視範囲";
  return <div className="lab-small">
    {label} {detail.angle_deg == null ? "診断欠測" : `${detail.angle_deg.toFixed(3)}° (raw ${detail.raw})`}
    {" · "}{range} {detail.limits_deg ? detail.limits_deg.join("〜") + "°" : "記録なし"}
    {detail.excess_deg != null && <strong className="lab-cell-bad"> · {detail.boundary === "lower" ? "下限" : "上限"}超過 {detail.excess_deg.toFixed(3)}°</strong>}
    <span className="lab-muted">（記録時の設定・同一サンプルの診断値）</span>
  </div>;
}

type Props = {
  review: LabReview;
  analysis: LabAnalysis;
  jump: (time: number, panel: PanelId, joint?: number) => void;
};

export function ReviewPanel({ review, analysis, jump }: Props) {
  const { nodes, traces, all_missing, first_loss } = review;
  const samples = analysis.sample_count;
  const offAxis = (row: StopTrace) => {
    if (row.ch != null) return row.ch;
    const axis = nodes.findIndex(node => node.id === row.off?.[0]);
    return axis >= 0 && axis < 10 ? axis : undefined;
  };
  const time = (t: number, panel: PanelId, axis?: number) =>
    <button type="button" className="lab-joint-chip" onClick={() => jump(t, panel, axis)}>
      +{formatOffset(t, 0.001)}
    </button>;
  return <section className="card lab-review">
    <h3 className="lab-section-title">停止・通信・負荷の分析</h3>
    <p className="lab-muted lab-small">記録全体を集計しています。時刻を選ぶと前後3秒を表示します。</p>
    {(review.hold_count ?? 0)>0 && <details open>
      <summary>通信異常・保護姿勢保持　{review.hold_count}イベント</summary>
      <p className="lab-muted lab-small">保持要求と機体報告は別々に表示します。要求だけでは保持成功とは判断しません。</p>
      <div className="lab-review-list">{review.holds?.map((item,i)=><div key={i}>{time(item.t,"bus")}
        {item.stage==="hold_exit"?"保持終了 ("+item.mode+")":item.stage==="hold_requested"?"保持要求":item.mode==="protective_hold"?"機体の保護保持報告":item.op==="resume"?"操作再開送信":"保持送信"} · {reasons[item.reason??""]??item.reason??""} {item.request_id!=null?"#"+item.request_id:""} {item.duration_ms!=null?" · "+Math.round(item.duration_ms)+"ms (受信時刻差)":""}</div>)}</div>
    </details>}
    {review.lease_peak && Object.keys(review.lease_peak).length>0 && <p className="lab-muted lab-small">リース最大値 · {Object.entries(review.lease_peak).map(([k,v])=>({interval_ms:"更新間隔",timer_late_ms:"UIタイマー遅延",rtt_ms:"応答時間",core_interval_ms:"CoreS3への送信間隔"}[k]??k)+" "+Math.round(v)+"ms").join(" · ")}</p>}
    <details open={traces.length > 0}>
      <summary>停止要求とトルクOFF　{review.trace_count}件</summary>
      <p className="lab-muted lab-small">
        停止要求は送信準備の直前2秒以内の候補です。機体応答は要求IDで照合します。
        OFF報告は機体の申告です。欠測からトルクOFFは推定しません。
      </p>
      {review.trace_count > traces.length && <p>直近{traces.length}件を表示</p>}
      <div className="lab-review-list">
        {traces.map((row, i) => <div key={i}>
          {time(row.t, "bus", offAxis(row))}
          <div>{row.request_id != null && <strong>#{row.request_id}　</strong>}{description(row, analysis)}<RangeFaultDetail row={row} /></div>
        </div>)}
      </div>
    </details>
    <details>
      <summary>USB通信　CRC増加 {review.crc_count}区間 · 連番欠落 {analysis.system_stats.seq_dropped_total}件</summary>
      <p className="lab-muted lab-small">CRCは同一通信セッション内のカウンタ増分です。連番欠落と重複する可能性があります。
        {review.crc_count > review.crc.length && "直近100区間を表示します。"}</p>
      <div className="lab-review-list">
        {review.crc.map((item, i) => <div key={i}>{time(item.t, "counters")} CRC +{item.count}</div>)}
      </div>
    </details>
    <details>
      <summary>RS485・温度・電力　全10軸で正常応答なし {all_missing} / {samples} サンプル</summary>
      {first_loss != null && <p>{time(first_loss, "bus")} {all_missing === samples
        ? "記録全体でサーボ応答なし。バッテリー未接続やバス断などが候補です。"
        : review.first_reply != null && first_loss < review.first_reply
          ? "記録開始から初回応答まで全軸の正常応答がありません。電源投入前の可能性があります。"
          : "応答があった後に全軸の正常応答が途切れています。電源と通信を確認してください。"}</p>}
      {review.loss_after_reply != null && review.loss_after_reply !== first_loss &&
        <p>{time(review.loss_after_reply, "bus")} 初回応答後に全軸の正常応答が途切れた時刻</p>}
      <p className="lab-muted lab-small">温度上昇は最初の有効値から最高値まで。電力は電圧と電流の積です。</p>
      <div className="lab-table-wrap"><table className="lab-table">
        <thead><tr>{["ID・機器", "正常", "時間切れ", "機器エラー", "不正・不明", "初回異常", "最高温度 / 上昇", "最高時刻", "最大電力", "安定時の最大追従誤差"].map(h =>
          <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{nodes.map((node, i) => {
          const c = node.counts;
          const j = analysis.joint_stats[i];
          return <tr key={node.id}>
            <td>ID {node.id} {analysis.joint_names[i] ?? (node.id === 19 ? "右足圧" : "左足圧")}</td>
            <td>{c.ok ?? 0}</td><td>{c.timeout ?? 0}</td><td>{c.device_error ?? 0}</td>
            <td>{(c.invalid_reply ?? 0) + (c.unknown ?? 0)}</td>
            <td>{node.first_error == null ? "—" : time(node.first_error, "bus", i < 10 ? i : undefined)}</td>
            <td>{node.peak == null ? "—" : node.peak + "°C / +" + node.rise + "°C"}</td>
            <td>{node.peak_time == null ? "—" : time(node.peak_time, "temp_c", i)}</td>
            <td>{j?.power.watt_max == null ? "—" : j.power.watt_max.toFixed(2) + " W"}</td>
            <td>{j?.tracking.max_abs_deg == null ? "—" : j.tracking.max_abs_deg.toFixed(2) + "°"}</td>
          </tr>;
        })}</tbody>
      </table></div>
    </details>
  </section>;
}
