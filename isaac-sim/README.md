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
