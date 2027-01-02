# ver002_take_v1

1実験は同じ起動IDの実機1セッション。文字列は UTF-8。meta.json の started_at / ended_at は
UTCオフセット付きPC時刻、duration_ns は単調時計の経過時間。experiment_id が一意キー。
counts はストリーム別行数、dropped は記録側の欠落数。name と notes は任意、reason は記録終了理由。
manifest.json は最後に確定し、各ファイルの bytes と sha256 を収録する。同期先では全ファイルを照合する。
context.json に USB 版、boot_id、Gitコミット、ファーム識別子、controls（制御設定）、
joints（ID・ch・機種・指令 command_deg・保持 hold_deg・実測 feedback_deg の上下限）、foot_ids を保存する。
未取得値は null。設定値と実測値は区別する。

## 時系列

各 JSONL 行は {"t_ns":0,"data":{}}。t_ns は記録開始を0とするPC単調時計の受信・観測時刻（ns）。
PC時刻と機体 uptime_ms は直接引き算しない。以下は data の内容。発生していない種別は空ファイル。

- telemetry.jsonl はUSB v20の有効なスナップショット単位。seq、uptime_ms、period_us（走査周期）、
  scan_us（走査時間）、tx_drops（機体側送信欠落累計）、drive、joints、feet。
  drive は request_id、mode、mask（bit=ch）、unconfirmed（OFF未確認）、fault、fault_ch、
  targets（ch順の最終位置カウント。保持開始時は保持値）。seq は32bitで周回する。
- commands.jsonl は op、source、request_id、mask、対象と指令値。要求と受理は別の事象。
- events.jsonl は source、reason、関連 request_id、対象軸 ch、観測値 value、閾値 threshold、unit 等。
  停止要求、受理、OFF確認は別に記録する。観測できない停止原因は UNKNOWN。
- diagnostics.jsonl は通信・記録の状態。機体の0x23は boot_id と seq が一致する行だけを関連付ける。
  control_ms、peak_control_ms、bus_failures、peak_transaction_us、stop_ms、age_ms（ch順）、
  fault_detail を含む。未受信を正常と解釈しない。

## センサー

joints は右5軸、左5軸の順。id、ch、status、error、servo_status（内部状態）、torque（通電）、moving（移動中）。
raw は内蔵位置、goal_raw は目標レジスタ。角度[°]=(count−2048)×360/4096。
target_deg は最終目標、goal_deg は通電中の中間指令、actual_deg は実測。
追従誤差[°]=actual_deg−goal_deg。目標までの残差と混同しない。
speed_raw、load_raw は未換算。負荷を実トルク[N·m]とみなさない。
volt[V]、current_raw、amp[A]（現行換算 0.0065 A/count）、temp_c[℃]。推定電力[W]=volt×amp。
未応答の軸は status を確認し、欠測を集計から除外する。
feet は右19・左29。id、status、error、foot_mv[mV]、foot_grams[g]、foot_saturated_mask（bit=入力番号）。
各4点の順はHub表示の左上、右上、右下、左下。飽和時の荷重は正確な実測値として扱わない。

## 自動記録で停止を追う

- events の USB_HELLO から USB_DISCONNECT、CORE_RESTART または BRIDGE_EXIT までが1実験。
  meta の dropped_by_stream はPCの記録待ち行列で失った行数。INTERRUPTED は復旧分で loss_unknown が真。
- commands の bridge_decision はHubから届いた要求へのPCの判断。dispatch はUSBへの送信準備。
  更新をまとめる場合がある。target_raw は単軸カウントまたはch別カウント。mask=0 の一括操作の対象は直前の保持軸。
- events の stop_requested は停止要求。hub の USER_STOP はボタン、PAGE_HIDE / HIDDEN / BLUR /
  UNMOUNT / BACKGROUND は画面離脱等、UI_STATE_STALE は画面更新遅延、UI_FEEDBACK_STALE は実測の遅延、
  UI_TIMEOUT は処理結果待ち、UI_LINK_LOST / UI_REJECTED / UI_LEASE_FAILED は接続・要求・リースの問題。
  bridge の SOCKET_DISCONNECT は操作元切断、OWNER_EXPIRED は操作更新切れ、FEEDBACK_STALE は実測の遅延、
  COMMAND_TIMEOUT は応答待ち、LINK_NOT_READY は接続条件不足。HEARTBEAT_TIMEOUT は再接続処理の開始。
