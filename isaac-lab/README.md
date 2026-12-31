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

## Ver_002 V14 の PPO 並列数ベンチマーク

既存の物理診断用 `benchmark_ver002.py` と別に、実際の学習を 64 → 128 → 256 → 512 機で順番に実行する。
普段の Isaac Lab と W&B の環境を使用する。CPU 記録には psutil、GPU 記録には nvidia-ml-py または
nvidia-smi が必要。ほかの GPU ジョブは同時に動かさない。PowerShell の例は次のとおり。

```powershell
Set-Location Z:\Projects\IsaacLab-3
$bench = 'Z:\Projects\yuuki-lab\isaac-lab\scripts\benchmark_training.py'
.\isaaclab.bat -p $bench --dry-run
.\isaaclab.bat -p $bench --num_envs 64 128 256 512 --iterations 50 --warmup_iterations 10 --seed 42 --logger wandb
```

- 上記の引数は既定値。各条件で Python を起動し直し、cuda:0、headless、動画なし、新規学習で開始。
  通常の train.py と同じ報酬、物理、PPO の設定を使う。24 steps/env なら全条件でミニバッチ数は 8。
- 既存の W&B プロジェクト yuuki_biped_walk_ver002 に条件ごとの Run を作成する。共通グループは
  benchmark_v14_日時、Job type は benchmark。Run 名は日時に bench_v14_0064env_50iter などの接尾辞が付く。
  クラウドを使わない場合は最初から全条件で `--logger tensorboard` を指定する。
- 出力は起動ディレクトリの `logs/benchmarks/benchmark_v14_日時/`。新しい保存先を指定する場合は
  `--output` を使う。manifest.json に実行環境を保存し、各条件のフォルダに train.log、status.json、
  実効設定 config.json、iterations.jsonl、hardware.jsonl を保存。モデルと params の YAML は条件内の
  rsl_rl 以下に格納し、通常の play や resume の探索対象から分離する。
- 失敗した条件や W&B エラーのログと取得済みの行はローカルに残る。プロセス終了後、VRAM 使用量が
  開始前 + 512 MiB 以内に 15 回の確認で戻らない場合、次の起動を保留する。センサーがない場合は
  警告して続行する。未完了や失敗を含む実行は終了コード 1。中断時は子プロセス終了後に再開する。

同じ環境・引数に `--resume` と出力先を追加すると、検証済みの完了条件をスキップする。
未完了条件は旧フォルダを退避して最初から実行する。同一フォルダに複数の実行を同時に開始しないこと。

```powershell
$result = 'logs\benchmarks\benchmark_v14_実際の日時'
.\isaaclab.bat -p $bench --resume $result
.\isaaclab.bat -p Z:\Projects\yuuki-lab\isaac-lab\scripts\summarize_benchmark.py $result
```

### 結果の読み方

- report.md、summary.csv、summary.json を条件ごとに更新する。summary.json は平均・中央値・
  最近順位法の p95・最大・件数を含む。欠測は空欄または null。各論理コアの推移は hardware.jsonl を参照。
- startup_s はプロセス開始からロガー初期化まで、training_s は全反復の終了ログまでの経過時間、
  process_s は終了処理を含む。定常性能には最初の 10 反復を除く 40 反復と同時間帯の約 1 秒間隔の観測を使用。
- wall_fps は総経験数をログ処理込みの経過秒数で割った値。compute_fps は収集と PPO の合計時間、
  collection_fps は収集時間だけで割る。64 機比と並列効率には wall_fps を使用する。
  seconds_3000 は動画・起動・終了を含まない概算。VRAM は GPU 全体のサンプル最大値で、瞬間ピークは含まないことがある。
- fallen、tilted、time_out は環境が出力した各終了指標。重複し得るため合算しない。
  経験数が並列数で変わるので、50 反復の報酬だけで歩行獲得の速さを判定しない。

### 4,096 機で PPO ミニバッチ数を比較する

`--mini_batches` を指定した場合だけ、1種類の環境数に対して指定順に比較する。
通常学習で個別指定する引数は train.py の `--num_mini_batches`。
未指定時は従来の自動設定（下限 8）を使用する。明示指定は 4 も可能。
重複や 0 以下、ロールアウトの経験数を割り切れない値は受け付けない。

```powershell
Set-Location Z:\Projects\IsaacLab-3
$bench = 'Z:\Projects\yuuki-lab\isaac-lab\scripts\benchmark_training.py'
$sweep = @('--num_envs','4096','--mini_batches','48','24','12','8','4',
           '--iterations','50','--warmup_iterations','10','--seed','42','--logger','wandb')
.\isaaclab.bat -p $bench @sweep --dry-run
.\isaaclab.bat -p $bench @sweep
```

V14 は 24 steps/env、5 エポック。各反復で 98,304 件を収集する。

|ミニバッチ数|サンプル数/バッチ|更新回数/反復|
|---:|---:|---:|
|48|2,048|240|
|24|4,096|120|
|12|8,192|60|
|8|12,288|40|
|4|24,576|20|

- 出力先と W&B グループは `benchmark_v14_minibatch_日時`。条件別に `4096env_mb048` などのフォルダを作る。
  実効設定不一致は失敗扱い。再開時は同じ引数を使い、`.\isaaclab.bat -p $bench @sweep --resume $result`
  で今回の出力先を指定する。従来の並列数比較と同じ手順で再集計できる。
- speedup は実効 FPS 比、ppo_speedup は更新時間の短縮倍率。48 の完了結果がなければ両方とも算出しない。
  seconds_per_update は PPO 時間を予定更新回数で割った値。ppo_samples_per_s は同じ経験の再利用を含む
  5 エポック分の処理件数を PPO 時間で割った値。学習率・損失・エントロピー・行動標準偏差は
  ロガーが出力した値を記録し、未出力は欠測とする。
- final_reward は最終反復、last10_reward は末尾 10 反復の平均（短い実行では全反復）。
  reward_at_30s などはロガー初期化後からの経過時間で、ウォームアップを含め各時点までに完了した
  直近最大 5 反復の平均。対象に欠測があれば空欄。完了条件が 2 件以上のときに比較し、
  reward_at_common は最短の完了時間に合わせる。比較時点で完了した反復数も併記する。
  ミニバッチ数を減らすと学習率の調整機会も変わるため、処理速度と報酬推移を併せて評価する。
