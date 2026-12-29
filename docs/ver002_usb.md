# Ver_002 USB ver 19 — CoreS3 ↔ サブPC

RS485 単一バス（[確定配線・ID](ver002_wiring.md)）の USB 側の契約。
旧 ver 14/15 のバイナリフレームを継承するが、ペイロードは別。通常は読み取り専用。明示的に有効化した右脚初期動作確認のみ SM105BL を駆動でき、左右足裏の4点荷重も読み取り。新機体に旧制御用 USB 指令を流さない。

## 起動（Windows / サブPC）

1. 旧 USB 自動監視（トレイから終了。一時停止できない場合は `just usb-watch-off`）、旧 `npm run dev:m5`、シリアルモニタ、他の COM 利用ツールを終了する。これらは新ブリッジと同時に使わない。
2. CoreS3 の電源・配線を確認し、サーボを動作させない状態で、CoreS3 に新しいファームをビルド・書き込む。旧 v16/v17/v18 とは互換性がない。CoreS3 と PC を必ず同じ PR に更新する。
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

## 実機搭載の足圧ファーム

右足 ID19 は `atom-foot` の `pio run -e rs485-foot-right -t upload`、左足 ID29 は `pio run -e rs485-foot-left -t upload`。試験用と同じファームなので既に書込み済みなら変更不要。左右を取り違えず、USBとベースの二重給電を避ける。片足のみ接続でもHubにその足の値が表示される。通常CoreS3は `pio run -e ver002 -t upload` を使用し、Hub/ブリッジも同じコミットに更新する。足裏を一つずつ押して表示位置・荷重の変化を確認する。実機校正の前に歩行制御へ使用しない。

## フレーム

既存の `link/include/usb_frame.hpp` / `link/py/usb_frame.py` と同じ:
`AA 55 | type:u8 | length:u16 LE | payload | CRC16:u16 LE`。
CRC-16-CCITT (0x1021, 初期値 0xFFFF) は type / length / payload を覆う。全整数は little endian。最大ペイロード512、v19の各メッセージは固定長。
実装正本: `link/include/ver002_usb.hpp` と `link/py/ver002_usb_proto.py`。

| Type | 方向 | payload (順番) |
| --- | --- | --- |
| 0xA0 HELLO_REQUEST | PC→Core | version:u8, request_id:u32 (5 bytes) |
| 0xA1 PING | PC→Core | 同上 |
| 0x20 HELLO | Core→PC | version, capabilities, bus_state, nodes, joints (各u8), boot_id:u32, request_id:u32, session:u32 (17 bytes) |
| 0x22 ACK/NACK | Core→PC | version, command, result (各u8), boot_id:u32, request_id:u32 (11 bytes) |
| 0xA5 CONTROL | PC→Core | version:u8, request_id:u32, boot_id:u32, session:u32, op:u8, mask:u8, target:u16 (17 bytes) |
| 0x21 SNAPSHOT | Core→PC | version:u8, boot_id, seq, uptime_ms, period_us, scan_us, tx_drops (各u32), 12 × NodeSample, ControlState, 2 × FootSample (294 bytes) |

NodeSample (18 bytes、順序): id:u8, status:u8, error:u8, raw:u16, goal:u16, voltage_dv:u8, current_raw:u16, speed_raw:u16, load_raw:u16, temp_c:u8, torque:u8, moving:u8, servo_status:u8。
ID の順序: 11–15、21–25、19、29。status 0=ok、1=timeout、2=device_error、3=invalid_reply、4=not_polled（駆動中の非対象機器）。error は status=2 の時だけ非ゼロ。正常サーボ raw は0..4095、足裏・欠測では raw=0xFFFF、他のフィードバック欄は0（画面では null）。
FootSample (17 bytes、順序): mv:u16[4], grams:u16[4], saturated_mask:u8。右 ID19、左 ID29 の順。各配列は A0=つま先左、A1=つま先右、A2=かかと右、A3=かかと左。足裏 NodeSample の status=ok は識別と電圧READ両方成功を意味し、それ以外は FootSample 全ゼロ（Hubでは欠測）。ADC未取得は status=2 / error=0x40。CoreS3は旧DF9-40@2kgの対数補間表を5V・10kΩ分圧前提で換算、1g単位に丸める。飽和は saturated_mask の各bitで表し、Hubの2.00+、合計≥表示に反映。飽和時は圧力中心を表示しない。未校正の概算で、未接続アナログ入力の検出はできない。USBに生電圧も保持する。

