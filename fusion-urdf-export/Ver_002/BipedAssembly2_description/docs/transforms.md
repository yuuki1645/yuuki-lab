# Transformation Matrices - BipedAssembly2

Homogeneous transformation matrices between consecutive frames.
Convention: URDF RPY (XYZ extrinsic / ZYX intrinsic).

## Notation

### Frames

| Index | Link |
|-------|------|
| $L_{0}$ | base_link |
| $L_{1}$ | L_Hip |
| $L_{2}$ | R_Hip |
| $L_{3}$ | L_Thigh |
| $L_{4}$ | R_Thigh |
| $L_{5}$ | L_Shin |
| $L_{6}$ | R_Shin |
| $L_{7}$ | L_Ankle |
| $L_{8}$ | R_Ankle |
| $L_{9}$ | L_Foot |
| $L_{10}$ | R_Foot |

### Joint Variables

| Variable | Joint | Type | From | To |
|----------|-------|------|------|----|
| $q_{1}$ | left_hip_roll | revolute (rad) | $L_{0}$ | $L_{1}$ |
| $q_{2}$ | right_hip_roll | revolute (rad) | $L_{0}$ | $L_{2}$ |
| $q_{3}$ | left_hip_pitch | revolute (rad) | $L_{1}$ | $L_{3}$ |
| $q_{4}$ | right_hip_pitch | revolute (rad) | $L_{2}$ | $L_{4}$ |
| $q_{5}$ | left_knee_pitch | revolute (rad) | $L_{3}$ | $L_{5}$ |
| $q_{6}$ | right_knee_pitch | revolute (rad) | $L_{4}$ | $L_{6}$ |
| $q_{7}$ | left_ankle_pitch | revolute (rad) | $L_{5}$ | $L_{7}$ |
| $q_{8}$ | right_ankle_pitch | revolute (rad) | $L_{6}$ | $L_{8}$ |
| $q_{9}$ | left_ankle_roll | revolute (rad) | $L_{7}$ | $L_{9}$ |
| $q_{10}$ | right_ankle_roll | revolute (rad) | $L_{8}$ | $L_{10}$ |

Shorthand: $c_i = \cos(q_i)$, $s_i = \sin(q_i)$

### Kinematic Tree

```
L0: base_link
  |-- [revolute] left_hip_roll (q1)
  |   L1: L_Hip
  |     +-- [revolute] left_hip_pitch (q3)
  |         L3: L_Thigh
  |           +-- [revolute] left_knee_pitch (q5)
  |               L5: L_Shin
  |                 +-- [revolute] left_ankle_pitch (q7)
  |                     L7: L_Ankle
  |                       +-- [revolute] left_ankle_roll (q9)
  |                           L9: L_Foot
  +-- [revolute] right_hip_roll (q2)
      L2: R_Hip
        +-- [revolute] right_hip_pitch (q4)
            L4: R_Thigh
              +-- [revolute] right_knee_pitch (q6)
                  L6: R_Shin
                    +-- [revolute] right_ankle_pitch (q8)
                        L8: R_Ankle
                          +-- [revolute] right_ankle_roll (q10)
                              L10: R_Foot
```

## Transforms

## left_hip_roll

$L_{0}$ **base_link** -> $L_{1}$ **L_Hip** (revolute)
  Variable: $q_{1}$

- **origin xyz**: (0.0265, 0.025, -0.05195) m
- **origin rpy**: (1.570796, 0, 1.570796) rad
- **axis**: (0, 0, 1)
- **limits**: [-0.349066, 0.785398] rad ([-20deg, 45deg])

### Local Transform

$T^{0}_{1}(q_{1}) = T_{fixed} \cdot R_{axis}(q_{1})$ where:

$$
T_{fixed} = \begin{bmatrix}
0 & 0 & 1 & 0.0265 \\
1 & 0 & 0 & 0.025 \\
0 & 1 & 0 & -0.05195 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{1}) = \begin{bmatrix}
c_{1} & -s_{1} & 0 & 0 \\
s_{1} & c_{1} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## right_hip_roll

$L_{0}$ **base_link** -> $L_{2}$ **R_Hip** (revolute)
  Variable: $q_{2}$

- **origin xyz**: (0.0265, -0.185, -0.05195) m
- **origin rpy**: (-1.570796, 0, 1.570796) rad
- **axis**: (0, 0, 1)
- **limits**: [-0.349066, 0.785398] rad ([-20deg, 45deg])

### Local Transform

$T^{0}_{2}(q_{2}) = T_{fixed} \cdot R_{axis}(q_{2})$ where:

$$
T_{fixed} = \begin{bmatrix}
0 & 0 & -1 & 0.0265 \\
1 & 0 & 0 & -0.185 \\
0 & -1 & 0 & -0.05195 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{2}) = \begin{bmatrix}
c_{2} & -s_{2} & 0 & 0 \\
s_{2} & c_{2} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## left_hip_pitch

$L_{1}$ **L_Hip** -> $L_{3}$ **L_Thigh** (revolute)
  Variable: $q_{3}$

- **origin xyz**: (-0.0265, -0.064, -0.0265) m
- **origin rpy**: (0, -1.570796, 0) rad
- **axis**: (0, 0, 1)
- **limits**: [-0.523599, 1.919862] rad ([-30deg, 110deg])

### Local Transform

$T^{1}_{3}(q_{3}) = T_{fixed} \cdot R_{axis}(q_{3})$ where:

$$
T_{fixed} = \begin{bmatrix}
0 & 0 & -1 & -0.0265 \\
0 & 1 & 0 & -0.064 \\
1 & 0 & 0 & -0.0265 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{3}) = \begin{bmatrix}
c_{3} & -s_{3} & 0 & 0 \\
s_{3} & c_{3} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## right_hip_pitch

$L_{2}$ **R_Hip** -> $L_{4}$ **R_Thigh** (revolute)
  Variable: $q_{4}$

- **origin xyz**: (-0.0265, 0.064, 0.0265) m
- **origin rpy**: (-3.141593, 1.570796, 0) rad
- **axis**: (0, 0, 1)
- **limits**: [-0.523599, 1.919862] rad ([-30deg, 110deg])

### Local Transform

$T^{2}_{4}(q_{4}) = T_{fixed} \cdot R_{axis}(q_{4})$ where:

$$
T_{fixed} = \begin{bmatrix}
0 & 0 & -1 & -0.0265 \\
0 & -1 & 0 & 0.064 \\
-1 & 0 & 0 & 0.0265 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{4}) = \begin{bmatrix}
c_{4} & -s_{4} & 0 & 0 \\
s_{4} & c_{4} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## left_knee_pitch

$L_{3}$ **L_Thigh** -> $L_{5}$ **L_Shin** (revolute)
  Variable: $q_{5}$

- **origin xyz**: (0, -0.3027, 0) m
- **origin rpy**: (3.141593, 0, 0) rad
- **axis**: (0, 0, 1)
- **limits**: [0, 2.268928] rad ([0deg, 130deg])

### Local Transform

$T^{3}_{5}(q_{5}) = T_{fixed} \cdot R_{axis}(q_{5})$ where:

$$
T_{fixed} = \begin{bmatrix}
1 & 0 & 0 & 0 \\
0 & -1 & 0 & -0.3027 \\
0 & 0 & -1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{5}) = \begin{bmatrix}
c_{5} & -s_{5} & 0 & 0 \\
s_{5} & c_{5} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## right_knee_pitch

$L_{4}$ **R_Thigh** -> $L_{6}$ **R_Shin** (revolute)
  Variable: $q_{6}$

- **origin xyz**: (0, -0.3027, 0) m
- **origin rpy**: (3.141593, 0, 0) rad
- **axis**: (0, 0, 1)
- **limits**: [0, 2.268928] rad ([0deg, 130deg])

### Local Transform

$T^{4}_{6}(q_{6}) = T_{fixed} \cdot R_{axis}(q_{6})$ where:

$$
T_{fixed} = \begin{bmatrix}
1 & 0 & 0 & 0 \\
0 & -1 & 0 & -0.3027 \\
0 & 0 & -1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{6}) = \begin{bmatrix}
c_{6} & -s_{6} & 0 & 0 \\
s_{6} & c_{6} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## left_ankle_pitch

$L_{5}$ **L_Shin** -> $L_{7}$ **L_Ankle** (revolute)
  Variable: $q_{7}$

- **origin xyz**: (0, 0.28985, 0) m
- **origin rpy**: (-3.141593, 0, 0) rad
- **axis**: (0, 0, 1)
- **limits**: [-1.570796, 0.349066] rad ([-90deg, 20deg])

### Local Transform

$T^{5}_{7}(q_{7}) = T_{fixed} \cdot R_{axis}(q_{7})$ where:

$$
T_{fixed} = \begin{bmatrix}
1 & 0 & 0 & 0 \\
0 & -1 & 0 & 0.28985 \\
0 & 0 & -1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{7}) = \begin{bmatrix}
c_{7} & -s_{7} & 0 & 0 \\
s_{7} & c_{7} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## right_ankle_pitch

$L_{6}$ **R_Shin** -> $L_{8}$ **R_Ankle** (revolute)
  Variable: $q_{8}$

- **origin xyz**: (0, 0.28985, 0) m
- **origin rpy**: (-3.141593, 0, 0) rad
- **axis**: (0, 0, 1)
- **limits**: [-1.570796, 0.349066] rad ([-90deg, 20deg])

