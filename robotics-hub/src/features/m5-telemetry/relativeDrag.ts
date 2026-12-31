// PointerEvent.clientX is measured in CSS pixels (not device pixels).
export const RELATIVE_DRAG_PX_PER_DEG = 10;
const STEP_DEG = 0.5;
const STEP_PX = RELATIVE_DRAG_PX_PER_DEG * STEP_DEG;

export type RelativeDrag = {
  pointerId: number;
  startX: number;
  startDeg: number;
  lastDeg: number;
};

/** No command on contact, no absolute track mapping, no duplicate targets.
 * A hold outside the normal command range (e.g. a negative knee) must not
 * jump to a limit on a small drag. Only enter the range deliberately.
 */
export function relativeDragTarget(
  drag: RelativeDrag,
  clientX: number,
  min: number,
  max: number,
): number | null {
  if (![drag.startX, drag.startDeg, drag.lastDeg, clientX, min, max].every(Number.isFinite) || min > max) return null;
  const dx = clientX - drag.startX;
  const steps = Math.trunc(dx / STEP_PX);
  const desired = drag.startDeg + steps * STEP_DEG;
  if ((drag.lastDeg < min || drag.lastDeg > max) && (desired < min || desired > max)) {
    return null;
  }
  const target = Math.min(max, Math.max(min, desired));
  return target === drag.lastDeg ? null : target;
}
