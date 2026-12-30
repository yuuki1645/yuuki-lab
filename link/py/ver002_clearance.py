"""Preflight mirror of core-rt/src/ver002/leg_clearance.hpp (mm, radians)."""
from math import cos, sin, pi

MIN_GAP = 8


def _reach(pose):
    roll, hip, knee, ankle, foot = pose
    def add(a, b):
        return (a[0]+b[0], a[1]+b[1])

    def extent(span):
        return max(abs(span[0]), abs(span[1]))

    shin = add(hip, knee)
    heel = add(shin, ankle)
    knee_z = 64 + 303*cos(min(pi, extent(hip)))
    heel_z = knee_z + 290*cos(min(pi, extent(shin)))
    sole_z = heel_z + 77*cos(min(pi, extent(heel))) - 255*sin(min(pi/2, extent(heel))) - 92
    up = max(0, -min(sole_z, min(knee_z, heel_z)-55))
    width = min(92, 85 + 35*sin(min(pi/2, extent(foot))))
    return width + max(1000*sin(max(0, -roll[0])), up*sin(max(0, roll[1])))


def path_error(sample, changes):
    drive = sample["drive"]
    pose = [None]*10
    for ch in (0,5,1,2,3,4,6,7,8,9):
        n = sample["nodes"][ch]
        if n["status"] != "ok" or n["raw"] is None or n["servo_status"]:
            return f'ID {n["id"]} の姿勢未取得。両脚の間隔を確認できません'
        values = [n["raw"]]
        if drive["mask"] & (1 << ch):
            if n["goal_deg"] is None:
                return f'ID {n["id"]} の保持位置未取得'
            values.extend([n["goal_raw"], changes.get(ch, drive["targets"][ch])])
        pose[ch] = tuple((bound(values)-2048)*pi/2048 for bound in (min, max))
        if ch == 5:
            rolls = [max(map(abs, pose[i])) for i in (0, 5)]
            if max(rolls) >= pi/2:
                return "股関節ロールの姿勢を確認してください"
            if 210 - 2*92 - 1000*sum(rolls) >= MIN_GAP:
                return None
    gap = 210 - _reach(pose[:5]) - _reach(pose[5:])
    if gap < MIN_GAP:
        return f"左右脚の干渉のおそれ · 推定間隔の下限 {gap:.1f} mm（必要 {MIN_GAP} mm）"
    return None
