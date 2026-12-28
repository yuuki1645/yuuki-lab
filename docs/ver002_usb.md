# Ver_002 USB ver 16 — CoreS3 ↔ サブPC

RS485 単一バス（[確定配線・ID](ver002_wiring.md)）の USB 側の契約。
旧 ver 14/15 のバイナリフレームを継承するが、ペイロードは別。SM105BL は読み取り専用、足裏は識別のみ。新機体に旧制御用 USB 指令を流さない。

## 起動（Windows / サブPC）

1. 旧 USB 自動監視（トレイから終了。一時停止できない場合は `just usb-watch-off`）、旧 `npm run dev:m5`、シリアルモニタ、他の COM 利用ツールを終了する。これらは新ブリッジと同時に使わない。
2. CoreS3 の電源・配線を確認し、サーボを動作させない状態で、CoreS3 に新しいファームをビルド・書き込む。旧85バイトの v16 (capabilities=1) と互換性はない。CoreS3 と PC を必ず同じ PR に更新する。
3. USB ポートは実際の CoreS3 の COM 番号を使用。以下の COM10 は例。

リポジトリ直下から:

```powershell
python -m pip install -r link/host/requirements.txt
cd core-rt
pio device list
pio run -e ver002 -t upload
cd ../robotics-hub
npm ci
$env:VER002_SERIAL_PORT = "COM10"
npm run dev:ver002
```

ブラウザ: http://localhost:5173/m5-telemetry?source=ver002
（同一 LAN の iPad はサブPCのIP:5173を開く。旧 `dev:m5` と同じ Socket.IO :8794 / 既存URL設定。明示の source=ver002 は Isaac へフォールバックしない。）

コンソールだけで診断する場合、Hub のブリッジを止めてリポジトリ直下から:
```powershell
python link/host/ver002_bridge.py --port COM10 --console
```

通常のシリアルモニタにバイナリを表示しても可読ログにはならない。ポートは常に1プロセスのみ。USB を抜くと欠測表示、同じ COM を再接続すると再ハンドシェイク。Windows が別 COM 番号を割り当てた場合は新しい番号でブリッジを再起動する。ファームを書き直す際はブリッジを停止する。

## フレーム

既存の `link/include/usb_frame.hpp` / `link/py/usb_frame.py` と同じ:
`AA 55 | type:u8 | length:u16 LE | payload | CRC16:u16 LE`。
CRC-16-CCITT (0x1021, 初期値 0xFFFF) は type / length / payload を覆う。全整数は little endian。最大ペイロード512、v16の各メッセージは固定長。
実装正本: `link/include/ver002_usb.hpp` と `link/py/ver002_usb_proto.py`。

| Type | 方向 | payload (順番) |
| --- | --- | --- |
| 0xA0 HELLO_REQUEST | PC→Core | version:u8, request_id:u32 (5 bytes) |
| 0xA1 PING | PC→Core | 同上 |
| 0x20 HELLO | Core→PC | version, capabilities, bus_state, nodes, joints (各u8), boot_id:u32, request_id:u32 (13 bytes) |
| 0x22 ACK/NACK | Core→PC | version, command, result (各u8), boot_id:u32, request_id:u32 (11 bytes) |
| 0x21 SNAPSHOT | Core→PC | version:u8, boot_id, seq, uptime_ms, period_us, scan_us, tx_drops (各u32), 12 × NodeSample (241 bytes) |

