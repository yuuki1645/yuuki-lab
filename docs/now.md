# いまの方針

等身大二足の現行だけを書く。関節の中立とプラスの向きは [joint_angles.md](joint_angles.md)。寸法と重量は [robot_spec.md](robot_spec.md)。手順の入口は [isaac-lab/README.md](../isaac-lab/README.md)。

意味を変えるときは、このページと、ページが指しているコードを同じ変更で直す。数値の表はここへ写さない。

## 新機体 Ver_002（2026-12-31）

全10軸 SM105BL の新機体を Isaac Lab に追加する。既存シミュレーション実験のタスク・URDF・ログは維持するが、新機体の実機コードとしては残さない。
新機体用 Gym ID は `YuukiLab-BipedWalk-Ver002-v0` と `YuukiLab-BipedWalk-Ver002-Play-v0`。
機体設定は [ver002_model.json](../config/ver002_model.json)。形状は `fusion-urdf-export/Ver_002/BipedAssembly2_v14/BipedAssembly2_description/urdf/BipedAssembly2.urdf`。
Fusion の骨盤原点と関節方向を保持し、足裏寸法と座標を衝突 STL とゼロ姿勢から測る。
全軸 4.9 N·m / 6.3 rad/s、可動範囲と PD は暫定。ログは `yuuki_biped_walk_ver002_v14` に分離する。
Hub 手動操作は [BipedAssembly2_v14](../isaac-sim/README.md) を使用。CoreS3 の方策は未対応。実機に出す前に新機体として検証する。
起動手順は [isaac-lab/README.md](../isaac-lab/README.md#ver_002新機体)。
Isaac Sim/実機での検証や学習結果とは区別し、まず新機体で短い物理起動テストを行う。

## Ver_002 実機（2026-12-28）

CoreS3 が U094 1 台を介して 12 機器を直接制御する単一 RS485 バス。確定 ID と配線の正本は [ver002_wiring.md](ver002_wiring.md)。新しい `core-rt` の既定 `ver002` は読み取り専用の SM105BL 一括フィードバックと足裏の ID 疎通・4点荷重、および [USB ver 19 の Hub 表示と記録](ver002_usb.md)。旧 CAN/PWM・校正・中継 ATOM のコードは削除する。全軸2048=0°、増加方向は Fusion と一致する取り付けを前提とする。足裏の左右ファームは `atom-foot` にあり、5V ADS1115 の4点電圧をFT-SCSで読み出せる。右ID19の [電圧・RS485診断](ver002_foot_voltage.md) は `core-rt:foot-voltage-test` で行う（右脚位置READと足PING/識別/電圧・LCD表示、駆動指令なし）。右脚の初期動作確認は明示有効化でのみ許可する。歩行、左脚駆動、足圧の実機校正は別途実装・確認する。

## 既存シミュレーション（既存実験の記録）

学習は Isaac Lab の `YuukiLab-BipedWalk-v0`、再生は `YuukiLab-BipedWalk-Play-v0`。仕様は `isaac-lab/source/yuuki_isaac_lab/yuuki_isaac_lab/tasks/manager_based/biped_walk/biped_walk_env_cfg.py`。

機体は `yuuki_legs_cfg.py` の `FUSION_LEGS_CFG`。機体設定は [ver002_model.json](../config/ver002_model.json)。形状は `fusion-urdf-export/BipedAssembly_description/urdf/BipedAssembly.urdf`。カゴは地面に固定しない。自己衝突は切る。股のホーンと骨盤が重なって跳ねるため。

書き出した URDF は手で直さない。角度、軸、トルク、速度は `fusion2URDF/core/yuuki_joint_names.py` の `apply_yuuki_servo_limits` が次の書き出しで入れる。ディスク上の `effort` と `velocity` が初期値のままでも、学習のアクチュエータ設定が先に効く。

チェックポイントは、起動したディレクトリの `logs/rsl_rl/yuuki_biped_walk/`。これまでの Fusion 学習はリポジトリ直下にある。

学習と再生は、リポジトリ外の Isaac Lab 3 の `isaaclab.bat` で起動する。conda の Python は使わない。

## 箱モデルと以前の実験

`robot_description/yuuki_biped.urdf` と `YUUKI_LEGS_CFG` は、手動の踵操作だけに使う。歩行の学習には使わない。

MuJoCo の exp_030 以前は、以前の実験である。新しい学習の仕様にはしない。

## 実機との交互

最終目標は、この学習で現実の等身大の脚を動かすこと。学習と実機のデータ取りは交互に行い、分布の違いとバグを早く見つける。最初の実機データは直立で、自由な歩行はその前の確認が合うまで行わない。手順は [sim_to_real.md](sim_to_real.md)。

既存の実験ログ・記録スキーマとシミュレーション資産は残す。旧実機専用のコード、UI、校正、通信経路は Git 履歴へ置き、現行構成へ最適化する。

## Hub

元の脚部画面、関節・電源グラフ、カメラと記録／再生、周期・通信診断を使用する。実機は通常モニターのみ。右脚 ID11〜15 の初期動作確認だけ明示有効化で使用できる。実機での動作確認はこれから。
Isaac Sim は `isaac_hub_bridge.py` の Socket.IO :8795 / TCP :8796、実機は `ver002_bridge.py` の :8794。
`?source=isaac` / `?source=ver002` で接続先を固定する。
