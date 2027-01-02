# Ver_002 USB ver 20 — CoreS3 ↔ サブPC

RS485 単一バス（[確定配線・ID](ver002_wiring.md)）の USB 側の契約。
通常の `ver002` で左右足裏の荷重を読み、Hub から両脚10軸を選択できる。
[関節操作・通信診断](ver002_joint_control_v20.md)も参照。

## 起動（Windows / サブPC）

[USB 自動監視の登録と使い方](ver002_usb_watch.md)。登録後は自動起動と手動起動を重ねない。
自動監視中に書き込むときはトレイから一時停止する。以下は手動起動の手順。

1. 旧 USB 自動監視（トレイから終了。一時停止できない場合は `just usb-watch-off`）、旧 `npm run dev:m5`、シリアルモニタ、他の COM 利用ツールを終了する。これらは新ブリッジと同時に使わない。
2. CoreS3 の電源・配線を確認し、サーボを動作させない状態で、CoreS3 に新しいファームをビルド・書き込む。旧ファームでは駆動できない。CoreS3 と PC を必ず同じ PR に更新する。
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
CRC-16-CCITT (0x1021, 初期値 0xFFFF) は type / length / payload を覆う。全整数は little endian。最大ペイロード512、v20の各メッセージは固定長。
実装正本: `link/include/ver002_usb_v20.hpp` と `link/py/ver002_usb_v20.py`。

| Type | 方向 | payload (順番) |
| --- | --- | --- |
| 0xA0 HELLO_REQUEST | PC→Core | version:u8, request_id:u32 (5 bytes) |
| 0xA1 PING | PC→Core | 同上 |
| 0x20 HELLO | Core→PC | version, capabilities, bus_state, nodes, joints (各u8), boot_id:u32, request_id:u32, session:u32 (17 bytes) |
| 0x22 ACK/NACK | Core→PC | version, command, result (各u8), boot_id:u32, request_id:u32 (11 bytes) |
| 0xA6 CONTROL | PC→Core | version:u8, request_id:u32, boot_id:u32, session:u32, op:u8, mask:u16, target:u16 (18 bytes) |
| 0xA7 TARGETS | PC→Core | CONTROL の target を u16[10] に拡張 (36 bytes) |
| 0x23 TIMING | Core→PC | 周期・取得時間などの診断 (53 bytes) |
| 0x24 IMU | Core→PC | 腰の BMI270、4件ずつ（任意、80 bytes） |
| 0x21 SNAPSHOT | Core→PC | version:u8, boot_id, seq, uptime_ms, period_us, scan_us, tx_drops (各u32), 12 × NodeSample, ControlState, 2 × FootSample (306 bytes) |

NodeSample (18 bytes、順序): id:u8, status:u8, error:u8, raw:u16, goal:u16, voltage_dv:u8, current_raw:u16, speed_raw:u16, load_raw:u16, temp_c:u8, torque:u8, moving:u8, servo_status:u8。
ID の順序: 11–15、21–25、19、29。status 0=ok、1=timeout、2=device_error、3=invalid_reply、4=not_polled（駆動中の非対象機器）。error は status=2 の時だけ非ゼロ。正常サーボ raw は0..4095、足裏・欠測では raw=0xFFFF、他のフィードバック欄は0（画面では null）。
FootSample (17 bytes、順序): mv:u16[4], grams:u16[4], saturated_mask:u8。右 ID19、左 ID29 の順。各配列は A0=つま先左、A1=つま先右、A2=かかと右、A3=かかと左。足裏 NodeSample の status=ok は識別と電圧READ両方成功を意味し、それ以外は FootSample 全ゼロ（Hubでは欠測）。ADC未取得は status=2 / error=0x40。CoreS3は旧DF9-40@2kgの対数補間表を5V・10kΩ分圧前提で換算、1g単位に丸める。飽和は saturated_mask の各bitで表し、Hubの2.00+、合計≥表示に反映。飽和時は圧力中心を表示しない。未校正の概算で、未接続アナログ入力の検出はできない。USBに生電圧も保持する。

