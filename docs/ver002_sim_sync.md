# Ver_002 実機から Isaac Sim への同期（PR G）

実機ブリッジが USB v20 の最新サンプルを読み、メイン PC の仮想ロボットだけを動かします。
Sim から実機に指令を返す機能はありません。既存の操作権、リース、姿勢保持、USB 自動記録はそのままです。
USB自動記録中は同期データも同じ実験に保存します。既存の分析画面で時刻対応と比較グラフを確認できます。

## 記録の確認

サブPCの実機ブリッジを更新して再起動します。既存の sim_compare.yaml と storage.yaml を使用します。
別の記録スクリプトや「本記録」ボタンは不要です。接続確認後、姿勢ごとに静止区間を作ります。
Sim が切断された場合も実機の記録は継続します。実機の停止・全軸OFFを確認してからUSBを外します。
終了後、ローカルSSDと設定済みの非公開Dropbox同期フォルダの experiments/YYYY/MM/DD/実験名 で
meta.json の counts.sim_telemetry と counts.comparison が同数かつ正の値か、
sim_events.jsonl にモード変化があるか、comparison.jsonl に real_seq が入っているかを確認します。
コピー完了は同期フォルダ上での検証までです。クラウドへの反映はDropboxの同期状況を確認してください。
[時刻の意味と欠測理由](../link/schema/ver002_take_v1.md) は各実験の schema.md にも保存します。

## 1. メイン PC

両 PC で同じコミットを使用します。既存の Sim と 8795 ブリッジを終了し、次の2つを別々の PowerShell で起動します。
ここではメイン PC を 192.168.100.20、サブ PC の Wi-Fi 側を 192.168.100.126 としています。

```powershell
cd Z:\Projects\yuuki-lab
& "$HOME\.venvs\yuuki-hardware\Scripts\Activate.ps1"
python -m pip install -r link/host/requirements.txt
python .\isaac-sim\isaac_hub_bridge.py --compare-peer 192.168.100.126
```

```powershell
cd Z:\Projects\yuuki-lab
C:\isaacsim\python.bat .\isaac-sim\isaac_hub_play.py --compare
```

COMPARE / FREE が表示されます。専用ブリッジでは旧 Hub スライダーからの指令を受けません。
従来の手動操作にはブリッジを引数なしで起動し直します。
比較モード以外の Sim、停止中、モデル不一致の場合は追従を開始しません。

## 2. サブ PC

トルクOFF、主電源OFF、USBを外した状態でトレイの監視を終了します。
USB監視に登録した Python 環境で実行してください。

```powershell
cd C:\Users\yuuki\Projects\yuuki-lab
Test-NetConnection 192.168.100.20 -Port 8795
python -m pip install -r link/host/requirements-watch.txt
npm ci --prefix robotics-hub
New-Item -ItemType Directory -Force "$HOME\.yuuki-lab" | Out-Null
notepad "$HOME\.yuuki-lab\sim_compare.yaml"
```

TcpTestSucceeded が True か確認し、設定を UTF-8 で保存します。設定は1行1項目です。

```yaml
enabled: true
host: "192.168.100.20"
port: 8795
auto_connect: true
```

```powershell
$startup = [Environment]::GetFolderPath("Startup")
Start-Process -FilePath "$startup\yuuki-lab USB Hub.lnk"
```

設定は実機ブリッジ起動時に読みます。auto_connect を false にすると画面から接続します。
設定なし、または enabled が false のときは従来の実機専用画面です。
USB監視との二重起動は避けてください。接続できない場合は両 PC の IPv4、許可したサブ PC の IP、
メイン PC の TCP 8795 の受信可否、両プロセスの起動引数を確認します。
通信は平文で、専用経路は送信元 IPv4 を照合します。信頼できる家庭内 LAN 内のみで使用します。
8796 はメイン PC 内のループバック専用です。

## 3. 動作確認

USB 接続後、実機画面（iPad は http://192.168.100.126:5173/m5-telemetry?source=ver002 ）を開きます。
「Sim 同期」の連番、往復時間、RTF を確認します。自動接続の初期状態は待機です。

