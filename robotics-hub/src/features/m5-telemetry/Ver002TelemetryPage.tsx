import { useState } from "react";
import { Sparkline } from "./Sparkline";
import { Metric } from "./m5Widgets";
import type { M5TelemetryStream } from "./useM5TelemetryStream";
import type { Ver002Node } from "./ver002Types";
import "./M5TelemetryPage.css";
import "./Ver002TelemetryPage.css";

const JOINT_LABELS = ["股関節ロール", "股関節ピッチ", "ひざピッチ", "かかとピッチ", "かかとロール"];
const JOINT_IDS = [11, 12, 13, 14, 15, 21, 22, 23, 24, 25];
const STATUS_LABEL = {
  ok: "応答 OK",
  timeout: "タイムアウト",
  device_error: "機器エラー",
  invalid_reply: "応答異常",
  unknown: "未取得",
};

const display = (n: number | null | undefined, digits = 0, unit = "") =>
  typeof n === "number" && Number.isFinite(n) ? n.toFixed(digits) + unit : "—";
const ms = (us: number | null | undefined) => display(us == null ? null : us / 1000, 1, " ms");

function NodeBadge({ node }: { node?: Ver002Node }) {
  const status = node?.status ?? "unknown";
  return <span className={"m5__badge " + (status === "ok" ? "m5__badge--connected" :
    status === "unknown" ? "m5__badge--disconnected" : "m5__badge--connecting")}>
    {STATUS_LABEL[status]}
  </span>;
}

/** New machine's display-only view inside the existing M5 route.
 * No fake legacy AS5600/INA readings, joint commands, or physical angle mapping.
 */