SM105BL はアドレス40から31バイトを一括 READ。目標・現在位置、V=電圧値/10、A=電流値×0.0065（以前の実装と同じ換算）、W=V×A の推定値、速度・負荷の生値、温度、トルク有効・移動状態を利用する。全軸角度=(raw−2048)×360/4096、符号は Fusion に合わせて組み立てた仕様。目標角は torque=1 かつ有効範囲のときだけ表示。負荷値はトルク実測値ではない。
capabilities=250（拡張フィードバック + 足圧 + 関節制御 + 全軸対応 + 角度範囲分離 + 全軸の角度余裕）。bus_state 0=ready、1=Grove電源初期化失敗、2=FT-SCSチェックサム自己検査失敗。
PING の ACK は result=0 で成功。HELLO ごとに生成する session と boot_id、増加する request_id を照合する。
ControlState は request_id:u32, mode:u8, mask:u16, unconfirmed:u16, fault:u8, fault_ch:u8, targets:u16[10]（31 bytes）。
fault_ch=255 は軸指定なし。mode=0停止,1保持,2移動,3異常。unconfirmed はトルクOFF未確認ビット。
op=1 ARM、2 ZERO、3 PLUS、4 MINUS、5 STOP、6 LEASE、7 TARGET、8 TARGETS。
targets は最終目標、非選択軸・非駆動時は0xFFFF。CONTROL は USB ACK ではなく、スイープ内の ControlState.request_id で処理済みを確認する。成功/異常は mode/fault で判定する。

## 復旧・タスク設計

- USB COM を握るのは Python のみ。HELLO を要求し、version / capability / 機器数 / request_id 検証後に受信開始。PING は1秒に1回、ACK のIDと boot_id を確認。再起動・3秒応答なしは旧値を無効化し再ハンドシェイク、6秒確立失敗は同じ COM を再オープン。USB例外も再オープン。自動で他のデバイスの COM を探さない。
- 両端ともフレームを蓄積して長さと CRC を検証し、破損したフレームを捨てて再同期。途中までのパケットは200ms無通信で破棄。PC側は連番の飛び、重複・逆順、CRC/ヘッダー/ペイロード異常を数える。CoreS3 は boot_id と u32 seq を付与（wrap対応）。
- CoreS3 の RS485 読み取りと USB タスクを分離。USB は最新の完全なスイープだけ送り、満杯なら古い値を溜めない。USB タスクはセッション付き制御要求を1件だけ保管し、RS485 書込はループの専用コントローラだけが実行する。EEPROM 書込なし。USB 切断で操作リースが失効し、対象トルクOFFと読戻しを試行する。これは安全規格の非常停止ではない。
- 疎通のスイープは現段階で停止中は全12機器を順次チェックして50ms待つ。駆動中は制御対象を優先して別途安全監視し、監視結果を表示にも使い、残りの軸も読み取る。両足は読み取り専用で各スイープに含め、識別と電圧READの間および各ノードの後でリース検査を行う（各READの応答待ち最大25ms）。足の欠測は関節制御の異常判定には使用しない。period_us はスイープ開始間隔、scan_us は全機器の読取時間、uptime_ms は完了時刻、tx_drops は CoreS3 の送信失敗/スキップの累計（非接続中は数えない）。歩行の制御周期ではない。
- PC はPINGとサンプルの鮮度を別々に追う。3秒新スイープが来なければ、USB接続中でも全機器の現在値は未取得にする。Hubは `ver002/state` 専用イベントを受け、ブリッジ自体の無応答も3秒で無効化。Socket.IO の `m5/cmd` は記録開始/停止のみ受け付け、実機制御指令は無視する。実機専用の `ver002/control` はローカルPCとプライベートLANからの操作を受け付ける。
- 元の脚部モニター、電源・関節グラフ、カメラ、記録・再生、通信診断を使用する。記録は `link/data/recordings` に明示開始から保存し、同一サンプルの重複は記録しない。切断時は記録を停止する。足圧は既存の左右足裏パネルに4点と合計、圧力中心を表示し、同じ記録フレームにも保存する。[腰 IMU](ver002_waist_imu.md) は独立して USB 自動記録に保存する。歩行制御は未実装。
- 旧ローカル記録は必要なら `atom-rt/data/recordings` と `atom-rt/data/policy_traces` の中身をそれぞれ `link/data/recordings` と `link/data/policy_traces` にコピーする。既存の記録形式と Isaac 用ルートは維持。
- 旧ハードウェア用ブリッジとファームは削除し、実験データやシミュレーションは維持する。旧版のコードが必要なら Git 履歴を参照する。

