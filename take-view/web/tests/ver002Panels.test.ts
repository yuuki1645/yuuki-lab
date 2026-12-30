import { expect, it } from "vitest";
import { comparePanels, jointPanels, SM_METRICS } from "../src/features/lab/analysis/panels";

const names = Array.from({ length: 10 }, (_, i) => "axis" + i);

it("compares every SM105BL metric on all ten channels alongside both feet", () => {
  for (const { id } of SM_METRICS) {
    const panels = comparePanels(id, {}, names, true);
    expect(panels[0].lines.map(line => line.key)).toEqual(names.map((_, i) => "j" + i + "." + id));
    expect(panels.find(p => p.id === "torqueMap")?.states).toHaveLength(10);
    expect(panels.map(p => p.id)).toEqual(expect.arrayContaining(["foot", "balance", "cop", "bus"]));
  }
});

it("keeps new sensor channels out of existing non-Ver_002 plots", () => {
  for (const panels of [comparePanels("corr", {}, names), jointPanels(0, {}, null, false)]) {
    expect(panels.flatMap(p => p.lines.map(l => l.key))).not.toContain("sys.load_kg");
    expect(panels.some(p => ["torqueMap", "balance", "bus"].includes(p.id))).toBe(false);
  }
});
