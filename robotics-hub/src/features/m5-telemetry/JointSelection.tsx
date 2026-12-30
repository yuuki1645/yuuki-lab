import { ALL, LEFT, RIGHT, servoId, selectedChannels } from "./jointControlRules";
import { legJoint, LEG_ROWS } from "./rightLeg";
import type { Ver002Node } from "./ver002Types";

export function jointName(ch: number) {
  return legJoint(ch < 5 ? "right" : "left", ch % 5).label;
}

export function jointList(mask: number) {
  return selectedChannels(mask).map(ch => jointName(ch) + " (ID " + servoId(ch) + ")").join("、");
}

type Props = {
  mask: number;
  allowed: number;
  locked: boolean;
  nodes: Ver002Node[];
  change: (mask: number) => void;
};

export function JointSelection({mask, allowed, locked, nodes, change}: Props) {
  return <fieldset className="m5-joints" disabled={locked}>
    <legend>操作対象 · {selectedChannels(mask).length} 軸</legend>
    <div className="m5__toolbar">
      {([["右脚", RIGHT], ["左脚", LEFT], ["両脚", ALL], ["選択解除", 0]] as const).map(([label, bits]) =>
        <button type="button" key={bits} className="m5__btn" disabled={(allowed & bits) !== bits}
          onClick={() => change(bits)}>{label}</button>)}
    </div>
    <div className="m5-joints__grid">
      {LEG_ROWS.flatMap((_, row) => [row + 5, row].map(ch => {
        const bit = 1 << ch;
        const node = nodes.find(n => n.kind === "servo" && n.ch === ch);
        const torque = node?.status === "ok" ? node.torque : null;
        return <label key={ch} className={mask & bit ? "is-selected" : ""}>
          <input type="checkbox" disabled={!(allowed & bit)} checked={Boolean(mask & bit)}
            onChange={() => change(mask ^ bit)} />
          <span>{jointName(ch)} <small>ID {servoId(ch)}</small></span>
          <small>{!(allowed & bit) ? "未許可" : torque === 1 ? "ON" : torque === 0 ? "OFF" : "未取得"}</small>
        </label>;
      }))}
    </div>
  </fieldset>;
}