## 関節動作確認

「脚」で対象を選び「トルクON（現在位置保持）」を押す。初回は機体を外部支持して単軸から試す。
「停止・トルクOFF」で解除する。OFF が確認できない場合はサーボ電源を遮断する。
[操作方法と検証手順](ver002_joint_control_v20.md)。

CoreS3 の試験用制限（実機未調整、性能保証ではない）:
- ID11〜15・21〜25 以外は書込み禁止、ブロードキャスト・EEPROM・校正・指令範囲外の外部目標なし。起動時/停止中または駆動非対象のサーボに意図しないトルクONを検出した場合は OFF を試み、異常をラッチする。
- [実機の指令・保持・実測範囲](ver002_joint_control_v20.md)をカウントへ内側丸め。速度目標約6°/s、独立した軸別速度・加速度制限で指令を変更し、1回の目標増分は4カウント以下。遅延を取り戻すための急な指令はしない。速度SRAM=69、加速度SRAM=1、トルク制限SRAM=400/1000。機器設定読戻し必須。旧25%設定からの初回ARMでは選択軸の変更分のみ書き込み、以後は一致時に省略する。CoreS3・ブリッジ・Hubは同一版に更新する（contextの設定値は参照値、ARMと異常診断の読戻し値が実値）。全軸共通2048=0°。設定単位や実機の挙動は無負荷で確認する。
- 選択軸の異常応答、範囲外、非静止、モード非0、電圧10〜13V外、温度55°C超、報告電流約1.495A超、指令追従誤差約8°超などを検知したらトルクOFFを試行。Ver_002 の中間指令から68 count（約5.98°）を超える遅れでは指令更新を一時停止し、4秒以上継続した場合は異常停止。68 count以内の残差は表示を維持し、厳密な到達・速度ゼロ判定による停止はしない。書込応答喪失でも書込み済みと仮定する。OFFの読戻しが得られなければ未確認ビットを保持し再試行する。再アーム不可。
- GUI 操作権は一つのタブのみ。ブラウザの非表示・離脱・切断、データ停止時に停止。デスクトップでのフォーカス喪失でも停止する（タッチ端末は非表示を使用）。PCブリッジは650msで操作リースを失効、CoreS3 は独自に900msの期限を検査（通信・処理の遅延があるため厳密な停止時間の保証ではない）。PINGとは別であり、再接続で自動再始動しない。
- 40%設定は実測トルクの保証ではなく、低速でも挟まれ・落下・機械干渉の危険がある。機器電源遮断が最終手段。車輪モード・実機の符号・温度/電流換算・トルク・機械的ストッパーは必ず実機で確認する。

### iPadから操作（同じ信頼できるLANのみ）

サブPCで上記の通常の関節動作確認を起動し、Vite の Network に表示された家庭内LANのURL（例: `http://192.168.100.126:5173`）に `/m5-telemetry?source=ver002` を付けてiPadで開く。操作コードやIPアドレスの事前設定は不要。ブリッジを起動したPCは信頼できる家庭内LANでのみ使い、インターネットに公開しない。PCとiPadの同時駆動は不可。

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
両脚については模擬バスで範囲外・リース切れ・ACK喪失・停止未確認・増分・10軸選択・再駆動拒否を検証する。ESP32 ビルドと実機USB/RS485・長時間試験は区別する。

