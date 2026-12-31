"""Configure contact reporting on the spawned Ver_002 source before cloning."""


def enable_foot_reports(root, foot_names):
    from pxr import Usd, UsdPhysics

    from isaaclab.sim.schemas.schemas import activate_contact_sensors

    if not root or not root.IsValid():
        raise RuntimeError("Ver_002 URDF spawn returned no valid source prim")
    # Match ContactSensor's traversal: instance proxies are not editable bodies.
    bodies = [prim for prim in Usd.PrimRange(root) if prim.HasAPI(UsdPhysics.RigidBodyAPI)]
    print(f"[Ver_002] Rigid bodies found: {len(bodies)} source={root.GetPath()}", flush=True)
    feet = {}
    for name in foot_names:
        matches = [prim for prim in bodies if prim.GetName() == name]
        if len(matches) != 1:
            paths = [str(prim.GetPath()) for prim in bodies]
            raise RuntimeError(f"Expected one rigid {name}, found {len(matches)}. Rigid paths: {paths}")
        feet[name] = matches[0]

    for name, prim in feet.items():
        path = str(prim.GetPath())
        print(f"[Ver_002] Contact reporter target: {path}", flush=True)
        # Start on each rigid foot. Whole-robot activation can stop at the first rigid ancestor.
        activate_contact_sensors(path, threshold=0.0, stage=root.GetStage())
        if "PhysxContactReportAPI" not in prim.GetAppliedSchemas():
            raise RuntimeError(f"PhysxContactReportAPI missing after activation: {path}")
        print(f"[Ver_002] Contact reporter enabled: {name} {path}", flush=True)

    # The sensor matches leaf names even on non-rigid prims with a stale report API.
    reported = [
        str(prim.GetPath())
        for prim in Usd.PrimRange(root)
        if prim.GetName() in feet and "PhysxContactReportAPI" in prim.GetAppliedSchemas()
    ]
    if sorted(reported) != sorted(str(prim.GetPath()) for prim in feet.values()):
        raise RuntimeError(f"Unexpected foot contact reporter paths: {reported}")
    print(f"[Ver_002] Contact reporter count: {len(reported)}", flush=True)