### Local Transform

$T^{6}_{8}(q_{8}) = T_{fixed} \cdot R_{axis}(q_{8})$ where:

$$
T_{fixed} = \begin{bmatrix}
1 & 0 & 0 & 0 \\
0 & -1 & 0 & 0.28985 \\
0 & 0 & -1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{8}) = \begin{bmatrix}
c_{8} & -s_{8} & 0 & 0 \\
s_{8} & c_{8} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## left_ankle_roll

$L_{7}$ **L_Ankle** -> $L_{9}$ **L_Foot** (revolute)
  Variable: $q_{9}$

- **origin xyz**: (0.0265, -0.07685, -0.0265) m
- **origin rpy**: (0, 1.570796, 0) rad
- **axis**: (0, 0, 1)
- **limits**: [-0.523599, 0.349066] rad ([-30deg, 20deg])

### Local Transform

$T^{7}_{9}(q_{9}) = T_{fixed} \cdot R_{axis}(q_{9})$ where:

$$
T_{fixed} = \begin{bmatrix}
0 & 0 & 1 & 0.0265 \\
0 & 1 & 0 & -0.07685 \\
-1 & 0 & 0 & -0.0265 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{9}) = \begin{bmatrix}
c_{9} & -s_{9} & 0 & 0 \\
s_{9} & c_{9} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## right_ankle_roll

$L_{8}$ **R_Ankle** -> $L_{10}$ **R_Foot** (revolute)
  Variable: $q_{10}$

- **origin xyz**: (0.0265, -0.07685, -0.0265) m
- **origin rpy**: (3.141593, 1.570796, 0) rad
- **axis**: (0, 0, 1)
- **limits**: [-0.523599, 0.349066] rad ([-30deg, 20deg])

### Local Transform

$T^{8}_{10}(q_{10}) = T_{fixed} \cdot R_{axis}(q_{10})$ where:

$$
T_{fixed} = \begin{bmatrix}
0 & 0 & -1 & 0.0265 \\
0 & -1 & 0 & -0.07685 \\
-1 & 0 & 0 & -0.0265 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

$$
R_{axis}(q_{10}) = \begin{bmatrix}
c_{10} & -s_{10} & 0 & 0 \\
s_{10} & c_{10} & 0 & 0 \\
0 & 0 & 1 & 0 \\
0 & 0 & 0 & 1 \\
\end{bmatrix}
$$

---

## Global Transform Chains

Transform from root $L_0$ to any link, as product of local transforms along the kinematic chain.

$$T^{0}_{3} = T^{0}_{1}(q_{1}) \cdot T^{1}_{3}(q_{3})\quad (L_0 \to L_{3}: \text{L_Thigh})$$

$$T^{0}_{4} = T^{0}_{2}(q_{2}) \cdot T^{2}_{4}(q_{4})\quad (L_0 \to L_{4}: \text{R_Thigh})$$

$$T^{0}_{5} = T^{0}_{1}(q_{1}) \cdot T^{1}_{3}(q_{3}) \cdot T^{3}_{5}(q_{5})\quad (L_0 \to L_{5}: \text{L_Shin})$$

$$T^{0}_{6} = T^{0}_{2}(q_{2}) \cdot T^{2}_{4}(q_{4}) \cdot T^{4}_{6}(q_{6})\quad (L_0 \to L_{6}: \text{R_Shin})$$

$$T^{0}_{7} = T^{0}_{1}(q_{1}) \cdot T^{1}_{3}(q_{3}) \cdot T^{3}_{5}(q_{5}) \cdot T^{5}_{7}(q_{7})\quad (L_0 \to L_{7}: \text{L_Ankle})$$

$$T^{0}_{8} = T^{0}_{2}(q_{2}) \cdot T^{2}_{4}(q_{4}) \cdot T^{4}_{6}(q_{6}) \cdot T^{6}_{8}(q_{8})\quad (L_0 \to L_{8}: \text{R_Ankle})$$

$$T^{0}_{9} = T^{0}_{1}(q_{1}) \cdot T^{1}_{3}(q_{3}) \cdot T^{3}_{5}(q_{5}) \cdot T^{5}_{7}(q_{7}) \cdot T^{7}_{9}(q_{9})\quad (L_0 \to L_{9}: \text{L_Foot})$$

$$T^{0}_{10} = T^{0}_{2}(q_{2}) \cdot T^{2}_{4}(q_{4}) \cdot T^{4}_{6}(q_{6}) \cdot T^{6}_{8}(q_{8}) \cdot T^{8}_{10}(q_{10})\quad (L_0 \to L_{10}: \text{R_Foot})$$