### Ver_002 の USB 送信と実験016

実測（313 B）、周期診断（60 B）、該当時の Feedback 異常詳細（53 B）をそれぞれの CRC と
フレーム境界を維持したまま1回の書込みにまとめる。USB パケット単位の到達保証はない。
送信リングは起動時に 2048 B を確保し、失敗時は 640 B を試す。投入上限は 640 B。
実測は応答用に 32 B を残し、ARM 診断と IMU、USB 診断は残量が 32 B 以下のときだけ投入する。
未送信の実測をキューに積まず、部分書込みの残りだけを送らない。ARM 診断は同一の実測につき
最大3回まで別の USB 周期で試す。制御ループからの USB 書込みは行わない。

実験015と比較する項目は次の2つ。実機とブリッジを同じ版にし、同じ軸数、保持時間、電源状態の
区間を切り出す。通常の事前確認、機体支持、停止と全軸 OFF 確認を維持する。

1. diagnostics.jsonl の usb で欠落数と CRC エラー増分を調べ、usb_tx の送信状況と照合する。
   欠落率は同じ boot_id・epoch 内の区間で、欠落数を受信数と欠落数の合計で割る。
2. events.jsonl の FEEDBACK_STALE、protective_hold と実測受信間隔を照合する。
   保護移行時は試験を中止し、再開を繰り返さない。停止後の OFF_REPORTED まで確認する。

[記録項目と解釈](../link/schema/ver002_take_v1.md)を参照。

### Phase 6–7: HWCDCコア配置と送信進捗の回復

実験002（2027-01-02、サーボ電源ON・トルクOFF）では、欠番を伴う14区間すべてで
PING直後に通信が再開した。373 Bの実測＋周期診断と18 BのACKがまとまって届いた。
原因を断定せず、USBタスク内でリングを確保して HWCDC::begin を呼ぶことで、USB ISRの
割り当て元をCore 0に統一する。RS485・安全監視・IMUの配置や周期は変更しない。

リング使用量が正で、受理累計−使用量（排出量の推定）が10 ms以上進まない場合、
USBタスクから送信IN-empty割り込みを再有効化する。FIFOが書込み可能な場合のみ
HWCDCと同じ低レベルのFIFO flushを行う。接続中のみ、最短10 ms間隔、待機・
ダミーデータ書込み・Serial.flush()・リングの破棄・USBリセット・古いデータの再送は
行わない。空き量0（取得失敗と区別できない）など不正な観測では再駆動しない。
物理リング2048 B、投入上限640 B、応答予約32 Bおよび全安全閾値は従来どおり。
この10 msは送信再駆動間隔であり、通信異常の新しい判定閾値ではない。

0x27は変更せず、同じ診断周期に後続の任意フレーム0x28を別の空きUSB tickで送る。
新しいスキーマは21 B、CRC付き（version:u8, boot_id/kicks/stalls/max_stall_ms:u32,
pending_bytes:u16, usb_init_core/loop_core:u8）。ACK・実測・異常詳細・IMUより低優先。
FWとbridgeを同じコミットに更新すること（旧bridgeは0x28を未知ヘッダーと数える）。
0x28の受信は実測の鮮度、heartbeat、lease、操作権を更新しない。

診断の init_core は HWCDC::begin の呼出し元であり、ISR実行そのものの測定ではない。
max_stall_ms はリング排出停止の観測最大値（USB tick精度）で、物理USB到達保証ではない。
実機ではまず実験002を同条件で再実行し、Wiresharkの滞留時間、欠番、CRC、PING、
diagnostics.jsonl の usb_tx / usb_progress を照合する。トルクONは改善と停止機能の
確認後に進め、保護保持が発生したら中止する。

