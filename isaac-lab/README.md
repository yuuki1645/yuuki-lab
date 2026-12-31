# isaac-lab

[yuuki-lab](https://github.com/yuuki1645/yuuki-lab) 内の **Isaac Lab 拡張**です。  
Manager-Based 歩行タスクに Ver_002（全10軸 SM105BL）を追加しました。旧機体の `YuukiLab-BipedWalk-v0` はそのまま残します。

新機体の設定は [biped_walk_ver002_env_cfg.py](source/yuuki_isaac_lab/yuuki_isaac_lab/tasks/manager_based/biped_walk/biped_walk_ver002_env_cfg.py) です。旧機体の設定は [biped_walk_env_cfg.py](source/yuuki_isaac_lab/yuuki_isaac_lab/tasks/manager_based/biped_walk/biped_walk_env_cfg.py) です。旧機体のロボットは [yuuki_legs](source/yuuki_isaac_lab/yuuki_isaac_lab/assets/robots/yuuki_legs/yuuki_legs_cfg.py) の `FUSION_LEGS_CFG` で、形状は Fusion の `BipedAssembly.urdf` を読みます。カゴは地面に固定しません。

改善ループ（AI）: [.cursor/skills/rl-improvement-loop/SKILL.md](../.cursor/skills/rl-improvement-loop/SKILL.md)

## 前提

- [Isaac Lab](https://isaac-sim.github.io/IsaacLab/) と Isaac Sim は **このリポジトリ外** にインストール済みであること
- Python 3.10+（`env_isaaclab` 等の conda 環境を推奨）

## セットアップ

```bash
cd isaac-lab
python -m pip install -e source/yuuki_isaac_lab
```

## タスク

登録される Gym ID は次の4つです。

| Task ID | 用途 |
|---------|------|
| `YuukiLab-BipedWalk-v0` | 旧機体の学習（既定 4096 env） |
| `YuukiLab-BipedWalk-Play-v0` | 旧機体の再生（1 env。左スティックで前後を指示） |
| `YuukiLab-BipedWalk-Ver002-v0` | 新機体の学習（既定 4096 env） |
| `YuukiLab-BipedWalk-Ver002-Play-v0` | 新機体の再生（1 env。旧 Hub には送信しない） |

物理は 120 Hz、`decimation` は 4 なので、方策は **30 Hz** です。関節の行動は直立姿勢からの位置差分で、係数は 0.25 rad です。

一覧:

```bash
python scripts/list_envs.py --headless
```

## Ver_002（新機体）

[物理診断・警告の集計・性能測定](VER002_PHYSICS.md)

Ver_002 の学習・再生・診断・ベンチマークでは PhysX TGS の外力反復を標準で ON にする。物理演算は 120 Hz、制御は 30 Hz。診断・ベンチマークだけを OFF で比較する場合は `--tgs off` を指定する。採用理由と12ケースの計測結果は物理診断手順の第5節を参照。

- [共通設定](../config/ver002_model.json) で機体 ID、原本、期待質量、実験名を指定。腰の LiPo 2 本、SM105BL 200 g × 10 を含む総質量 5.040997 kg を許容差 1 g で検証。
- 原本: `fusion-urdf-export/Ver_002/BipedAssembly2_v14/BipedAssembly2_description/urdf/BipedAssembly2.urdf`（変更しない）。
- 骨盤座標は +X 前、+Y 左、+Z 上。直立時の全ピッチ軸は +Y、左ロールは +X、右ロールは −X。[関節定義](../docs/joint_angles.md) を参照。
- 11リンク、全10軸 SM105BL、URDF の物理限界内で [実機の command 範囲](../config/ver002_joint_limits.json) に目標角を制限する。4.9 N·m / 6.3 rad/s。PD ゲインは旧設定の仮値で、実機同定は未実施。
- Fusion の骨盤原点をそのまま使う Isaac 用の派生 URDF と USD を `isaac-lab/outputs/ver002_asset/BipedAssembly2_v14/` に作る。足裏高さは衝突 STL から実測（現在 0.76840 m）、初期配置は約 0.77840 m。
- 左右の足リンクのフレームを別々に測定し、同じ方向・順序で四隅の荷重を観測する。関節順は右5（股ロール・股ピッチ・膝・踵ピッチ・踵ロール）、左5。観測38、追加の critic 14、行動10。旧方策は流用しない。
- DAE は Git 管理外。存在する場合は本来の外観を表示し、無いメッシュは衝突 STL を表示に流用する。物理はどちらも衝突 STL を使用する。簡易衝突箱の重なりがあるため自己衝突は無効。
- 学習・再生のログとチェックポイントは `yuuki_biped_walk_ver002_v14`。W&B プロジェクトは `yuuki_biped_walk_ver002` のまま。質量分布が変わったため、旧チェックポイントから再開しない。

標準 Python の静的なアセット検証（Isaac 不要）:

```powershell
# yuuki-lab リポジトリ直下で実行
python -m unittest discover -s isaac-lab/tests -p test_ver002_geometry.py -v
```

Isaac Lab 3 がインストールされた PC での動作確認:

```powershell
# 既存の Isaac Lab 3 の起動スクリプト
cd Z:\Projects\IsaacLab-3
.\isaaclab.bat -p Z:\Projects\yuuki-lab\isaac-lab\scripts\smoke_biped_walk_ver002.py --viz none --num_envs 2
```

動作確認でエラーがなく足裏の接触を確認できたら短い学習:

```powershell
.\isaaclab.bat -p Z:\Projects\yuuki-lab\isaac-lab\scripts\rsl_rl\train.py --task YuukiLab-BipedWalk-Ver002-v0 --headless --num_envs 64 --max_iterations 5 --logger tensorboard
```

その後に本番学習する:

```powershell
.\isaaclab.bat -p Z:\Projects\yuuki-lab\isaac-lab\scripts\rsl_rl\train.py --task YuukiLab-BipedWalk-Ver002-v0 --headless
```

再生は同じ機体で学習したモデルだけを指定する:

```powershell
.\isaaclab.bat -p Z:\Projects\yuuki-lab\isaac-lab\scripts\rsl_rl\play.py --task YuukiLab-BipedWalk-Ver002-Play-v0 --load_run <run_dir_name> --device cpu
```

v14 移行時点で 64 機・5 反復の試験学習まで確認。実機の PD・トルク速度曲線・干渉は未同定。学習結果をそのまま実機に転送しない。

## 起動確認

学習はしません。リセット、観測、数ステップだけを見ます。

```powershell
python scripts/smoke_biped_walk.py
```

## 学習

学習中の映像は重いので、学習は `--headless`、動きの確認は `play.py` です。

```powershell
# 学習ループの短い確認
python scripts/rsl_rl/train.py --task YuukiLab-BipedWalk-v0 --headless --num_envs 64 --max_iterations 5

# 本番（環境数の既定は 4096）
python scripts/rsl_rl/train.py --task YuukiLab-BipedWalk-v0 --headless
```

PowerShell で複数行に分けるときは、行末の **バッククォート `` ` ``** を使います。直後にスペースは入れません。

- ログ: `logs/rsl_rl/yuuki_biped_walk/<run>/`
- W&B プロジェクト: `yuuki_biped_walk`
- チェックポイント間隔: `save_interval=50`

## 再生

`--load_run` には、ログフォルダの **ディレクトリ名だけ** を渡します。

```powershell
python scripts/rsl_rl/play.py --task YuukiLab-BipedWalk-Play-v0 --load_run <run_dir_name> --device cpu
```

少数環境の再生は `--device cpu` にします。GPU PhysX はステップごとの固定待ちがあり、1 環境では往復が支配的になります。学習（多数環境・headless）は GPU のままです。

| 指定 | 読まれるチェックポイント |
|------|--------------------------|
| `--load_run <名前>` のみ | その run の最新 `model_*.pt` |
| `--load_run` も `--checkpoint` も省略 | 最新 run の最新 `model_*.pt` |
| `--checkpoint <フルパス>` | そのファイル |

学習を続ける例:

```powershell
python scripts/rsl_rl/train.py --task YuukiLab-BipedWalk-v0 --headless --resume --load_run <run_dir_name>
```

長時間の録画は、fps を制御周期から計算します。

```powershell
python scripts/rsl_rl/record_biped_youtube.py --task YuukiLab-BipedWalk-Play-v0 --load_run <run_dir_name>
```

## ゲームパッドで踵を動かす

歩行の学習とは別です。手順は [docs/heel_teleop.md](../docs/heel_teleop.md) です。

```powershell
python .\scripts\manual_heel_teleop.py "--kit_args=--/app/vulkan=false"
```

## Robotics Hub 連携

学習ログは [robotics-hub/server/isaac_rl_log_server.py](../robotics-hub/server/isaac_rl_log_server.py) 経由で Hub の「Isaac 学習進捗」に出ます。実験名は `yuuki_biped_walk` です。

```powershell
$env:ISAAC_RL_LOG_ROOT = "Z:\\Projects\\yuuki-lab\\isaac-lab\\logs\\rsl_rl"
cd ..\\robotics-hub\\server
python isaac_rl_log_server.py
```

## MuJoCo との関係

MuJoCo の [exp_030](../mujoco-sim/mujoco_rl_sim/experiments/exp_030_biped_ppo_walk/) は、以前の歩行実験です。このタスクの報酬・観測・ロボットの仕様ではありません。新規の Ver_002 学習は `YuukiLab-BipedWalk-Ver002-v0` で行います。

## Ver_002 の定期学習動画（W&B）

Ver_002 を `--logger wandb` で学習すると、既定で100反復ごとに、
その区間の最後の約10秒（シミュレーション時間）のロールアウトを撮影します。
学習直後の固定方策を別環境で評価する動画ではなく、学習中の行動です。
最後の3,000反復目にも収録され、64並列の場合も反復数で計算します。
W&B の `video/rollout` メディアと `video/iteration`、ローカルの
`logs/rsl_rl/yuuki_biped_walk_ver002_v14/<run>/videos/train/` に記録します。

Job Runner の既存 `isaac_train`（logger=wandb）のまま使用できます。
Isaac Lab 3 の GUI/RTX 描画は使わず、env_0 の実際のリンク世界姿勢を取得し、派生 URDF の衝突 STL メッシュを CPU で描画します。Isaac Sim の画面キャプチャではありませんが、実際の物理運動を表示します。追加のシミュレーションステップは発生しません。
FFmpeg（PATH 上または imageio-ffmpeg 同梱版）が必要で、実際の学習速度・描画品質は Windows で要確認です。
`--video_every_iterations 0` で無効化。旧機体・TensorBoard・旧 `--video` の動作は変えません。
再開時の反復番号はこの実行内での相対値です。

短時間の手動確認（2反復、各反復で撮影。進行中の学習とは同時実行しない）:

```powershell
cd Z:\Projects\IsaacLab-3
.\isaaclab.bat -p Z:\Projects\yuuki-lab\isaac-lab\scripts\rsl_rl\train.py --task YuukiLab-BipedWalk-Ver002-v0 --viz none --num_envs 2 --max_iterations 2 --logger wandb --video_every_iterations 1
```

ログの `[VIDEO] Saved rollout` と `[VIDEO] W&B media queued`、および
W&B 上の動画を確認してください。学習開始直後の姿勢描画事前検査が失敗した場合は停止します。
その後の描画・エンコード異常は警告を出して録画を無効化し、
学習自体は継続します。送信エラー時もローカル動画を残します。