export function Ver002TelemetryPage({ stream }: { stream: M5TelemetryStream }) {
  const [selected, setSelected] = useState(11);
  const state = stream.ver002;
  const bridgeOk = stream.wsStatus === "connected" && stream.ver002Fresh;
  const usbOk = bridgeOk && state?.usb_open;
  const linked = usbOk && state?.linked;
  const fresh = Boolean(linked && state?.streaming);
  const node = (id: number) => fresh ? state?.nodes.find((n) => n.id === id) : undefined;
  const history = fresh ? stream.ver002History : [];
  const chosen = JOINT_IDS.indexOf(selected);
  const metricColor = "#8b9bb0";
  return (
    <div className="m5">
      <header className="m5__header">
        <div className="m5__header-title"><h1>実機テレメトリ（M5） · Ver_002</h1></div>
        <p>CoreS3 USB v16 · RS485 12機器 · 読み取り専用</p>
      </header>
      <div className="m5__status">
        <span className={"m5__badge " + (bridgeOk ? "m5__badge--connected" : "m5__badge--disconnected")}>
          {bridgeOk ? "ブリッジ接続" : "Ver_002 ブリッジ待機"}
        </span>
        <span className={"m5__badge " + (usbOk ? "m5__badge--connected" : "m5__badge--disconnected")}>
          USB {usbOk ? state?.port : "未接続"}
        </span>
        <span className={"m5__badge " + (linked ? "m5__badge--connected" : "m5__badge--connecting")}>
          {linked ? "HELLO / PING OK" : "HELLO 待機"}
        </span>
        <span className={"m5__badge " + (fresh ? "m5__badge--connected" : "m5__badge--disconnected")}>
          {fresh ? `RS485 ${state?.found} / 12 応答` : "RS485 データ未取得"}
        </span>
        <span className="m5__meta">{stream.url}</span>
      </div>
      <div className="m5__toolbar">
        <button className="m5__btn" type="button" onClick={stream.reconnect}>再接続</button>
        <a className="m5__btn" href="?source=isaac">Isaac Sim 専用接続</a>
      </div>
      {!bridgeOk && <div className="m5__error">{stream.lastError ?? "Ver_002 ブリッジからのデータを待っています。"}</div>}
      {bridgeOk && state?.error && <div className="m5__error">{state.error}</div>}
      {linked && state?.bus_state !== "ready" && <div className="m5__error">RS485 初期化異常: {state?.bus_state}</div>}
      <div className="m5__card ver002__metrics">
        <Metric title="応答数" color="#3ee07f" text={fresh ? `${state?.found} / 12` : "— / 12"} />
        <Metric title="疎通スイープ周期" color={metricColor} text={fresh ? ms(state?.period_us) : "—"} />
        <Metric title="RS485 読取時間" color={metricColor} text={fresh ? ms(state?.scan_us) : "—"} />
        <Metric title="USB PING RTT" color={metricColor} text={display(linked ? state?.rtt_ms : null, 1, " ms")} />
        <Metric title="受信欠落 / 重複・逆順" color={metricColor} text={bridgeOk ? `${state?.rx_gaps} / ${state?.duplicates}` : "—"} />
        <Metric title="CoreS3 USB 送信落ち" color={metricColor} text={display(linked ? state?.tx_drops : null)} />
        <Metric title="CRC / ヘッダー / 内容異常" color={metricColor} text={bridgeOk ? `${state?.crc_errors} / ${state?.header_errors} / ${state?.invalid_payloads}` : "—"} />
        <Metric title="サンプル受信から" color={metricColor} text={display(fresh ? state?.age_ms : null, 0, " ms")} />
      </div>
      <p className="m5__meta">角度はカウント2048を基準にした電気角です。関節の取り付け向き・零点補正前の値で、駆動・校正機能はありません。</p>
      <section className="ver002__legs" aria-label="両脚サーボ">
        {(["左脚", "右脚"] as const).map((side, index) => (
          <div key={side} className="ver002__leg">
            <h2>{side}</h2>
            {JOINT_LABELS.map((label, row) => {
              const ch = (index === 0 ? 5 : 0) + row;
              const id = JOINT_IDS[ch]!;
              const live = node(id);
              return (
                <button key={id} type="button" aria-pressed={selected === id}
                  className={"m5__card ver002__joint" + (selected === id ? " ver002__joint--selected" : "")}
                  onClick={() => setSelected(id)}>
                  <span className="ver002__joint-head">
                    <strong>{label}</strong><span className="m5__meta">ID {id} · ch {ch}</span><NodeBadge node={live} />
                  </span>
                  <span className="ver002__joint-values">
                    <span>位置カウント <b>{display(live?.raw)}</b></span>
                    <span>2048基準 <b>{display(live?.delta_deg, 2, "°")}</b></span>
                    <span>機器エラー <b>{display(live?.error)}</b></span>
                  </span>
                </button>
              );
            })}
          </div>
        ))}
      </section>
      <section className="m5__card ver002__graph">
        <h2>位置履歴 · {chosen < 5 ? "右" : "左"} {JOINT_LABELS[chosen % 5]} (ID {selected})</h2>
        <Sparkline series={[{ key: "position", color: "#3ee07f", unit: "°",
          values: history.map((h) => h?.nodes.find((n) => n.id === selected)?.delta_deg ?? null) }]}
          autoScale showAxes breakOnMissing height={130} />
        <p className="m5__meta">取得できたスイープ順。欠測・欠落箇所は空白。制御周期ではありません。</p>
      </section>
      <section className="m5__panels ver002__feet" aria-label="足裏ノード">
        {[29, 19].map((id) => <article className="m5__card" key={id}>
          <h2>{id === 19 ? "右" : "左"}足裏 ATOMS3 Lite · ID {id}</h2>
          <NodeBadge node={node(id)} /> <span className="m5__meta">識別のみ。足圧未取得。</span>
        </article>)}
      </section>
      <p className="m5__meta">電圧・電流・温度・IMU・足圧・実機記録は未実装です。旧プロトコルの値を流用しません。</p>
    </div>
  );
}
