# BipedAssembly2 — Robot Description

![BipedAssembly2](images/robot.png)

## Overview

| Property | Value |
|----------|-------|
| Total mass | 5.041 kg |
| Links | 11 |
| Joints | 10 (10 movable) |
| Assemblies | 5 |
| Root link | `base_link` |

## Table of Contents

- [Kinematic Tree](#kinematic-tree)
- [Link Properties](#link-properties)
- [Joint Properties](#joint-properties)
- [Assembly Breakdown](#assembly-breakdown)
- [Quick Start (ROS 2)](#quick-start-ros-2)
- [Files](#files)

## Kinematic Tree

```
base_link
  └─ left_hip_roll [revolute]
    L_Hip [BAKE]
      └─ left_hip_pitch [revolute]
        L_Thigh [BAKE]
          └─ left_knee_pitch [revolute]
            L_Shin [BAKE]
              └─ left_ankle_pitch [revolute]
                L_Ankle [BAKE]
                  └─ left_ankle_roll [revolute]
                    L_Foot [BAKE]
  └─ right_hip_roll [revolute]
    R_Hip [BAKE]
      └─ right_hip_pitch [revolute]
        R_Thigh [BAKE]
          └─ right_knee_pitch [revolute]
            R_Shin [BAKE]
              └─ right_ankle_pitch [revolute]
                R_Ankle [BAKE]
                  └─ right_ankle_roll [revolute]
                    R_Foot [BAKE]
```

## Link Properties

| Link | Mass (kg) | Material | Collision | Bodies |
|------|-----------|----------|-----------|--------|
| `L_Ankle` | 0.2307 | SM105BL_Equivalent_200g | box | 1 |
| `L_Foot` | 0.4430 | material | box | 1 |
| `L_Hip` | 0.0615 | material | box | 1 |
| `L_Shin` | 0.4342 | SM105BL_Equivalent_200g | box | 1 |
| `L_Thigh` | 0.6034 | SM105BL_Equivalent_200g | box | 1 |
| `R_Ankle` | 0.2307 | SM105BL_Equivalent_200g | box | 1 |
| `R_Foot` | 0.4430 | material | box | 1 |
| `R_Hip` | 0.0615 | material | box | 1 |
| `R_Shin` | 0.4342 | SM105BL_Equivalent_200g | box | 1 |
| `R_Thigh` | 0.6034 | SM105BL_Equivalent_200g | box | 1 |
| `base_link` | 1.4954 | — | box | 0 |

## Joint Properties

| Joint | Type | Parent → Child | Axis | Limits |
|-------|------|---------------|------|--------|
| `left_ankle_pitch` | revolute | `L_Shin` → `L_Ankle` | (0,0,1) | [-20.0°, 90.0°] |
| `left_ankle_roll` | revolute | `L_Ankle` → `L_Foot` | (0,0,1) | [-30.0°, 20.0°] |
| `left_hip_pitch` | revolute | `L_Hip` → `L_Thigh` | (0,0,1) | [-110.0°, 30.0°] |
| `left_hip_roll` | revolute | `base_link` → `L_Hip` | (0,0,1) | [-20.0°, 45.0°] |
| `left_knee_pitch` | revolute | `L_Thigh` → `L_Shin` | (0,0,1) | [0.0°, 130.0°] |
| `right_ankle_pitch` | revolute | `R_Shin` → `R_Ankle` | (0,0,1) | [-20.0°, 90.0°] |
| `right_ankle_roll` | revolute | `R_Ankle` → `R_Foot` | (0,0,1) | [-30.0°, 20.0°] |
| `right_hip_pitch` | revolute | `R_Hip` → `R_Thigh` | (0,0,1) | [-110.0°, 30.0°] |
| `right_hip_roll` | revolute | `base_link` → `R_Hip` | (0,0,1) | [-20.0°, 45.0°] |
| `right_knee_pitch` | revolute | `R_Thigh` → `R_Shin` | (0,0,1) | [0.0°, 130.0°] |

## Assembly Breakdown

### 100PCBA_ASM_13_ASM

- **Links**: 
- **Total mass**: 0.000 kg

### BipedAssembly2

- **Links**: base_link, L_Hip, L_Foot, R_Hip, R_Foot
- **Total mass**: 2.504 kg

### FEETECH_SM105BL

- **Links**: 
- **Total mass**: 0.000 kg

### OUTGEAR_ASM_5_ASM

- **Links**: 
- **Total mass**: 0.000 kg

### SM100_BL_ASM_159_ASM

- **Links**: L_Thigh, L_Shin, L_Ankle, R_Thigh, R_Shin, R_Ankle
- **Total mass**: 2.537 kg

## Quick Start (ROS 2)

```bash
# 1. Copy package to your ROS 2 workspace
cp -r BipedAssembly2_description ~/ros2_ws/src/

# 2. Build
cd ~/ros2_ws
colcon build --packages-select BipedAssembly2_description
source install/setup.bash

# 3. Visualize in RViz2
ros2 launch BipedAssembly2_description display.launch.py

# 4. Validate URDF structure
check_urdf install/BipedAssembly2_description/share/BipedAssembly2_description/urdf/BipedAssembly2.urdf

# 5. Print kinematic tree
urdf_to_graphviz install/BipedAssembly2_description/share/BipedAssembly2_description/urdf/BipedAssembly2.urdf
```

**Joint control**: The launch file includes `joint_state_publisher_gui` —
use the sliders to move revolute/prismatic joints in RViz2.

**Topic inspection**:
```bash
# See published joint states
ros2 topic echo /joint_states

# See robot description parameter
ros2 param get /robot_state_publisher robot_description
```

## Files

| Path | Description |
|------|-------------|
| `urdf/BipedAssembly2.urdf.xacro` | Top-level xacro (entry point) |
| `urdf/BipedAssembly2.urdf` | Flat URDF (for validation) |
| `urdf/assemblies/` | Per-assembly xacro macros |
| `meshes/` | Visual (OBJ) and collision (STL) meshes |
| `launch/display.launch.py` | Launch robot_state_publisher, RViz, and generated controllers |
| `config/joint_state.yaml` | Joint state publisher config |
| `config/ros2_controllers.yaml` | Generated ros2_control controller manager config |
| `robot_data.yaml` | Supplementary data (beyond URDF) |
| `docs/transforms.md` | Transformation matrices (KaTeX) |

## Customizing

Assemblies tagged `!dummy_` are designed to be swapped out. To replace one:

1. Create your replacement as a xacro macro with the same interface
2. Place it in `urdf/assemblies/`
3. Update the `<xacro:include>` in `urdf/BipedAssembly2.urdf.xacro`
4. Update meshes in `meshes/<your_assembly>/`

The xacro prefix system (`${prefix}`) ensures link names stay unique
when multiple instances of the same assembly are used.

---
*Generated by Fusion URDF/XACRO Exporter v3.1.2*