- 直後の stop の dispatch と core の REQUEST_OBSERVED を request_id で照合する。
  これは機体の応答に同じIDが出た記録。fault、mode、unconfirmed と各軸の torque を併せて確認する。
  OFF_REPORTED / OFF_UNCONFIRMED は状態変化時の機体報告。独立した電源計測ではない。
  未到達の要求、USB切断後の状態、理由のない idle 遷移の原因は UNKNOWN として扱う。
- diagnostics の kind=usb は受信側の通信カウンター、kind=timing は0x23。seq と boot_id で対応付ける。
  controls はPC側ソースに対応する参考設定。ファームから読み戻した値ではない。

### Feedback 異常の詳細（USB v20、任意フレーム 0x25）

- 最初に events.jsonl の data.event が servo_fault の行を探す。diagnostics.jsonl にも
  kind=servo_fault として同じ診断が入る。boot_id と event_id が同じ両行を二重集計しない。
  t_ns はPCでの記録時刻、detected_uptime_ms はCoreS3の検出時刻、seq は診断を受信した
  スナップショットの番号。request_id は検出時の制御状態のID。通信の再送で検出時刻は変わらない。
- channel は0始まり。servo_id と joint で物理軸を識別する。phase は idle（非駆動軸監視）、
  preflight、before_goal、verify_goal、refresh（保持開始中の再確認）、holding、moving、
  protective_hold。elapsed_since_arm_ms は保持処理の開始からの経過時間で、idle では null。
- reasons はファームが判定した全理由。reason_mask の下位ビットから communication_error、
  servo_status_error、undervoltage、overvoltage、overtemperature、overcurrent、
  torque_mismatch、unexpected_torque_on。最後は非駆動軸でトルクONを観測した場合。
  probe_status は ok / timeout / device_error / invalid_reply。異常応答時は device_error を参照し、
  measurement=null は測定不能として扱う。判定理由から機械的な原因までは確定できない。
- measurement は検出した応答の値。位置・目標の raw と度、電流の raw と A、電圧の 0.1V単位と V、
  温度 ℃、servo_status、torque を含む。期待するトルク状態は expected_torque。threshold は
  同じファームの判定値。電流判定には current_raw を使い、A は既存換算の参考値。
  action=torque_off は停止処理を実行したことを示す。unconfirmed_mask は診断受信時のOFF未確認軸。
  以降の OFF_REPORTED / OFF_UNCONFIRMED と drive.unconfirmed も確認する。
- 旧ファームや診断未受信時は従来の feedback のみ。停止後の telemetry や timing.fault_detail=0
  から検出時の値を推測しない。0x25 は異常継続中に各スナップショットに続けて送る。
  USBが切断された場合や受信前に異常解除された場合は、詳細が記録されないことがある。

- 追加の probe_status は feedback_deadline_exceeded（4、応答取得時に監視期限到達、測定値あり）
  と bus_transaction_failed（5、バス取引失敗、測定値なし）。どちらも reason_mask=1 で、
  reasons に具体名を入れる。前者で同一スナップショットの timing があれば deadline_age_ms も残す。
  読取りの前後で別途監視期限を検出した場合は fault=timeout と events の FEEDBACK_DEADLINE_EXCEEDED を参照。

### 保持開始の集計（USB v20、任意フレーム 0x26、124 B）

diagnostics.jsonl の kind=arm_timing を参照。boot_id と arm_request_id が同じ報告は
同じ ARM の経過であり、取引数を合算しない。保持開始の結果、異常変化、継続中は約1秒ごとに送信を試みる。
completed は保持開始成功、arm_ms は成功または失敗判定までの時間。arm_transactions は
refresh_reads（通電済み軸の再確認）と setting_writes（設定書込み）を含み、停止処理を除く。
axes の settings_raw は目標書込み前の読戻し値で、不一致の場合も記録する。未取得なら null。
last_read_ms は最後の読取り所要時間、max_gap_ms は通電中の取得間隔の最大値で、いずれも 65535 ms で飽和する。
deadline_ms は監視期限、deadline_age_ms は期限到達時の経過時間。未検出は null。
旧版や任意フレーム欠落時には記録されない。

### 保護姿勢保持 (CoreS3 v20 capabilities=251)

フレーム長と記録スキーマは変更しない。drive.mode=protective_hold は全選択軸を
通電して最後に確認済みの中間指令に保持している機体報告であり、静止や安全を
保証するものではない。旧 take / caps=250 は従来の停止動作を維持する。
hold_requested は要求、commands dispatch op=hold/resume は送信準備、
mode=protective_hold の observed は受信した機体報告。hold_exit は次に観測した
状態への遷移、duration_ms は受信時刻の差（通信切断中の保持時間を推定しない）。
lease bridge_decision の interval_ms は最後の正常な操作更新からの経過、
timer_late_ms/rtt_ms はブラウザ申告値、core_interval_ms は Bridge の送信準備間隔。
欠測から保持・トルクOFF・電源スイッチ操作を推定しない。

