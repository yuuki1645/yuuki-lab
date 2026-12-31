"""Ver_002 PhysX defaults and diagnostics. No global PhysX configuration changes."""

import copy


def ver002_sim_cfg(inherited):
    """Keep the inherited timing, materials and solver parameters local to this task."""
    sim = copy.deepcopy(inherited)
    if sim.physics is None:
        from isaaclab_physx.physics.physx_manager_cfg import PhysxCfg

        sim.physics = PhysxCfg()
    if getattr(sim.physics, "solver_type", None) != 1:
        raise RuntimeError("Ver_002 requires PhysX TGS (solver_type=1)")
    sim.physics.enable_external_forces_every_iteration = True
    return sim


def verify_tgs_stage(stage, sim):
    """Check what Kit actually authored, including when no CLI override was supplied."""
    scene = stage.GetPrimAtPath(sim.physics_prim_path)
    solver = scene.GetAttribute("physxScene:solverType").Get()
    flag = scene.GetAttribute("physxScene:enableExternalForcesEveryIteration").Get()
    expected = sim.physics.enable_external_forces_every_iteration
    if solver != "TGS" or flag != expected:
        raise RuntimeError(f"Expected TGS external forces={expected}, USD solver={solver} flag={flag}")
    print(f"[Ver_002] solver={solver} enable_external_forces_every_iteration={flag}", flush=True)
    return flag
