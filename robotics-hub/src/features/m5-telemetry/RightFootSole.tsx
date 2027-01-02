import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import type { M5FootCorner, M5FootSample } from "./types";
import "./RightFootSole.css";

type CornerId = "top_left" | "top_right" | "bottom_left" | "bottom_right";

const CORNERS: { id: CornerId; label: string; area: string }[] = [
  { id: "top_left", label: "つま先左", area: "tl" },
  { id: "top_right", label: "つま先右", area: "tr" },
  { id: "bottom_left", label: "かかと左", area: "bl" },
  { id: "bottom_right", label: "かかと右", area: "br" },
];

import type { Ver002Node } from "./ver002Types";

type Props = {
  identity?: Ver002Node;
  sample: M5FootSample | null | undefined;
  /** 右脚タブ左列向け。パッドと数字を大きくする */
  large?: boolean;
  sim?: M5FootSample | null;
  compare?: boolean;
  /** 既定は右足裏。左足裏の枠を同じ見た目で置くときに変える */
  title?: string;
};

function clamp01(x: number): number {
  if (x < 0) return 0;
  if (x > 1) return 1;
  return x;
}

function heat(ratio: number): string {
  const t = clamp01(ratio);
  const hue = t < 0.5 ? 190 - t * 2 * 145 : 45 - (t - 0.5) * 2 * 37;
  return `hsl(${hue.toFixed(1)} 82% ${52 - t * 8}%)`;
}

function fmtKg(kg: number | null | undefined): string {
  if (kg == null || !Number.isFinite(kg)) return "—";
  if (kg < 0.001) return "0.00";
  return kg.toFixed(2);
}

function cornerKg(c: M5FootCorner | null | undefined): number {
  if (!c || !Number.isFinite(c.force_kg)) return 0;
  return Math.max(0, c.force_kg);
}

/** DF9-40 1 本の定格（kg）。熱色のフルスケールに使う。 */
const DF9_FORCE_MAX_KG = 2;

/**
 * 右脚タブ左列用のコンパクトな足裏四隅 + 圧力中心。
 * 四隅の力から圧力中心を置き、定格に対する比で熱色にする。
 */
export function RightFootSole({ sample, large, identity, title = "右足裏", sim, compare = false }: Props) {
  const corners = sample?.corners ?? null;
  const ok = Boolean(sample?.ok);
  const totalKg = sample?.force_kg ?? 0;
  const limited = ok && CORNERS.some(def => corners?.[def.id]?.saturated);

  const [display, setDisplay] = useState<Record<CornerId, number>>({
    top_left: 0,
    top_right: 0,
    bottom_left: 0,
    bottom_right: 0,
  });
  const displayRef = useRef(display);

  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const next = { ...displayRef.current };
      for (const def of CORNERS) {
        const target = ok ? cornerKg(corners?.[def.id]) : 0;
        next[def.id] = next[def.id] + (target - next[def.id]) * 0.22;
      }
      displayRef.current = next;
      setDisplay(next);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [corners, ok]);

  const cop = useMemo(() => {
    if (!ok || !corners || limited) return null;
    const pos: Record<CornerId, { x: number; y: number }> = {
      top_left: { x: -1, y: -1 },
      top_right: { x: 1, y: -1 },
      bottom_left: { x: -1, y: 1 },
      bottom_right: { x: 1, y: 1 },
    };
    let wx = 0;
    let wy = 0;
    let w = 0;
    for (const def of CORNERS) {
      const f = cornerKg(corners[def.id]);
      if (f < 0.02) continue;
      wx += pos[def.id].x * f;
      wy += pos[def.id].y * f;
      w += f;
    }
    if (w < 0.05) return null;
    return { x: wx / w, y: wy / w };
  }, [corners, ok, limited]);

  const simCop = useMemo(() => {
    if (!sim?.ok || !sim.corners) return null;
    const [tl = 0, tr = 0, bl = 0, br = 0] = CORNERS.map(c => cornerKg(sim.corners[c.id]));
    const sum = tl + tr + bl + br;
    return sum > 0 ? {x: (tr + br - tl - bl)/sum, y: (bl + br - tl - tr)/sum} : null;
  }, [sim]);

  return (
    <div className={"m5-foot" + (compare ? " m5-foot--compare" : "") + (ok ? "" : " m5-foot--idle") + (large ? " m5-foot--large" : "")}>
      <div className="m5-foot__head">
        <span className="m5-foot__title">{title}</span>
        <span className={"m5-foot__badge" + (ok ? " m5-foot__badge--ok" : "")}>
          {ok ? (limited ? "測定上限" : "live") : identity?.status === "ok" ? "圧力未取得" : identity?.status === "timeout" ? "タイムアウト" : identity?.error === 0x40 ? "ADC未取得" : identity?.status === "device_error" || identity?.status === "invalid_reply" ? "通信異常" : "未検出"}
        </span>
      </div>
      <div className="m5-foot__orient">つま先</div>
      <div className="m5-foot__plate" role="img" aria-label={title + "四隅の圧力"}>
        {CORNERS.map((def) => {
          const kg = display[def.id];
          const ratio = ok ? clamp01(kg / DF9_FORCE_MAX_KG) : 0;
          return (
            <div
              key={def.id}
              className={"m5-foot__pad" + (ratio > 0.03 ? " m5-foot__pad--on" : "")}
              style={
                {
                  gridArea: def.area,
                  "--heat": heat(ratio),
                  "--ratio": String(ratio),
                } as CSSProperties
              }
            >
              <span className="m5-foot__pad-lab">{def.label}</span>
              <span className={"m5-foot__pad-kg" + (compare ? " m5-real" : "")}>{fmtKg(ok ? corners?.[def.id]?.force_kg : null)}{ok && corners?.[def.id]?.saturated ? "+" : ""}<small> kg</small></span>
              {compare && <span className="m5-foot__pad-kg m5-sim">{fmtKg(sim?.ok ? sim.corners[def.id]?.force_kg : null)}<small> kg</small></span>}
            </div>
          );
        })}
        {cop && ok ? (
          <div
            className={"m5-foot__cop" + (compare ? " m5-foot__cop--real" : "")}
            style={
              {
                left: `calc(50% + ${cop.x * 34}%)`,
                top: `calc(50% + ${cop.y * 34}%)`,
              } as CSSProperties
            }
            title={compare ? "実機 圧力中心" : "圧力中心"}
          />
        ) : null}
        {compare && simCop && <div className="m5-foot__cop m5-foot__cop--sim"
          style={{left: `calc(50% + ${simCop.x * 34}%)`, top: `calc(50% + ${simCop.y * 34}%)`}}
          title="Sim 圧力中心（推定）" />}
        <div className="m5-foot__total">
          <span>合計</span>
          <strong className={compare ? "m5-real" : undefined}>
            {limited ? "≥" : ""}{fmtKg(ok ? totalKg : null)}
            <small>kg</small>
          </strong>
          {compare && <strong className="m5-sim">{fmtKg(sim?.ok ? sim.force_kg : null)}<small>kg</small></strong>}
        </div>
      </div>
      <div className="m5-foot__orient m5-foot__orient--heel">かかと</div>
    </div>
  );
}