SM105BL はアドレス40から31バイトを一括 READ。目標・現在位置、V=電圧値/10、A=電流値×0.0065（以前の実装と同じ換算）、W=V×A の推定値、速度・負荷の生値、温度、トルク有効・移動状態を利用する。全軸角度=(raw−2048)×360/4096、符号は Fusion に合わせて組み立てた仕様。目標角は torque=1 かつ有効範囲のときだけ表示。負荷値はトルク実測値ではない。
capabilities=14（拡張フィードバック + 右脚動作確認 + 足圧フィードバック）。bus_state 0=ready、1=Grove電源初期化失敗、2=FT-SCSチェックサム自己検査失敗。
ACK result 0=ok、1=bad version、2=unsupported。HELLO は request_id の一致自体が応答確認。旧コマンド番号は無視し、0xA5 以外の予約領域は unsupported。制御は CoreS3 が HELLO ごとに生成する session と boot_id、増加する request_id を照合する。ControlState は request_id:u32, mode:u8, mask:u8, unconfirmed:u8, fault:u8, fault_ch:u8, targets:u16[5]（19 bytes）。fault_ch=255 は軸指定なし。mode=0停止,1保持,2移動,3異常。unconfirmed はトルクOFF未確認ビット（右脚 ch0..4）。
op=1 ARM（mask=1/2/4/8/16/31 のみ）、2 ZERO、3 PLUS、4 MINUS、5 STOP、6 LEASE、7 TARGET（選択済み1軸の mask=1/2/4/8/16 と絶対 target count）。ARM/TARGET 以外 mask=0、TARGET 以外 target=0。targets は最終目標、非選択軸・非駆動時は0xFFFF。CONTROL は USB ACK ではなく、スイープ内の ControlState.request_id で処理済みを確認する。成功/異常は mode/fault で判定する。

## 復旧・タスク設計

- USB COM を握るのは Python のみ。HELLO を要求し、version / capability / 機器数 / request_id 検証後に受信開始。PING は1秒に1回、ACK のIDと boot_id を確認。再起動・3秒応答なしは旧値を無効化し再ハンドシェイク、6秒確立失敗は同じ COM を再オープン。USB例外も再オープン。自動で他のデバイスの COM を探さない。
- 両端ともフレームを蓄積して長さと CRC を検証し、破損したフレームを捨てて再同期。途中までのパケットは200ms無通信で破棄。PC側は連番の飛び、重複・逆順、CRC/ヘッダー/ペイロード異常を数える。CoreS3 は boot_id と u32 seq を付与（wrap対応）。
- CoreS3 の RS485 読み取りと USB タスクを分離。USB は最新の完全なスイープだけ送り、満杯なら古い値を溜めない。USB タスクはセッション付き制御要求を1件だけ保管し、RS485 書込はループの専用コントローラだけが実行する。EEPROM 書込なし。USB 切断で操作リースが失効し、対象トルクOFFと読戻しを試行する。これは安全規格の非常停止ではない。
- 疎通のスイープは現段階で停止中は全12機器を順次チェックして50ms待つ。駆動中は制御対象を優先して別途安全監視し、テレメトリでは右脚5軸を読み、左脚サーボは未取得とする。両足は読み取り専用で各スイープに含め、識別と電圧READの間および各ノードの後でリース検査を行う（各READの応答待ち最大25ms）。足の欠測は右脚制御の異常判定には使用しない。period_us はスイープ開始間隔、scan_us は全機器の読取時間、uptime_ms は完了時刻、tx_drops は CoreS3 の送信失敗/スキップの累計（非接続中は数えない）。歩行の制御周期ではない。
- PC はPINGとサンプルの鮮度を別々に追う。3秒新スイープが来なければ、USB接続中でも全機器の現在値は未取得にする。Hubは `ver002/state` 専用イベントを受け、ブリッジ自体の無応答も3秒で無効化。Socket.IO の `m5/cmd` は記録開始/停止のみ受け付け、実機制御指令は無視する。実機専用の `ver002/control` は明示有効化時にローカルPCとプライベートLANからの操作を受け付ける。
- 元の脚部モニター、電源・関節グラフ、カメラ、記録・再生、通信診断を使用する。記録は `link/data/recordings` に明示開始から保存し、同一サンプルの重複は記録しない。切断時は記録を停止する。足圧は既存の左右足裏パネルに4点と合計、圧力中心を表示し、同じ記録フレームにも保存する。IMU・歩行制御は未実装。
- 旧ローカル記録は必要なら `atom-rt/data/recordings` と `atom-rt/data/policy_traces` の中身をそれぞれ `link/data/recordings` と `link/data/policy_traces` にコピーする。既存の記録形式と Isaac 用ルートは維持。
- 旧ハードウェア用ブリッジとファームは削除し、実験データやシミュレーションは維持する。旧版のコードが必要なら Git 履歴を参照する。

## 右脚の初期動作確認（任意）

**実機に対して安全が確認された機能ではない。** 機体（脚・骨盤）を独立した治具で支持して落下やリンクの干渉を防ぎ、可動部から退避する。サーボ電源を直ちに遮断できる手段を用意する。トルクOFFで脚が落ちうるため、停止ボタンだけを安全対策にしない。初回は単軸・無負荷で確認し、異常時は電源遮断。まず一軸ずつ確認した後に右5軸を試す。

通常の起動はモニターのみ。有効にする場合はサブPCの PowerShell で、既存ブリッジを停止してから:

```powershell
cd robotics-hub
$env:VER002_SERIAL_PORT = "COM10"
$env:VER002_ENABLE_RIGHT_TEST = "1"
npm run dev:ver002
```

http://localhost:5173/m5-telemetry?source=ver002 の「脚」タブに専用パネルが出る。Isaac、記録再生からは操作不可。iPadも同じLANから追加設定なしで操作可能。使用後は停止・トルクOFFを確認し、電源を遮断してブリッジを終了。次回通常起動前に `Remove-Item Env:VER002_ENABLE_RIGHT_TEST -ErrorAction SilentlyContinue`。

1. 対象の右脚1軸（ID 11〜15）または5軸を選択し、角度が設計範囲に入っていることを確認。右ひざは 0〜130° が設計値。例えば −31.8° なら駆動拒否する。電源を切って支持した状態で取り付け方向・中立・物理干渉を調べる。コードによる符号反転、零点調整、強制復帰はしない。
2. 支持・退避・電源遮断手段を確認し「トルクON（現在位置保持）」を押す。CoreS3 は全対象を事前確認し、各軸の直前の現在位置を最初の目標にする。目標書込みによりトルクが入るため、設定の書込みと読戻しは先に行う。
3. 指令角バーのつまみをドラッグするか、「ゆっくり0°へ」または単軸の「±約2°」を押す。移動中も新しい目標へ更新可能。指令バーは最終目標、グラフの指令はサーボに送った中間指令。現在方向・符号・0°での姿勢を実機と照合。終了時は保持し、勝手に別の動作へ移らない。
4. 「停止・トルクOFF」で終了。異常がラッチされた場合は原因を取り除いた後、トルクOFF確認後に停止ボタンで解除する。停止未確認の表示がある場合は電源を遮断する。通信途絶時も同様に状態を確認できない。

CoreS3 の試験用制限（実機未調整、性能保証ではない）:
- 右脚 ID11〜15 以外は書込み禁止、ブロードキャスト・EEPROM・校正・範囲外角指定なし。起動時/停止中または駆動非対象の右サーボに意図しないトルクONを検出した場合は OFF を試み、異常をラッチする。
- URDF 設計可動範囲をカウントへ内側丸め。速度目標約6°/s、独立した軸別速度・加速度制限で指令を変更し、1回の目標増分は4カウント以下。遅延を取り戻すための急な指令はしない。速度SRAM=69、加速度SRAM=1、トルク制限SRAM=250/1000。機器設定読戻し必須。全軸共通2048=0°。設定単位や実機の挙動は無負荷で確認する。
- 選択軸の異常応答、範囲外、非静止、モード非0、電圧10〜13V外、温度55°C超、報告電流約1.495A超、指令追従誤差約8°超などを検知したらトルクOFFを試行。中間指令から約3°を超える遅れでは指令更新を一時停止し、4秒以上継続した場合は異常停止。約3°以内の残差は表示を維持し、厳密な到達・速度ゼロ判定による停止はしない。書込応答喪失でも書込み済みと仮定する。OFFの読戻しが得られなければ未確認ビットを保持し再試行する。再アーム不可。
- GUI 操作権は一つのタブのみ。ブラウザの非表示・離脱・切断、データ停止時に停止。デスクトップでのフォーカス喪失でも停止する（タッチ端末は非表示を使用）。PCブリッジは650msで操作リースを失効、CoreS3 は独自に900msの期限を検査（通信・処理の遅延があるため厳密な停止時間の保証ではない）。PINGとは別であり、再接続で自動再始動しない。
- 25%設定は実測トルクの保証ではなく、低速でも挟まれ・落下・機械干渉の危険がある。機器電源遮断が最終手段。車輪モード・実機の符号・温度/電流換算・トルク・機械的ストッパーは必ず実機で確認する。

### iPadから操作（同じ信頼できるLANのみ）

サブPCで上記の通常の右脚動作確認を起動し、Vite の Network に表示された家庭内LANのURL（例: `http://192.168.100.126:5173`）に `/m5-telemetry?source=ver002` を付けてiPadで開く。操作コードやIPアドレスの事前設定は不要。駆動操作を有効にしたPCは信頼できる家庭内LANでのみ使い、インターネットに公開しない。PCとiPadの同時駆動は不可。

## 検証

```powershell
python core-rt/tests/run_ver002_tests.py
# Linux/macOS の仮想シリアル + Socket.IO 実プロセス試験（requests, pyserial, flask-socketio が必要）
python link/tests/test_ver002_bridge_integration.py
# Node 22.18+ / 24
cd robotics-hub
node --test tests/ver002-history.test.mjs tests/ver002-foot.test.mjs
npm run build
```
C++ホストテスト、ファームのホスト構文検査、およびC++とPythonのワイヤ形式照合、バイト分割・連結・CRC破損・途中切れ・再接続・欠測・旧指令拒否の回帰テスト。
右脚については模擬バスで範囲外・リース切れ・ACK喪失・停止未確認・増分・5軸選択・再駆動拒否を検証する。ESP32 ビルドと実機USB/RS485・長時間試験は区別する。