| ボタン | Sim の動作 |
|---|---|
| 実測姿勢再現 | トルク OFF でも腰と10軸を連続反映します。次のデータまで最後の姿勢を保持します。 |
| 実測から初期化 | 腰と10軸を1回だけ反映し、そのまま開始を待ちます。 |
| 目標角追従 | 姿勢保持を解除し、自由物理に移ります。全10軸のトルク有効かつ正常な goal_deg を120 msで線形補間し、Sim の位置目標にします。実測角の強制書き込みは行いません。 |
| 追従停止 | 新しい転送を停止します。Sim では受信済みの補間後に目標を維持します。実機の停止操作は従来の実機パネルで行います。 |
| Sim のみ直立 | Sim だけを直立でリセットし、待機します。 |
| Sim のみしゃがみ | 水平な腰、左右の股・膝・足首ピッチ −12°、24°、−12° で自由物理に戻します。 |
| Sim 切断 | 実機の制御と記録を継続したまま比較接続を止めます。 |

実測の2モードは、最新の10軸と同時に腰 IMU の機体→世界 Quaternion（wxyz、Yaw は相対角）を送ります。
未補正でも使用できます。IMU 未受信なら水平と表示し、受信後の無効値・250 ms 超の欠測では更新を保留します。
傾けた全メッシュの最低点を床上 2 mm に合わせます。腰の絶対位置やテザーの力は再現しません。
姿勢保持中は Kit の更新ごとに姿勢を再設定します。追従停止や通信断でも保持し、荷重・トルク・関節速度は比較データで欠測にします。
有効な目標角追従、Sim のみ直立・しゃがみ、または Isaac の Reset で保持を解除できます。

1. 最初は実機トルクOFFのまま実測姿勢再現を確認します。選択中のボタンには青い枠が付きます。
2. 直立と浅いしゃがみの物理比較では、実機側の既存操作で10軸の保持が成立してから「実測から初期化」を選びます。
   「反映済み」と「姿勢保持中」を確認した後で「目標角追従」を選び、Sim 側が「目標角追従」になることを確認します。
   トルクOFF、部分駆動、欠測、Sim 範囲外の目標角では追従の送信を保留します。
3. Sim と実機で腰の初期姿勢や荷重条件は異なり得ます。Sim が転倒した場合は実機に合わせて再初期化します。
4. Sim の一時停止・終了、LAN の切断時に、実機テレメトリと記録が継続することを確認します。
   再接続後は新しいサンプルを確認してモードを選択し直します。

## 選択と反映の見分け方

- 「実測姿勢再現」「目標角追従」は連続モードです。選択と Sim 側の反映状態を別々に表示します。
  例として USB の受信間隔が 600 ms になっても、400 ms から送信を保留し、次の有効な新しいサンプルで自動再開します。
  Sim 側では指令の期限が切れると待機し、目標角追従中は最後の位置目標を維持します。
- 「実測から初期化」「Sim のみ直立」「Sim のみしゃがみ」は1回限りです。送信と反映を区別し、次の操作まで結果を表示します。
  Isaac 側の sync_ack と指令 ID で反映・拒否を判別します。1.5秒で未確認ならタイムアウトとして表示します。失敗時の遅延実行や自動再送はありません。
- 追従停止・Sim 切断、USB セッション変更、Sim の再初期化、接続の喪失では追従を自動再開しません。
  一時的な返信欠落は許容し、700 ms の応答待ちが3回連続で切れた場合は接続し直します。Sim 転倒時は目標角追従を解除します。
- 膝の実機指令は 0〜110°、保持は −45〜111°、実測監視は −46〜113° のままです。
  実測姿勢再現・初期化では各軸の実測監視範囲を確認し、その範囲内で URDF を超えた場合は Sim 用の角度だけを端点に補正します。
  例として膝 −11.34° は Sim へ 0° として渡し、−47° は再現を保留します。10軸の一部を過去値で埋めません。
  目標角追従では goal_deg を補正しません。実機の監視・指令・保持や記録の生値は変更しません。
