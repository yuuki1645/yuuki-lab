# BipedAssembly2_v14 の物理確認

Isaac Lab 3 の PowerShell で実行する。実機の起動や USB 接続は不要。
比較基準は main の `3178e23`。同一の GPU・DAE 有無・seed・環境数で比較する。
今回から目標角の範囲が変わるため、新規学習は `--run_name b1_...` を付け、旧 run から再開しない。
実験名は維持し、再生時は対象ファイルを `--checkpoint` で指定する。

## 1. 起動と警告の確認

```powershell
Set-Location Z:\Projects\IsaacLab-3
$scripts = 'Z:\Projects\yuuki-lab\isaac-lab\scripts'
$log = Join-Path $env:TEMP "ver002-b1-$(Get-Date -Format yyyyMMdd_HHmmss).log"
.\isaaclab.bat -p "$scripts\smoke_biped_walk_ver002.py" --viz none --num_envs 2 --steps 20 --device cuda:0 2>&1 | Tee-Object -FilePath $log
if ($LASTEXITCODE -ne 0 -or !(Select-String -Path $log -SimpleMatch 'Ver_002 smoke OK' -Quiet)) { throw "Check $log" }
Select-String -Path $log -Pattern 'Failed to find (articulation|rigid body|contact report API)' | Measure-Object
```

10 軸の処理後目標角の上下限、足のセンサーが左右だけであること、足裏接触、38+14 次元、腰高さを検査する。
警告の目標は 0 件（従来 2 機で 46 件）。警告が残る場合はログと下記の report.json を照合する。
特に Geometry の同名末端と実際の剛体パスを区別する。外観名を変えた派生 URDF では USD の初回変換が発生する。

## 2. 直立と中腰

```powershell
foreach ($pose in 'upright','crouch') {
    .\isaaclab.bat -p "$scripts\diagnose_ver002_physics.py" --pose $pose --viz none --num_envs 2 --steps 150 --device cuda:0
    if ($LASTEXITCODE -ne 0) { throw "Check $pose report" }
}
```

直立から開始し、中腰は最初の 1 秒で股・膝・足首ピッチを −12°・24°・−12° に移す。
腰固定なし。転倒・リセット、非有限値、10 ステップ以上で未接触の環境がある場合は失敗。
10 秒のタイムアウトを避けるため最大 299 ステップ。

出力先は `isaac-lab/outputs/ver002_physics/<日時>/`。診断用の数値は SI 単位、足圧のみ kg 換算。
- `report.json` は env_0 の USD 階層、剛体・衝突・報告 API、物理エンジンの質量・重心・慣性と主軸、関節、実行条件、後半の腰速度 RMS とドリフトなど。配列順は bodies / joints / action_order に対応。
- `env0.csv` は代表 1 機の腰位置と速度、関節角・速度・推定トルク・目標角、足圧 8 点の処理前後。暗黙駆動のトルクは推定値。30 Hz の記録だけでは高周波の振動は判定できない。
- 無荷重時の接触座標 NaN は除外する。0.02 kg 未満をゼロ、上限は 2 kg/点。飽和後の合計値で機体質量を判定しない。
- USB は ID19 → ID29、各足 TL/TR/BR/BL。方策は左 → 右、各足 TL/TR/BL/BR。変換関数は有効な 8 点の g を入力とする。欠測の判定、実測校正、実機方策への接続は別途行う。

## 3. 性能確認

```powershell
.\isaaclab.bat -p "$scripts\benchmark_ver002.py" --viz none --num_envs 16 --steps 150 --device cuda:0
```

10 ステップのウォームアップ後にリセットし、時間計測の前後で GPU を同期する。
env_steps_per_second は全環境の制御ステップ合計を実時間で割る。PPO 更新・GUI・CSV は含まない。
torch_peak_bytes は PyTorch の割当量であり、PhysX 等を含む総 VRAM は別途 nvidia-smi で確認する。
同じ条件で 64 機も確認後、5 反復の PPO と再生を再試験する。
