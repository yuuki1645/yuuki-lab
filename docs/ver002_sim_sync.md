# Ver_002 実機から Isaac Sim への同期（PR B）

実機ブリッジが USB v20 の最新サンプルを読み、メイン PC の仮想ロボットだけを動かします。
Sim から実機に指令を返す機能はありません。既存の操作権、リース、姿勢保持、USB 自動記録はそのままです。
USB自動記録中は同期データも同じ実験に保存します。グラフと一致度スコアは後続の変更です。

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
| 実測姿勢再現 | トルク OFF でも有効な10軸実測角を受け取るたびに再配置します。物理比較から除外します。 |
| 実測から初期化 | 現在の実測角で1回だけ再配置し、待機します。腰は水平、床上 2 mm から開始します。 |
| 目標角追従 | 全10軸のトルク有効かつ正常な goal_deg を120 msで線形補間し、Sim の位置目標にします。実測角の強制書き込みは行いません。 |
| 追従停止 | 新しい転送を停止します。Sim では受信済みの補間後に目標を維持します。実機の停止操作は従来の実機パネルで行います。 |
| Sim のみ直立 | Sim だけを直立でリセットし、待機します。 |
| Sim 切断 | 実機の制御と記録を継続したまま比較接続を止めます。 |

1. 最初は実機トルクOFFのまま実測姿勢再現を確認します。計測が有効で URDF 範囲内のときだけ反映されます。
2. 直立と浅いしゃがみの物理比較では、実機側の既存操作で10軸の保持が成立してから「実測から初期化」を選びます。
   Sim の連番がリセットされた後で「目標角追従」を選び、Sim 側が「目標角追従」になることを確認します。
   トルクOFF、部分駆動、欠測、範囲外の角度は代替値で補わず待機に戻ります。特に v14 の膝下限は 0° です。
3. Sim と実機で腰の初期姿勢や荷重条件は異なり得ます。Sim が転倒した場合は実機に合わせて再初期化します。
4. Sim の一時停止・終了、LAN の切断時に、実機テレメトリと記録が継続することを確認します。
   再接続後は新しいサンプルを確認してモードを選択し直します。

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