NodeSample (18 bytes、順序): id:u8, status:u8, error:u8, raw:u16, goal:u16, voltage_dv:u8, current_raw:u16, speed_raw:u16, load_raw:u16, temp_c:u8, torque:u8, moving:u8, servo_status:u8。
ID の順序: 11–15、21–25、19、29。status 0=ok、1=timeout、2=device_error、3=invalid_reply。error は status=2 の時だけ非ゼロ。正常サーボ raw は0..4095、足裏・欠測では raw=0xFFFF、他のフィードバック欄は0（画面では null）。
SM105BL はアドレス40から31バイトを一括 READ。目標・現在位置、V=電圧値/10、A=電流値×0.0065（以前の実装と同じ換算）、W=V×A の推定値、速度・負荷の生値、温度、トルク有効・移動状態を利用する。全軸角度=(raw−2048)×360/4096、符号は Fusion に合わせて組み立てた仕様。目標角は torque=1 かつ有効範囲のときだけ表示。負荷値はトルク実測値ではない。
capabilities=3（読み取り専用 + 拡張フィードバック）。bus_state 0=ready、1=Grove電源初期化失敗、2=FT-SCSチェックサム自己検査失敗。
ACK result 0=ok、1=bad version、2=unsupported。HELLO は request_id の一致自体が応答確認。旧コマンド番号は無視し、v16の予約領域 0xA2..0xAF は unsupported。実機への書込コマンドは存在しない。

## 復旧・タスク設計

- USB COM を握るのは Python のみ。HELLO を要求し、version / capability / 機器数 / request_id 検証後に受信開始。PING は1秒に1回、ACK のIDと boot_id を確認。再起動・3秒応答なしは旧値を無効化し再ハンドシェイク、6秒確立失敗は同じ COM を再オープン。USB例外も再オープン。自動で他のデバイスの COM を探さない。
- 両端ともフレームを蓄積して長さと CRC を検証し、破損したフレームを捨てて再同期。途中までのパケットは200ms無通信で破棄。PC側は連番の飛び、重複・逆順、CRC/ヘッダー/ペイロード異常を数える。CoreS3 は boot_id と u32 seq を付与（wrap対応）。
- CoreS3 の RS485 読み取りと USB タスクを分離。USB は最新の完全なスイープだけ送り、満杯なら古い値を溜めない。USB タスクから RS485 の write/torque/EEPROM を行う経路はない。USB 切断しても読み取りスイープは続く。これはサーボの非常停止ではない。
- 疎通のスイープは現段階で全12機器を順次チェックして500ms待つ。period_us はスイープ開始間隔、scan_us は全機器の読取時間、uptime_ms は完了時刻、tx_drops は CoreS3 の送信失敗/スキップの累計（非接続中は数えない）。歩行の制御周期ではない。
- PC はPINGとサンプルの鮮度を別々に追う。3秒新スイープが来なければ、USB接続中でも全機器の現在値は未取得にする。Hubは `ver002/state` 専用イベントを受け、ブリッジ自体の無応答も3秒で無効化。Socket.IO の `m5/cmd` は記録開始/停止のみ受け付け、実機制御指令は無視する。
- 元の脚部モニター、電源・関節グラフ、カメラ、記録・再生、通信診断を使用する。記録は `link/data/recordings` に明示開始から保存し、同一サンプルの重複は記録しない。切断時は記録を停止する。足圧・IMU・制御時の安全動作は未実装。
- 旧ローカル記録は必要なら `atom-rt/data/recordings` と `atom-rt/data/policy_traces` の中身をそれぞれ `link/data/recordings` と `link/data/policy_traces` にコピーする。既存の記録形式と Isaac 用ルートは維持。
- 旧ハードウェア用ブリッジとファームは削除し、実験データやシミュレーションは維持する。旧版のコードが必要なら Git 履歴を参照する。

## 検証

```powershell
python core-rt/tests/run_ver002_tests.py
# Linux/macOS の仮想シリアル + Socket.IO 実プロセス試験（requests, pyserial, flask-socketio が必要）
python link/tests/test_ver002_bridge_integration.py
# Node 22.18+ / 24
cd robotics-hub
node --test tests/ver002-history.test.mjs
npm run build
```
C++ホストテスト、ファームのホスト構文検査、およびC++とPythonのワイヤ形式照合、バイト分割・連結・CRC破損・途中切れ・再接続・欠測・旧指令拒否の回帰テスト。
ESP32 ビルド・実機USB/RS485・長時間試験はホスト試験と別に確認する。
