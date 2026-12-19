"""Kit UI. Callbacks queue requests, never mutate the stage during a draw."""
from collections import deque
import numpy as np

from hub_link import joint_names


class Panel:
    def __init__(self):
        import omni.ui as ui
        self.actions = deque()
        self.window = ui.Window("Yuuki Lab", width=390, height=550, flags=ui.WINDOW_FLAGS_NO_CLOSE)

        def button(label, action):
            ui.Button(label, clicked_fn=lambda: self.actions.append(action))

        with self.window.frame:
            with ui.VStack(spacing=6, height=0):
                self.mode = ui.Label("PR1_centered  /  Starting", height=22)
                with ui.HStack(height=32, spacing=5):
                    button("Play / Pause", "pause")
                    button("Reset", "reset")
                    button("Fixed / Free", "switch")
                self.pose = ui.Label("Initial pose: Upright", height=20)
                with ui.HStack(height=28, spacing=5):
                    button("Upright", "upright")
                    button("Crouch", "crouch")
                    button("Saved", "load")
                with ui.HStack(height=28, spacing=5):
                    button("Save measured as initial", "capture")
                    button("Overlays on / off", "overlay")
                self.status = ui.Label("Select pose, then Reset", height=28, word_wrap=True)
                ui.Separator(height=6)
                self.base = ui.Label("", height=19)
                self.com = ui.Label("", height=19)
                self.load = ui.Label("", height=19)
                ui.Label("Drive torque  /  N m       red >= 98% of URDF limit", height=22)
                self.rows = []
                for name in joint_names():
                    with ui.HStack(height=20, spacing=4):
                        ui.Label(name, width=155)
                        bar = ui.ProgressBar()
                        value = ui.Label("--", width=55)
                        self.rows.append((bar, value))

    def update(self, xyz, velocity, com, forces, effort, limits):
        self.base.text = f"Base Z   {xyz[2]:.3f} m      Speed   {np.linalg.norm(velocity):.3f} m/s"
        self.com.text = "CoM  (m)     " + "    ".join(f"{x:+.3f}" for x in com)
        self.load.text = ("Ground normal   L / R   unavailable" if forces is None else
                          f"Ground normal   L {forces[0]:.1f} N     R {forces[1]:.1f} N")
        for (bar, label), v, limit in zip(self.rows, effort, limits):
            ratio = 0. if v is None else abs(v) / limit
            bar.model.set_value(float(min(1., ratio)))
            label.text = "--" if v is None else f"{v:+.2f}"
            label.set_style({"color": 0xff5050ff if ratio >= .98 else 0xffeeeeee})


def hull(points):
    """Convex hull of actual loaded foot contacts, projected onto the floor."""
    pts = sorted(set((float(x), float(y)) for x, y, _ in points))
    if len(pts) < 3:
        return []
    def chain(seq):
        out = []
        for x, y in seq:
            while len(out) >= 2:
                (a, b), (c, d) = out[-2:]
                if (c-a)*(y-b) > (d-b)*(x-a):
                    break
                out.pop()
            out.append((x, y))
        return out
    ring = chain(pts)[:-1] + chain(reversed(pts))[:-1]
    return [(x, y, .004) for x, y in ring] if len(ring) >= 3 else []


def pressure(data):
    normal, positions, _, _, counts, starts = (t.numpy() for t in data)
    start = int(starts.flat[0])
    stop = start + int(counts.flat[0])
    values = np.abs(normal.reshape(-1)[start:stop])
    points = positions[start:stop]
    active = values > .001
    return float(values[active].sum()), points[active], values[active]


class Overlays:
    def __init__(self, stage, dt):
        from pxr import UsdPhysics
        self.dt = dt
        self.draw = self.feet = None
        self.visible = True
        try:
            from isaacsim.util.debug_draw import _debug_draw
            self.draw = _debug_draw.acquire_debug_draw_interface()
        except Exception as exc:
            print("Debug draw unavailable:", exc)
        try:
            from isaacsim.core.experimental.prims import RigidPrim
            paths = {str(p.GetName()): str(p.GetPath()) for p in stage.Traverse()
                     if p.HasAPI(UsdPhysics.RigidBodyAPI)}
            self.feet = [RigidPrim(paths[name], contact_filter_paths=["/World/ground"],
                                   max_contact_count=64) for name in ("L_Foot", "R_Foot")]
        except Exception as exc:
            print("Foot contacts unavailable:", exc)

    def clear(self):
        if self.draw is not None:
            self.draw.clear_lines()
            self.draw.clear_points()

    def render(self, com, pivots, effort, limits):
        contacts = None
        if self.feet:
            try:
                contacts = [pressure(foot.get_contact_force_data(dt=self.dt)) for foot in self.feet]
            except Exception as exc:
                print("Foot contacts unavailable:", exc)
                self.feet = None
        loads = None if contacts is None else [foot[0] for foot in contacts]
        if self.draw is None or not self.visible:
            return loads
        try:
            self._paint(com, pivots, effort, limits, contacts)
        except Exception as exc:
            print("Debug draw unavailable:", exc)
            self.draw = None
        return loads

    def _paint(self, com, pivots, effort, limits, contacts):
        self.clear()
        gold, red = (1., .65, .05, 1.), (1., .06, .06, 1.)
        green, blue = (.1, 1., .45, 1.), (.05, .6, 1., 1.)
        points = [com.tolist(), [float(com[0]), float(com[1]), .005]]
        lines = [(points[0], points[1], gold)]
        for p, v, cap in zip(pivots, effort, limits):
            if v is not None and abs(v) >= .98 * cap:
                points.append(p.tolist())
        self.draw.draw_points(points, [gold, gold]+[red]*(len(points)-2), [14.]*len(points))
        if contacts:
            ring = hull([p for _, pts, _ in contacts for p in pts])
            lines.extend((a, b, green) for a, b in zip(ring, ring[1:]+ring[:1]))
            for force, pts, weights in contacts:
                if force <= 0:
                    continue
                x, y, _ = np.average(pts, weights=weights, axis=0).tolist()
                z = min(.6, force * .005)
                tip = (x, y, z)
                lines.append(((x, y, 0.), tip, blue))
                for sign in (-1, 1):
                    h = min(.025, z*.25)
                    lines.append((tip, (x+sign*h, y, z-h), blue))
        a, b, colors = zip(*lines)
        self.draw.draw_lines(list(a), list(b), list(colors), [3.]*len(lines))
