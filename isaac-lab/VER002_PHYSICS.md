# BipedAssembly2_v14 の物理確認

Isaac Lab 3 の PowerShell で実行する。実機の起動や USB 接続は不要。
比較基準は main の `3178e23`。同一の GPU・DAE 有無・seed・環境数で比較する。
今回から目標角の範囲が変わるため、新規学習は `--run_name b1_...` を付け、旧 run から再開しない。
実験名は維持し、再生時は対象ファイルを `--checkpoint` で指定する。

## 1. 起動と警告の確認

```powershell
Set-Location Z:\Projects\IsaacLab-3
$scripts = 'Z:\Projects\yuuki-lab\isaac-lab\scripts'
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()

function Invoke-Ver002Check([string]$ScriptName, [string]$Label, [string[]]$Options) {
    $log = Join-Path $env:TEMP "ver002-b1-$([guid]::NewGuid()).log"
    Write-Host "Log $log"
    .\isaaclab.bat -p "$scripts\$ScriptName" @Options 2>&1 |
        Tee-Object -FilePath $log | Out-Host
    $code = $LASTEXITCODE
    $ok = Select-String -Path $log -SimpleMatch "Ver_002 $Label OK" -Quiet
    $failed = Select-String -Path $log -SimpleMatch "Ver_002 $Label FAILED" -Quiet
    if ($code -ne 0 -or !$ok -or $failed) { throw "Check $log" }
    return $log
}

$log = Invoke-Ver002Check 'smoke_biped_walk_ver002.py' 'smoke' @('--viz','none','--num_envs','2','--steps','20','--device','cuda:0')
Select-String -Path $log -Pattern 'Failed to find (articulation|rigid body|contact report API)' | Measure-Object
```

Kit 終了時に終了コードが 0 になる場合があるため、毎回新しいログで成功マーカーも確認する。
以降の検査も同じ PowerShell セッションで実行する。起動時の Rigid bodies found は 11、
Contact reporter count は 2 が目安。左右の target と enabled に実際の USD パスが出る。
smoke の補助記録 `$env:TEMP\smoke_biped_walk_ver002.txt` は起動時に RUNNING で上書きする。

10 軸の処理後目標角の上下限、足のセンサーが左右だけであること、足裏接触、38+14 次元、腰高さを検査する。
警告の目標は 0 件（従来 2 機で 46 件）。警告が残る場合はログと下記の report.json を照合する。
特に Geometry の同名末端と実際の剛体パスを区別する。外観名を変えた派生 URDF では USD の初回変換が発生する。

## 2. 直立と中腰

```powershell
foreach ($pose in 'upright','crouch') {
    Invoke-Ver002Check 'diagnose_ver002_physics.py' "diagnose $pose" @('--pose',$pose,'--viz','none','--num_envs','2','--steps','150','--device','cuda:0')
}
```

直立から開始し、中腰は最初の 1 秒で股・膝・足首ピッチを −12°・24°・−12° に移す。
腰固定なし。転倒・リセット、非有限値、10 ステップ以上で未接触の環境がある場合は失敗。
10 秒のタイムアウトを避けるため最大 299 ステップ。

出力先は `isaac-lab/outputs/ver002_physics/<日時>/`。診断用の数値は SI 単位、足圧のみ kg 換算。
- `report.json` は env_0 の USD 階層、剛体・衝突・報告 API、物理エンジンの質量・重心・慣性と主軸、関節、実行条件、後半の腰速度 RMS とドリフトなど。配列順は bodies / joints / action_order に対応。
- `env0.csv` は代表 1 機の腰位置と速度、関節角・速度・推定トルク・目標角、足圧 8 点の処理前後。暗黙駆動のトルクは推定値。位置・速度・推定トルク（`data.applied_torque`）は `joints` 順、目標角は `action_order` 順。起動時に指令先の関節 ID と両配列の対応を検査する。比較には列名の関節名を使う。30 Hz の記録だけでは高周波の振動は判定できない。
- 無荷重時の接触座標 NaN は除外する。0.02 kg 未満をゼロ、上限は 2 kg/点。飽和後の合計値で機体質量を判定しない。
- USB は ID19 → ID29、各足 TL/TR/BR/BL。方策は左 → 右、各足 TL/TR/BL/BR。変換関数は有効な 8 点の g を入力とする。欠測の判定、実測校正、実機方策への接続は別途行う。

## 3. 性能確認

```powershell
Invoke-Ver002Check 'benchmark_ver002.py' 'benchmark' @('--viz','none','--num_envs','16','--steps','150','--device','cuda:0')
```

10 ステップのウォームアップ後にリセットし、時間計測の前後で GPU を同期する。
env_steps_per_second は全環境の制御ステップ合計を実時間で割る。PPO 更新・GUI・CSV は含まない。
torch_peak_bytes は PyTorch の割当量であり、PhysX 等を含む総 VRAM は別途 nvidia-smi で確認する。
同じ条件で 64 機も確認後、5 反復の PPO と再生を再試験する。

## 4. 120 Hz 診断・TGS 比較・荷重移動（Phase 8-A〜8-F）

通常の PowerShell から実行する。親プロセスは標準ライブラリだけを使い、各ケースを別の Isaac Lab プロセスで順番に起動する。実機通信・学習・チェックポイント更新は行わない。

```powershell
Set-Location Z:\Projects\IsaacLab-3
$scripts = 'Z:\Projects\yuuki-lab\isaac-lab\scripts'
python "$scripts\verify_ver002_physics.py" --suite all
```

