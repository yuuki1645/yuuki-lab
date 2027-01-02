# Isaac Sim 6.0.1 • Yuuki Lab

[ylab で一括起動・状態確認・停止](../ylab/README.md)

## Hub から関節を動かす（BipedAssembly2_v14）

Ver_002 の BipedAssembly2_v14 を初期状態では腰で固定して使います。学習用の設定は変更しません。
プロジェクト直下から PowerShell を3つ開いて順に実行します。

1. Hub

```powershell
cd Z:\Projects\yuuki-lab\robotics-hub
npm run dev
```

2. Flask-SocketIO をインストール済みの Python でブリッジを起動

```powershell
cd Z:\Projects\yuuki-lab
python .\isaac-sim\isaac_hub_bridge.py
```

3. Isaac Sim 付属 Python で事前確認し、成功したら再生

```powershell
cd Z:\Projects\yuuki-lab
C:\isaacsim\python.bat .\isaac-sim\isaac_hub_play.py --self-check
if ($LASTEXITCODE -eq 0) {
    C:\isaacsim\python.bat .\isaac-sim\isaac_hub_play.py
}
```

[脚タブをシミュレーション専用で開く](http://localhost:5173/m5-telemetry?source=isaac)。
このURLは 8795 だけに接続します。通常のURLで実機に接続したときは脚バーを操作できません。
ブリッジは全10軸の角度と機体名を確認してから操作を受け付けます。実機のトルク操作や ID 設定は含みません。

- DAE がないリンクは簡易形状の衝突 STL を表示します。表示用の派生 URDF と USD は robot_description/.usd_centered/BipedAssembly2_v14/ に作り、元データは変更しません。
- 腰固定時は直立時の足裏を床上 20 cm に置きます。固定して空中で動かすため足圧値は送信しません。
- 指令と実測は全軸 0° 基準です。関節範囲は [関節表](../docs/joint_angles.md) を参照してください。
- 自動テストは NumPy と Flask-SocketIO のある Python で `python isaac-sim/tests/test_centered_hub.py` を実行します。

### Isaac Sim での受け入れ確認

1. 直立時に腰が固定され、両足が同じ高さに浮いていることを確認します。
2. 左右の5軸を1つずつ +5° 動かします。指令が選んだ軸だけ変わり、実測角が追従するか確認します。
3. 膝以外は −5° も試し、股ピッチで脚が前に出ること、足首ピッチでつま先が上がることを確認します。
4. 各操作の後に「全10軸を0°へ」を押し、指令と実測の両方を確認します。重力と仮のゲインで小さな偏差が出る場合があります。
5. Isaac Sim を閉じたら操作できなくなることを確認します。

## Yuuki Lab パネル

Isaac Sim 単体で見る場合は手順3だけで起動できます。Hub を使うときは同じブランチのブリッジを起動し直してください。パネルのタイトルをドラッグして Stage の隣などに配置できます。

| 操作 | 動作 |
|---|---|
| Play / Pause | 時間を止める、または再開する |
| Upright / Crouch / Saved | リセットに使う初期角を選択。起動時は直立。中腰は左右とも股 −12°、膝 24°、足首 −12° |
| Save measured as initial | 現在の実測10軸を関節範囲内に収め、初期角として選択し、ローカルの .local/initial.json に上書き保存。腰の傾き・速度は保存しない |
| Reset | 初期角と指令をそろえ、関節速度をゼロにする。自由時は腰の向き・位置・速度も戻す。一時停止中のリセットは再生時に適用 |
| Fixed / Free | 固定と自由の USD キャッシュを分離し、シーンを作り直して選択姿勢から再生。初回は変換待ちあり。シーン上の一時編集は消える |
| Overlays on / off | Viewport の補助描画を切り替える。専用セッションの共通 Debug Draw 領域を使用 |

**自由モード**では全リンクの衝突 STL を初期角で変換し、最下点が床上 2 mm に来るように腰を配置します。姿勢保持の保証はありません。Hub の全軸 0° は指令のみを変えます。転倒から戻す場合は Reset を使います。

### 表示の読み方

- 黄は URDF の質量・慣性原点と実測関節角、腰姿勢から求めた全体重心と床面投影。高さと並進速度はパネルに表示。
- 緑の外周は左右の足と床の荷重を持つ接触点の凸包。非共線の点が3点未満なら描きません。動的安定性を保証する指標ではありません。
- 青は床から各足への法線反力。作用点は荷重平均、長さは 5 mm/N（最大 60 cm）。摩擦力を含みません。60 Hz の物理ステップを前提に換算します。接触データを取得できない場合は unavailable と表示し、支持領域と矢印を省略します。
- 赤は軸投影トルクの絶対値が URDF の effort の98%以上の関節です。実機の過負荷判定には使えません。欠測は -- です。

### 追加確認

1. 腰固定のまま Crouch → Reset。Hub の左右10軸の指令も中腰に揃い、1軸だけ動かしても他の指令が戻らないことを確認。
2. 一時停止して Save measured as initial。Upright → Reset → Play の後に Saved → Reset で保存角に戻す。
3. Upright → Fixed / Free で自由にする。接地時の青い矢印、緑の支持領域、黄の重心を確認。転倒後に Reset して原点へ戻す。
4. Fixed / Free で再び固定し、浮いた状態で Hub から関節を操作。従来のトルク表示とパネルを照合する。
5. 自動テストはリポジトリ直下で `python -m unittest discover -s isaac-sim/tests`。実際の Kit 描画と PhysX 接触は別途上記の手順で確認する。

## 実機比較の準備（Phase 1〜2、Sim 側のみ）

メイン PC で上記の Hub とブリッジを起動し、手順 3 を次に置き換えます。
通常起動は従来どおり腰固定です。比較モードでは 1 機、Free、直立で開始し、
Fixed への切り替えを無効にします。テザー・方策・学習・自動復帰はありません。
実機への指令、サブ PC からの同期、比較 UI、記録はこの段階では接続しません。

```powershell
cd Z:\Projects\yuuki-lab
C:\isaacsim\python.bat .\isaac-sim\isaac_hub_play.py --compare --self-check
if ($LASTEXITCODE -eq 0) {
    C:\isaacsim\python.bat .\isaac-sim\isaac_hub_play.py --compare
}
```

### 受け入れ確認

1. パネルで COMPARE / FREE と v14 を確認します。足裏は床上 2 mm から開始します。
2. ブリッジ側 Python に python-socketio があれば、別の PowerShell から下記の読み取り専用例で確認できます。
3. Overlays を消しても左右荷重が更新されること、Pause 中は配信が止まることを確認します。
4. Crouch を選び Reset すると、初期姿勢と目標が共に変わります。revision が更新され、
   計測時間と連番が再開します。転倒時は手動で Upright → Reset を選択します。
5. 通常起動に戻すと比較イベントは発生せず、従来の Fixed / Free が使えます。

```powershell
@'
import socketio
client = socketio.Client()
@client.on("sim/compare/v1")
def show(x):
    print(x["revision"], x["seq"], x["measured_ns"], x["real_time_factor"],
          x["total_normal_n"], x["left_fraction"], x["unsupported"])
client.connect("http://127.0.0.1:8795", transports=["polling"])
client.wait()
'@ | python -
```

### 比較用の共通仕様 ver002_compare_v1

- [共通変換](../robot_description/ver002_compare.py) の from_take は、実機の telemetry.jsonl
  各行の data、受信時刻 ns、照合済みの model を受け取ります。実機ログの t_ns は記録開始相対です。
- 既存の joints メッセージに comparison を追加し、ブリッジで検証して sim/compare/v1 を最大 20 Hz で配信します。
  既存の sim_time は互換用の壁時計です。比較には使用しません。
- measured_ns は実機で CoreS3 の uptime、Sim でリセット後の PhysX ステップ dt の累積です。
  received_ns は収集側の単調時計、bridge_received_ns はブリッジ受信時刻です。
  別の時計を直接減算せず、Sim の revision、実機の起動 ID と記録単位で区切って扱います。
  real_time_factor は直近の開始・再開以降の物理時間 / 実時間です。実時間を超えた場合のみ待機し、
  負荷による遅れはそのまま報告します。
- joints は Hub の右 5 軸、左 5 軸の順です。0° は 2048。actual_deg は実測、goal_deg は
  サーボ読戻しまたは Sim に与えた角度、target_deg は CoreS3 の最終目標です。
  speed_deg_s は度毎秒、torque_nm は軸投影値です。実機の速度・負荷生値は未換算です。
- feet.left は ID29、right は ID19。normal_n は床法線力 N（実機は 4 点の推定 g を換算）。
  left_fraction は総荷重が正のときの左荷重比です。Sim の cop_world_m は接触点の荷重平均で世界座標 m。
  非接触時は 0 N、圧力中心は null。未取得時は荷重も null。未対応項目は unsupported に示します。
- feet の任意拡張 `corner_normal_n` は左右それぞれの4隅（top_left, top_right,
  bottom_left, bottom_right）の垂直荷重相当 N。中立の URDF 足板下面の中心と前・左方向を
  基準にして、左右で異なるリンク軸を吸収します。既存の等剛性支持分配を使用し、
  合計と CoP を保存できない場合（支持範囲外など）は null。非接触なら全点 0 N。
  DF9-40 の応答域・2 kg 飽和・ゴムによる荷重の逃げを模擬するものではありません。
  生の床反力・世界 CoP は変更しません。旧バージョンにこの項目がなくても比較通信は継続します。

- base は位置 m、姿勢 wxyz、並進速度 m/s、角速度 rad/s。com_world_m は世界座標の重心です。
  config は URDF の制限値と変換設定です。現行の Ver_002 学習設定とゲイン 80 / 2、
  制限 4.9 N·m / 6.3 rad/s、自己衝突無効が一致します。実際の USD の制限適用や
  ソルバー、床材、接触条件までの同等性は未検証です。

Kit を使わない回帰テストはルートで `python -m unittest discover -s isaac-sim/tests` を実行します。

実機と連携する場合は [サブPCからのSim同期（Phase 3〜4）](../docs/ver002_sim_sync.md) を参照してください。
