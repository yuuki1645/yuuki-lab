# ロボットのスペック

以下は旧機体の外観・混在サーボ構成の記録です。Ver_002 は全10軸 SM105BL。現行の配線と確定 ID は [ver002_wiring.md](ver002_wiring.md) を参照してください。

## 正面

<img src="images/robot_front.jpg" alt="ロボット正面" width="300">

### 白いカゴのサイズ

| 項目 | スペック |
|-----|-----|
| 幅 | 28 cm |
| 高さ | 14.5 cm |
| 奥行き | 18 cm |
| 重量 | ？ |

## 背面

<img src="images/robot_back.jpg" alt="ロボット背面" width="300">

## 側面（左から）

<img src="images/robot_left.jpg" alt="ロボット背面" width="300">

### 腿と脛のアルミフレーム

全てサイズが同じ。  
腿の両側に1枚ずつ。  
脛の両側に1枚ずつ。  
両脚で合計8枚。

↓ アルミ板1枚のサイズ・重量

| 項目 | スペック |
|-----|-----|
| 幅 | 4 cm |
| 長さ | 20 cm |
| 厚さ | 3 mm |
| 重量 | 63 g |

## 膝から下

<img src="images/robot_knee_back.jpg" alt="ロボット膝下" width="300">

### 足裏アルミ板のサイズ・重量

| 項目 | スペック |
|-----|-----|
| 幅 | 17 cm |
| 長さ | 30 cm |
| 厚さ | 2 mm |
| 重量 | 271 g |

## 設計図

<img src="images/leg_servo_layout.jpg" alt="ロボット設計図" width="600">

<img src="images/biped_lower_body_structure.jpg" alt="ロボット設計図寸法付き" width="600">

## 設計図2（シミュレーション用・バランス棒付き）

<img src="images/balance_control_bar_on_basket.jpg" alt="ロボット設計図" width="600">

## 使用しているサーボ

<img src="images/150kg_servo.jpg" alt="150kg サーボ" width="300">

片脚は5関節です。股ロール、股ピッチ、かかとロールが RDS51150 です。ひざとかかとピッチは SM105BL です。両脚で RDS51150 が6個、SM105BL が4個です。中立とプラスの向きは [joint_angles.md](joint_angles.md) にあります。

↓ RDS51150 のサイズ・重量

| 項目 | スペック |
|-----|-----|
| 幅 |  65mm |
| 高さ | 48 mm |
| 厚さ | 30 mm |
| 重量 | 180 g |

## 使用しているバッテリー

<img src="images/3s_lipo_battery.jpg" alt="3セル・リポバッテリー" width="300">

左右腿、左右脛の合計4箇所のバッテリーホルダーに1本ずつ、合計4本搭載。  
全て3Sリポバッテリー。4500mAh 60C。

↓ リポバッテリーのサイズ・重量

| 項目 | スペック |
|-----|-----|
| 幅 | 4 cm |
| 長さ | 13 cm |
| 厚さ | 24 mm |
| 重量 | 302 g |