- `--suite tgs` は直立と中腰で各 off / on、`--suite shift` は前後左右の4ケース。all は計8ケース。荷重移動は既定 on。`--shift-tgs off` で4方向だけを off にできる。
- 2機、150制御ステップ、seed 42、cuda:0。各ケースの run.log と日時フォルダにある report.json、env0.csv、physics_env0.csv を `outputs/ver002_physics/suite_*/` 以下に保存。途中で失敗した場合は最後の run.log を確認する。成功済みケースの comparison.json は残る。全件完了の目印は `Ver_002 suite OK`。
- 単発実行は従来の診断コマンドに `--tgs on` または `--tgs off` を指定。変更対象は TGS の enable_external_forces_every_iteration のみ。省略時は Ver_002 の既定 on を使う。指定はそのプロセスに限る。スモーク・診断・ベンチマークでは毎回 USD に反映されたソルバーと外力反復フラグを照合する。
- 30 Hz の制御・観測を維持し、診断時だけ物理更新後に代表1機を記録。physics_env0.csv は600行、全関節列が物理順。fd は前回からの位置差分、pd_pre は更新前の位置・速度と今回の目標から計算した PD 推定、pd_fd は速度を区間差分に置き換えた参考値。いずれもトルク上限で制限する。区間平均と瞬時値は加速中に異なり得る。実機の出力トルクは測っていない。
- comparison.json の on_minus_off は後半の指標の差。速度誤差や推定トルク差の減少に加え、姿勢・荷重も確認する。比較の完走だけでは TGS の優劣は判定しない。速度の上書きや自動設定変更は行わない。
- 直立・中腰の一括試験では後半の平均荷重の質量差100 g以内、腰ドリフト5 mm以内、各軸の追従誤差RMS 2°以内、飽和なしを暫定の回帰基準とする。実機の安全限界とは別。ベンチマークは120 Hzの追加記録を除外する。

### 足圧の確認

v14 は単一平面の床を前提に、PhysX の接触点別法線荷重の比で床反力を分配し、足裏座標で圧力中心を計算する。各足の4点はこの圧力中心と合力から推定する。接触位置の単純平均は使わない。USB 順、観測順、0.02 kg の不感帯と2 kgの上限は維持する。各足の枠は16点。荷重があるのに接触点が欠落・範囲外の場合は検査で停止する。

前後左右の単発指定は `--pose forward`、`backward`、`left`、`right`。1秒直立後、1秒かけて股と足首を逆向きに2°動かす。開始0.5〜1秒と最後の1秒を比較。代表1機の全リンク質量加重重心が指令方向に1 mm超、対応する生荷重比が0.5ポイント超変わることを暫定の判定条件とする。前後は両足のつま先側比率、左右は左足比率を使用。逆方向では差の符号を反転する。失敗時は support_env0 の重心変化と荷重変化を分けて確認する。

## 5. 外力反復を ON にした根拠（Phase 8-G〜8-J）

2026-12-31 にメインPCで実施した `c8f3a6e` の比較結果。Isaac Lab v3.0.0-beta2.patch1、RTX 4080 SUPER、BipedAssembly2_v14、各2機・5秒・seed 42。両条件ともソルバーは TGS。切り替えたのは `enable_external_forces_every_iteration` のみ。以下は代表1機の後半2.5秒の値。速度誤差は物理ステップごとの位置差分との RMS 差で、関節は10軸中の最大値。ドリフトは区間両端の腰位置の距離。

| 姿勢 | 腰速度誤差 mm/s OFF → ON | 関節速度誤差 °/s OFF → ON | 腰ドリフト mm OFF → ON |
|---|---:|---:|---:|
| 直立 | 0.215 → 0.181 | 0.193 → 0.959 | 0.0010 → 0.0009 |
| 中腰 | 15.392 → 0.202 | 13.603 → 0.901 | 0.069 → 0.070 |
| 前 | 1.705 → 0.227 | 0.502 → 1.023 | 0.460 → 0.466 |
| 後 | 1.737 → 0.270 | 0.826 → 0.792 | 1.528 → 1.513 |
| 左 | 1.547 → 0.273 | 0.203 → 1.024 | 0.358 → 0.351 |
| 右 | 1.809 → 0.257 | 0.180 → 0.987 | 0.357 → 0.350 |

全姿勢で腰速度の誤差が減った。直立・前・左・右では関節速度誤差が増えたが、膝を曲げる中腰での大幅な改善を優先した。中腰での推定トルクと差分速度による PD 計算の RMS 差（10軸中最大）は 0.475 → 0.032 N·m。後半の最大推定トルクは 0.278 → 0.794 N·m。実機のトルク精度や歩行性能はこの試験だけでは判断できない。

| 指令方向 | 重心移動 mm OFF → ON | 荷重比変化 ポイント OFF → ON |
|---|---:|---:|
| 前 | 12.35 → 12.37 | 4.11 → 4.15 |
| 後 | 12.74 → 12.73 | 4.27 → 4.23 |
| 左 | 14.57 → 14.57 | 3.70 → 3.71 |
| 右 | 14.56 → 14.56 | 3.69 → 3.69 |

4方向とも両条件で判定を通過した。後方のドリフトは両条件で約1.5 mm。足滑りか姿勢の収束過程かは未判定。新しい既定値で12ケースを再現する場合は次の2回を実行し、それぞれの comparison.json を保存する。

```powershell
python "$scripts\verify_ver002_physics.py" --suite all
python "$scripts\verify_ver002_physics.py" --suite shift --shift-tgs off
```

既定値そのものの確認には第1節のスモークと第3節のベンチマークで `[Ver_002] solver=TGS enable_external_forces_every_iteration=True` を確認する。診断・ベンチマークの report.json は引数省略時に `tgs_requested` が `default`、実効値 `enable_external_forces_every_iteration` が `true` になる。