- sim_events.jsonl の issue、axis、degrees は保留理由、corrections は補正前後の角度です。
  sim_telemetry.jsonl の sync_held が真のサンプルは時刻対応を残し、追従誤差の集計から除外します。

## 通信と検証

専用 Socket.IO 名前空間 `/sim-sync` で、最新の比較パケットを最大約20Hzで取得します。
t0、t3 はサブ PC の送受信時刻、t1、t2 はメイン PC の受送信時刻です。
直近20回のうち遅延最小のサンプルで時計差を推定し、Sim 転送時刻をメイン PC 基準に揃えます。
USB 実測は400 ms未満、Sim パケット・転送コマンドは500 ms以内を使用し、revision と時刻で再送を検出します。
転倒判定は腰高さ 0.45 m 未満または腰の上方向と鉛直の角度が60°超のときです。これは比較用の暫定値です。
RTF の補正と角速度の不整合調査は保留中です。初回は静止区間を使用します。

```powershell
python -m unittest discover -s isaac-sim/tests
python -m unittest discover -s link/tests
```

## メインPC単体で同期経路を確認する

実機・USB・サブPCは不要です。実行中の比較ブリッジと Sim を終了し、同じコミットで
起動し直します。以下はリポジトリ直下でそれぞれ別の PowerShell から実行します。
テスト中は Sim の姿勢を変更します。

1. メインPC自身だけを比較クライアントとして許可します。

   ```powershell
   & "$HOME\.venvs\yuuki-hardware\Scripts\python.exe" .\isaac-sim\isaac_hub_bridge.py --compare-peer 127.0.0.1
   ```

2. Sim を起動し、COMPARE / FREE で再生中になるまで待ちます。

   ```powershell
   C:\isaacsim\python.bat .\isaac-sim\isaac_hub_play.py --compare
   ```

3. 次のコマンドを1回実行します。

   ```powershell
   & "$HOME\.venvs\yuuki-hardware\Scripts\python.exe" .\isaac-sim\check_sim_sync.py
   ```

   `PASS reset` と `PASS crouch` は各指令IDに対する Isaac の反映応答、
   `PASS expired` は500msを超えた直立指令をブリッジで破棄したことを表します。
   静止維持や足圧の一致は判定しません。失敗時は表示された段階と時刻差を確認します。
   通常運用に戻すにはテスト用ブリッジを終了し、上記「1. メイン PC」の
   `--compare-peer` にサブPCのIPv4を指定して再起動します。

メインPC内の比較用時刻には両プロセスとも perf_counter_ns（Windows の QPC）を使用します。
Python 3.12 の GetTickCount64 と 3.13 の QPC の差を固定値で補正しません。
サブPCの記録時計とPC間の時計差推定、PhysXの経過時間は従来どおりです。

## Hub の足圧比較（ライブ）

Sim 同期を有効にし、実機と接続すると、左右の足裏図の上に比較欄が表示されます。
実機は赤、Sim は青です。従来の足裏図は実機の最新4点と圧力中心を表示します。
比較欄には時刻を合わせた実機の4点合計と、Sim の鉛直床反力を 9.80665 で割った kg 相当値を表示します。
足裏図とは参照する実機サンプルが異なる場合があります。左右のマーカーは荷重の偏りを示し、中央が均等です。

- 「物理比較中」は目標角追従を選択し、Sim 側も追従しているときです。差は実機 − Sim、荷重比の差は左足のパーセントポイントです。
- 「参考値」は待機時などの同時刻の荷重です。姿勢固定・転倒・時刻対応なしのときは比較値を消します。飽和・欠測は「—」、両足合計が20g未満のときは比率を算出しません。
- 既存の状態配信（約4 Hz）で更新します。時刻差は補正後の Sim 採取時刻と直前の実機受信時刻の差（最大150 ms）です。500 ms超のSimデータは使用しません。比較表示から駆動指令は送りません。

両PCの更新後にサブPCのUSB監視・実機ブリッジとHubを再起動し、iPadを再読み込みします。
確認は①左右・合計荷重、②左右荷重比の2項目です。画面再生中はライブ比較欄を表示しません。
