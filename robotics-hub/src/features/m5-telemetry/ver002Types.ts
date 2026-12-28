/** v16 bridge event. Positions are uncalibrated servo counts, not URDF angles. */
export type Ver002Node = {
  id: number;
  kind: "servo" | "foot";
  ch: number;
  name: string;
  status: "ok" | "timeout" | "device_error" | "invalid_reply" | "unknown";
  error: number | null;
  raw: number | null;
  delta_deg: number | null;
};

export type Ver002State = {
  protocol: 16;
  mode: "read_only";
  session: string;
  port: string;
  usb_open: boolean;
  linked: boolean;
  streaming: boolean;
  bus_state: "ready" | "grove_error" | "checksum_error" | null;
  rtt_ms: number | null;
  seq: number | null;
  uptime_ms: number | null;
  period_us: number | null;
  scan_us: number | null;
  age_ms: number | null;
  tx_drops: number | null;
  rx_gaps: number;
  duplicates: number;
  crc_errors: number;
  header_errors: number;
  invalid_payloads: number;
  dropped_bytes: number;
  found: number | null;
  expected: number;
  nodes: Ver002Node[];
  error: string | null;
};

export type Ver002History = { session: string; seq: number; nodes: Ver002Node[] };

/** One history sample per complete RS485 sweep, not per Socket.IO update. */
export function appendVer002History(
  previous: (Ver002History | null)[], state: Ver002State
): (Ver002History | null)[] {
  if (!state.streaming || state.seq === null) return [];
  const sample = { session: state.session, seq: state.seq, nodes: state.nodes };
  const last = previous[previous.length - 1];
  if (!last || last.session !== state.session) return [sample];
  const delta = (sample.seq - last.seq) >>> 0;
  if (delta === 0 || delta >= 0x80000000) return previous;
  return [...previous, ...(delta > 1 ? [null] : []), sample].slice(-160);
}