## テレメトリのスケジューリング（実験004、Phase 1–5）

実験004の10軸保持では USB 欠番・CRC が0でも、制御周期約61.8ms、
スナップショット周期約303.3ms（取得処理約242ms）だった。
左右の足識別・電圧 READ の間に呼ぶ `step()` が、25ms以上経過していれば
全対象軸の安全確認を再実行する構造だった。CPU使用率そのものは未計測。

- **全10軸駆動**: ARMの検証完了または全軸安全監視・指令処理完了の連番を公開トリガーにする。
  同じ監視結果では新しいスナップショットを作らない。全軸の最終チェック済み取得時刻を維持し、
  足圧処理後に有効なキャッシュをコピーする。RS485の単一所有者を維持。
- 足は従来どおり各電圧 READ の前に識別 READ を行う。各取引の前後に既存安全監視を
  サービスする。最古の実測の監視期限から、背景取引と次の安全 READ 用に
  2 × (25msの既存返信タイムアウト + 3msの送受信余裕) + 2msを予約する。
  この予約はスケジューリングの見積もりであり、125msの異常判定閾値を変更しない。
  応答遅延・実行ジッタでも従来の期限超過、OFF、読戻しを優先する。
- 余裕が不足した足には既存 NotPolled を使用し、前回の足圧を新しい値として再利用しない。
  足の開始順を交互にし、2回連続で延期が出たら従来の安全確認付き全機器スキャンを1回
  使用して足のポーリングを維持する。アイドル、部分駆動、停止・異常時は従来経路。
  足が欠測・延期の場合は比較を保留する。150msの比較許容時間は変更しない。
- 任意診断 `0x29`（32B）は version/boot/seq/control_us/foot_path_us/publish_us/
  completed_sweeps, foot_age_ms[2]（右・左）、fast/foot_reads/foot_deferred_mask。
  生のスナップショットと0x23/0x27/0x28の形式・USBリング2048B・投入640Bを維持する。
  追加診断が既存の投入上限を超える場合は診断だけ省略する。CoreS3とbridgeを同じ版に更新。
  `control_us` はループ冒頭の制御・受信指令処理時間、`foot_path_us` は足取得経路
  （従来経路では途中の制御処理を含む）、`publish_us` はループ開始から公開直前まで。
  `foot_age_ms` はCoreS3でのREAD完了時刻からの経過でADC測定時刻そのものではない。
  欠測は65535（bridgeはnull）。fast=1は全10軸の最新結果公開経路。
  `foot_deferred_mask` の bit0=右、bit1=左。診断は実測・操作権・heartbeatを更新しない。

### 確認手順

1. ファームとサブPCを同じPRに更新。外部支持、物理電源遮断、全軸OFF状態を確認。
2. トルクOFF、単軸・部分保持の回帰確認後、支持した直立姿勢で全10軸保持。
   実験004と同条件で30秒以上記録し、停止後に全軸OFF読戻しを確認する。
3. diagnostics.jsonl の usb.period_us / sample_gap_ms / seq_gap / CRC、
   timing.control_ms / age_ms、arm_timing.axes[].max_gap_ms、schedule を比較。
   静止時は100ms未満を目標とし、取得時間・欠測率・左右足圧有効率を確認。
   最大監視間隔125ms未満と停止応答の非悪化を確認し、異常時は中止する。
4. Sim目標角追従で実機時刻対応率、角度・足圧比較の継続表示、記録の整合を確認。
   USB再駆動回数・送信拒否やCRCが悪化していないことも確認する。
   その後のみ浅いしゃがみへ進む。ボーレート115200は変更しない。

ホストの模擬UART試験は実測に近い取引時間を注入して、定常時の新規公開と
10回の安全READ/公開、欠測時の旧データ非再利用を検証する。実機の処理時間・
安全性能・足圧有効率を保証するものではない。