## Isaac Sim 同期の任意ストリーム

USB自動記録中に同期状態を受け取ると次の3本を同じ実験に追加する。従来の実験には存在しない。
各行の t_ns はサブPCでの受信・観測時刻。接続待ちだけの場合はイベントのみで、測定行は0件。
- sim_telemetry.jsonl の data.packet は受信した ver002_compare_v1。10関節、左右床反力、腰、重心、
  RTF、設定、欠測と非対応項目を保持する。connection は同期接続番号。revision はリセット世代。
  同一接続・世代・seq の連続受信は1行。ポーリングで取得した最新値で、物理全ステップではない。
- sim_events.jsonl は接続、選択 selected、適用 applied、転倒判定 fallen、送信保留等の変化。
  実機の安全判定と区別する。転倒判定はサンプル取得時点のSim側の判定。
- comparison.jsonl はSim行ごとの時刻対応表。connection、revision、sim_seq でSim行を、
  real_seq と real_t_ns で同一実験の telemetry.jsonl を参照する。一致度や因果関係を表さない。
  preview（実測姿勢再現）は物理評価から除外し、目標角追従時は selected と sync_mode を確認する。

offset_ns はメインPC単調時計 − サブPC単調時計（直近20往復の最小遅延標本による推定）。
rtt_ns は当該往復の処理時間を除いた遅延。aligned_t_ns は packet.received_ns（Isaac側採取時刻）
から offset_ns とサブPCの実験開始単調時刻を引いた推定値。packet.measured_ns は物理経過時間で別系統。
USB受信時刻が推定値以前で150ms以内の最新行に対応付ける。lag_ns は推定値 − real_t_ns。
USB走査遅延・通信非対称性・RTFは補正しない。複数のSim行が同一のUSB行を参照し得る。
実験開始前・受信時刻より未来（outside_window）、500ms超の遅延（stale_sim）、
直近USBなし（no_recent_usb）は unmatched に理由を残し、実機参照と差は null とする。
混雑時のSim記録キュー投入失敗は dropped_by_stream.sim。Sim書き込み失敗時は sim_record_error=true、
不完全なSimファイルは確定・コピー対象外。既存の実機記録は継続する。

## Sim 比較の自動集計（任意）

Sim ストリームを含む新規実験では、記録ワーカーが次の6ファイルを analysis/ に出力する。
最終確定と非公開 Dropbox へのコピーでは実験本体と同様にバイト数と SHA-256 を照合する。
集計処理だけが失敗した場合は meta.json の sim_analysis_error が true となり、原記録の確定を継続する。

- summary.json は件数、時刻対応率、未対応理由、適用モードの推移（先頭1000件）と各統計。
- joint_statistics.json は ID 別の実測角差（度）、foot_statistics.json は左右・合計荷重差（kg相当）と
  左足の荷重比差（パーセントポイント）。選択・適用とも follow の時刻対応行に限定し、欠測は項目別に除外。
  n は有効件数、mean は実機−Simの平均、mean_abs は平均絶対差、max_abs は最大絶対差。
  同一USB行に複数Sim行が対応した場合もSim行ごとに集計する。角速度や電流からトルクは推定しない。
- sync_statistics.json は lag_ms、rtt_ms、rtf の有効数・平均・絶対値統計。時刻対応率は姿勢の一致度ではない。
- anomalies.json は同期状態の変化や転倒判定への遷移を受信順に先頭1000件まで記録する。t は実験開始からの秒。
- comparison_downsampled.csv は最大1000行。先頭から csv_stride 行ごとに抽出。集計には全行を使う。
  t_s は同じ開始基準の換算Sim採取時刻。j0～9 は ID 11～15、21～25。実機 actual / goal、Sim sim / sim_goal、
  diff は度、amp は A、torque は N·m。床反力は 9.80665 で割って kg 相当とし、左足比率は合計20g相当以上で算出。
  base_z と com_x/y/z は m。非対応・欠測は空欄。follow_pair が0の行は姿勢比較の統計に含めない。

## 腰 IMU（任意）

- USB v20 の 0x24 は little endian の 80 B。boot_id・バッチ連番・累積エラー各 u32、
  4件の (device_us u32, raw i16×6)、version・有効ビット・初期化済み・予約0 各 u8。
  関節スナップショットと独立。機体で100 Hz設定、USBでは4計測ずつまとめる。
