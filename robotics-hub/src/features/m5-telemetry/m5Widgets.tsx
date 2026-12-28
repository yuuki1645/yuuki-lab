/**
 * M5 系ページの小物。実機テレメトリで共有する。
 */

/** 配列の安全な添字アクセス（欠測は undefined） */
export function at<T>(xs: T[] | undefined, i: number): T | undefined {
  return xs && i >= 0 && i < xs.length ? xs[i] : undefined;
}

/** 数値 + 単位。桁を揃えるため整数部を左スペース埋めする */
export function fmt(v: number | null | undefined, unit: string): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return `— ${unit}`;
  return `${v.toFixed(2).padStart(8, " ")} ${unit}`;
}

/** µs を ms 表示に */
export function fmtMs(us: number | undefined): string {
  if (typeof us !== "number" || !Number.isFinite(us)) return "— ms";
  return `${(us / 1000).toFixed(1).padStart(6, " ")} ms`;
}

export function Metric({
  title,
  text,
  color,
  large,
}: {
  title: string;
  text: string;
  color: string;
  large?: boolean;
}) {
  return (
    <div className={"m5__metric" + (large ? " m5__metric--large" : "")}>
      <span>{title}</span>
      <strong style={{ color }}>{text}</strong>
    </div>
  );
}

