import type { Ver002State, DriveCommand } from "./ver002Types";

export const RIGHT = 0x01f;
export const LEFT = 0x3e0;
export const ALL = RIGHT | LEFT;
export const channels = Array.from({length: 10}, (_, ch) => ch);
export const servoId = (ch: number) => (ch < 5 ? 11 : 16) + ch;
export const selectedChannels = (mask: number) => channels.filter(ch => mask & (1 << ch));
export const single = (mask: number) => mask > 0 && mask <= ALL && !(mask & (mask - 1));

export function compatible(s: Ver002State): boolean {
  return (s?.protocol === 19 && s.mode === (s.control_enabled ? "right_test" : "read_only")) ||
    (s?.protocol === 20 && s.mode === (s.control_enabled ? "joint_control" : "read_only"));
}

export function permitted(s: Ver002State): number {
  if (!compatible(s) || !s.linked || !s.streaming || !s.control_enabled || s.bus_state !== "ready") return 0;
  if (s.protocol === 19) return RIGHT;
  const t = s.timing;
  if (!t || t.seq !== s.seq || !Array.isArray(t.age_ms) || t.age_ms.length !== 10 ||
      !Number.isInteger(t.verified) || t.verified < 0 || t.verified > ALL) return 0;
  return t.verified;
}

export function canSelect(s: Ver002State, mask: number): boolean {
  if (!Number.isInteger(mask) || mask <= 0 || mask > ALL || (mask & permitted(s)) !== mask) return false;
  if (s.protocol === 19) return single(mask) || mask === RIGHT;
  if (s.nodes.some(n => n.kind === "servo" && n.torque === 1)) return false;
  return selectedChannels(mask).every(ch => {
    const age = s.timing?.age_ms[ch];
    return age != null && age >= 0 && age + (s.age_ms ?? Infinity) < 125;
  });
}

// One current endpoint per channel. Do not replay drags from a previous selection.
export function takeTargets(queue: Map<number, number>, mask: number, protocol: 19|20): DriveCommand | null {
  const joints = [];
  for (const [ch, deg] of queue) {
    queue.delete(ch);
    if (!Number.isInteger(ch) || ch < 0 || ch >= (protocol === 19 ? 5 : 10) ||
        !(mask & (1 << ch)) || !Number.isFinite(deg)) continue;
    if (protocol === 19) return {op:"target",ch,deg};
    joints.push({ch, deg});
  }
  if (!joints.length) return null;
  return joints.length === 1 ? {op:"target", ...joints[0]!} : {op:"targets", joints};
}