- imu.jsonl は1計測につき1行。t_ns はサブPC側の受信処理時刻で、同一バッチの4行はほぼ同時。
  device_us はCoreS3が読んだ時刻（µs、2^32で周回）。seq はバッチ連番、index は0〜3。
  boot_idと連番で区別し、関節のseqとは結合しない。errors は取得失敗累計、gaps はホスト検出の欠落バッチ数。
- raw はチップ軸の加速度3軸（8192 count/g）・角速度3軸（32768 count/2000 deg/s）。
  calibration.matrix はチップから機体への回転行列、bias はチップ軸の静止ジャイロ補正値（rad/s）。
  level/forward/gyro は各補正の実施状況。events.jsonl の source=imu に補正操作を残す。
- 機体軸は前・左・上。accel_m_s2 は比力（水平静止で +Z に 9.80665）、gyro_rad_s は補正後の角速度。
  orientation_wxyz は機体からワールドへの単位四元数、projected_gravity は機体座標の単位重力方向。
  roll_deg / pitch_deg / yaw_deg は度。Yaw は相対角で再初期化時にゼロとなる。
  valid=false では issue に init / read / gravity を残し、推定姿勢は出さない。

## Sim 指令の時刻診断

メインPCの指令判定・採取・受信は perf_counter_ns 基準。サブPCは従来の記録時計を使用する。
sim_events.jsonl の issue が expired の場合、時刻を取得できた指令では判定箇所 stage
（bridge または isaac）、age_ns（判定時刻 − 送信時刻）、limit_ns（500000000）を記録する。
負値は未来、上限超過は期限切れ。Isaac での拒否は packet.sync_ack にも同じ情報を含む。

### USB送受信の切り分け（USB v20）

diagnostics.jsonl の data.kind を使う。CoreS3 とブリッジを同時に更新する。
旧ファームでは usb_tx が無く、旧ブリッジでは未知の 0x27 がヘッダーエラーに数えられる。

- usb は有効な実測ごとに記録する。boot_id と epoch が同じ区間で、seq_gap は直前からの
  欠落数、sample_gap_ms は PC での処理時刻の間隔（初回はどちらも null）。period_us と
  scan_us は機体側の周期と走査時間。tx_drops は機体が見送った実測と実測の書込み失敗の累計。
- rx_reads と rx_bytes は COM 接続後にパーサーに渡した非空の読取り回数とバイト数。
  partial_timeouts と timeout_bytes は既存の 200 ms の受信途中タイムアウトの回数と破棄量。
  crc_by_type は宣言されたフレーム種別ごとの CRC エラー累計（例 0x21 は実測）。
  これらは同じ read に含まれる全フレームを解析した時点の値。dropped_bytes は再同期で
  破棄した量であり、通信路で失われた量と同一ではない。
- usb_tx は USB タスクが空いたときに最短1秒間隔で送る任意の 0x27（109 B、little endian、
  u8 version、u32 × 5 boot_id/seq/tx_drops/accepted_bytes/short_writes、u16 × 2 capacity/min_free、
  u32 × 3 × 7 frames）。seq は最後に送信を試みた実測。受信成功を意味しない。
  同じ boot_id での起動からの累計で、報告自身の書込みは次回に含む。32ビットの周回に注意。
  capacity は送信リング容量、min_free は書込み判断時の最小空きバイト数。
  accepted_bytes はドライバが受け付けた量、short_writes は要求長に達しなかった書込み回数。
- frames は control（HELLO/ACK）、snapshot、timing、feedback、arm、imu、usb_tx の順。
  attempts は試行数、refused は空き不足または滞留防止のための見送り、incomplete は
  書込みを試みたがフレーム末尾に達しなかった回数。再試行も数える。診断のみの欠落で
  実測の tx_drops は増えない。診断を受信しても実測の鮮度、操作権、ハートビートは更新しない。

実験では seq_gap が正の区間で tx_drops と frames.snapshot の増分を確認する。
送信側の失敗が増えず CRC エラーや受信途中タイムアウトが増えた場合、ドライバ受理後から
PC の受信処理までが調査対象になる。この情報だけでは欠落箇所を断定できない。

Phase 6–7: diagnostics の kind=usb_progress は任意の0x28（21 B、little endian）。
boot_id・epochで usb_tx と対応付ける。usb_init_core はUSB初期化の実行コア、
loop_core はArduino setup/RS485ループ側のコア。ISR実行コア自体の直接測定ではない。
kicks は非破壊の送信再駆動回数、stalls は10 ms以上リング排出が進まない観測区間数、
max_stall_ms は最大観測時間、pending_bytes は最後に観測されたリング使用量。
起動からの累積値。0x28は0x27の送信試行カウンターには含めないが受理バイト総量には含む。
この診断は実測鮮度・操作権・heartbeatを更新しない。旧FWでは記録されない。

任意診断 `kind: "schedule"`（USB v20 0x29、Phase 1–5）は同じ boot_id と seq の
実測に対応する。control_us（先頭の指令/制御処理）、foot_path_us（足取得経路）、
publish_us（ループ開始から公開直前）、completed_sweeps（成功した制御更新の累計）、
fast、foot_reads、foot_deferred_mask（右bit0、左bit1）、foot_age_ms（右・左のREAD
完了から公開まで、欠測null）を記録する。ADC計測時刻やPC受信時刻とは異なる。
この診断のみの受信は実測の鮮度や制御権を更新しない。追加診断が欠けても既存記録を継続する。

### 初回異常判定の詳細（任意USB v20 0x2a）

既存の fault、0x23、0x25、0x26、0x27〜0x29 はそのまま。追加レコードは
events.jsonl の `data.event=fault_evidence`（reason=FAULT_EVIDENCE）と
diagnostics.jsonl の `kind=fault_evidence` に保存する。同一 boot_id/event_id
を二重集計しない。イベントの seq は診断を運んだスナップショット、detected_uptime_ms
は停止判定時のCoreS3時刻（u32）。request_id は検出時の指令ID。異常解除やリセット前に
受信できなかった場合、既存の fault しか残らないことがある。

- cause は既存判定の詳細、fault は変更前と同じ大分類。following は
  goal_mismatch / hard_following / goal_mismatch_and_hard_following / sustained_lag。
  legacy な feedback の詳細理由は従来の servo_fault も参照する。
- target_raw は操作目標、commanded_raw は最後に確認した中間指令、measurement.goal_raw
  はサーボの目標レジスタ。error_raw = 実測 − 中間指令、error_deg はその角度換算。
  lag_ms は追従遅れの期間（sustained_lag では判定に使った正確な期間）。
- measurement_source=trigger_reply は判定に使った応答、cached_reply は直前の
  安全監視取得値、none は未取得。sample_age_ms は判定時の取得経過時間、厳密な時刻が
  不明なら null（遅延応答・非駆動軸監視を含む）。取得に失敗した場合 measurement=null。
  speed_raw/load_raw/setting_speed_raw/acceleration_raw/torque_limit_raw は生値。
  トルク制限設定値は実トルクではない。
- register は読み書き/照合失敗のアドレス・サイズ・期待値。書込ACK欠落時に
  未書込と断定しない。settings_readback は設定値の比較結果。
- threshold は異常発生時のファームウェアの値（follow_counts=91、現行 Ver_002 は pause_counts=68、旧版は34、stall_ms=4000、
  deadline_ms=125、step_counts=4）。range_low_raw/high_raw は該当する範囲、
  ramp_range の場合は通常指令範囲（保持範囲内の内向き復帰判定は従来通り）。
- selected_mask/off_required_mask は停止対象の参考情報、unconfirmed_mask は診断を
  受信したスナップショットでOFFが未確認の軸。off_readback は手動停止時にOFF未確認
  となったことを示し、この場合 off_required_mask はその未確認軸。既存の
  OFF_REPORTED/OFF_UNCONFIRMED、timing.stop_ms を併用する。
- context_window_ms は解析対象の目安 [-5000,2000]。記録時にデータを複製しない。
  `python link/py/ver002_fault_context.py TAKE_DIR [--event-id ID]` で、既存の全軸・足圧・IMU・
  timing/scheduleを取り出せる。受信連番、CoreS3時刻（wrap対応）を使い、IMUの
  micros() wrap誤対応を避けるためホスト時刻も確認する。取得間隔や欠測は元データ通り。
  搬送スナップショットが記録されなければ空の窓として報告する。manifest の
  dropped_by_stream と実際の取得範囲を確認し、欠測を正常値に補完しない。

0x2a は packed little endian 86 B、既存フレームの後に余裕がある場合のみ追加する。
新しいバッチも608 B以下（640 B上限から32 Bを制御応答に確保）、従来の2048 Bリング、
CRC、送信順、鮮度判定を維持する。初期3回の完全ローカル書込受理後は約1秒間隔で
再送を試みる。ローカル書込受理はPC受信保証ではない。正常運転時の追加通信なし。
新旧ファーム・ブリッジを混在させず同時に更新する。新ブリッジは旧ファームの
0x2aなしの表示・記録にも対応する。
