# Ver_002 足圧電圧試験（右 ID19）

目的: 歩行・校正ではなく、DF9-40 4点の電圧が ADS1115 → I2C → ATOMS3 Lite → FT-SCS → CoreS3 → USB で取得できることを確認する。通常のUSB v19・Hubへの統合後も、この環境はLCDでの単体試験用として残す。

## 配線・測定設定

- ATOMS3 Lite を A131 にドッキング。A131 の UART RX GPIO5 / TX GPIO6、バス側 A/B/GND を CoreS3 + U094 の既存単一バスに接続。CoreS3 の PORT.B は RX GPIO8 / TX GPIO9。
- ATOMS3 Lite の HY2.0-4P (PORT.CUSTOM、ユーザーの Port A) の赤 5V から ADS1115 と DF9-40 の分圧回路を給電、黒 GND 共通。黄 GPIO2 を SDA、白 GPIO1 を SCL とする（M5Stack Port A の I2C 配列）。左右共通。
- ADS1115 は VDD=5V、AIN は GND〜実際の VDD の範囲内。I2C 信号は ESP32-S3 の3.3V GPIOと電気的に互換でなければならない。5VプルアップをGPIOに直結しない。5V動作のADC側と3.3V側の間に適合する双方向I2Cレベル変換があるか、モジュールの回路図を確認する。ない場合は適切なレベル変換を追加してから通電する。
- ADS1115 の ADDR は通常 GND (0x48)。0x48〜0x4B に応答する機器が1つだけの前提で探索し、複数ある場合は測定不可。単端測定、PGA ±6.144V、128SPS、分解能 0.1875mV/count、出力は四捨五入した整数mV。レンジ設定は入力の絶対最大電圧を引き上げない。
- 旧 `atom-foot/tools/df9_force.py` と `atom-foot/include/df9_force.hpp` の DF9-40@2kg 抵抗テーブルと log-log 補間を使用。分圧回路（5V → DF9-40 → ADC → 10kΩ → GND）を前提に、Rs = 10000 × (5.0 / Vout − 1) からkg相当（kgf）を概算する。実電源電圧・分圧抵抗・センサー個体差は既知荷重で校正する。各点2kgで飽和、超過時は `2.00+` と表示。未接続入力の浮遊電圧は接続判定できない。

| ADC | 右足（上から見て前が上） | 左足（上から見て前が上） |
|---|---|---|
| A0 | つま先左（内側） | つま先左（外側） |
| A1 | つま先右（外側） | つま先右（内側） |
| A2 | かかと右（外側） | かかと右（内側） |
| A3 | かかと左（内側） | かかと左（外側） |

資料: [M5Stack Port A の I2C 配列](https://docs.m5stack.com/en/unit/Unit_Weight-I2C)、[ATOMS3 Lite ピンマップ](https://docs.m5stack.com/en/core/AtomS3-Lite)、[ADS1115 データシート](https://www.ti.com/lit/ds/symlink/ads1115.pdf)、[ESP32-S3 データシート](https://documentation.espressif.com/esp32_s3_datasheet_en.pdf)。

## FT-SCS READ

RS485 115200bps / 8N1、半二重。マスターは CoreS3 のみ。足は要求にのみ応答する。

| レジスタ | サイズ | 内容 |
|---|---:|---|
| 0x00 | 4 byte | 既存の YF / version / ID（互換維持） |
| 0x10 | 2 byte | A0 mV uint16 little endian |
| 0x12 | 2 byte | A1 mV uint16 little endian |
| 0x14 | 2 byte | A2 mV uint16 little endian |
| 0x16 | 2 byte | A3 mV uint16 little endian |

4点は `READ(0x10,8)` で一括取得する（部分READは未対応）。一巡の全値が取得できた時だけ公開し、未計測・I2C異常・250ms以上更新がない場合は FT-SCS の足圧専用エラー 0x40、データ長0を返す。0mVの正常測定と区別する。PING・識別READはADC異常時にも応答する。WRITE、ブロードキャスト、他IDへは応答しない。

## 右足試験の書き込みと操作

サーボは駆動させない。電源を遮断して配線を確認し、書き込み時は対象USB機器だけ接続する。A131とUSBの二重給電は避ける。実機に通電する前にレベル変換を確認する。通常 Hub/ブリッジを停止してCOMポートを空ける。

**ATOMS3 Lite（右足）**:

```powershell
cd atom-foot
pio run -e rs485-foot-right -t upload
```

USBを外してベースから給電すると、正面RGB LED（GPIO35）が0.5秒点灯・0.5秒消灯を繰り返す。色は直近1.2秒のバス活動の目安。

| LED | 意味 |
|---|---|
| 緑点滅 | ループ動作中、直近の UART 受信なし |
| 黄/橙点滅 | UART 受信あり（自分宛てとは限らない）、直近の応答送信なし |
| 青点滅 | 自分宛ての要求を処理し、応答バイトを UART ドライバに渡した |
| 赤点灯 | 初期チェックサム検査失敗 |

青でも相手に応答が届いたとは限らない。ADCの正常性とは別。消灯のまま、または点灯したまま変化しないときは給電・起動を確認する。USB接続時は毎秒の `@adc` に加えて `@rs485` で累積 RX/TX、解析済みフレーム、自分宛て、他ID、エコー、チェックサム/長さ異常、破棄、オーバーフロー、直近の受信バイト先頭48バイトを16進で確認可能。A131とUSBの二重給電はしない。

左足は今回書き込まない。将来は `rs485-foot-left`（ID29）。書き込み後はUSBを外してA131にドッキングし、所定の電源とRS485を接続。

**CoreS3**（足圧試験専用、読み取りとPINGのみ。駆動指令なし）:

```powershell
cd ../core-rt
pio run -e foot-voltage-test -t upload
pio device monitor -b 115200
```

COM番号が複数ある場合は `pio device list` で確認し `--upload-port COMx`、モニターは `-p COMx` を指定。

CoreS3 の内蔵LCD（M5Unified）に右脚 ID11〜15 の現在位置読み取り結果、ID19 の PING/識別/ADC の各状態と受信バイト数、A0〜A3の推定荷重（kg相当）と合計（EST sum、飽和時は >=）、累積 UART TX/RX・正常フレーム・チェックサム等、経過時間を表示する。USBホストは不要。試験専用環境の Grove 給電は M5Unified の Power API を使用し、画面初期化後に別の I2C ドライバで内部ピンを再初期化しない。

1巡の要求は右脚 ID11〜15 の READ(56,2)、ID19 PING、ID19 READ(0,4)、識別成功時に限り READ(0x10,8)。PINGが失敗しても識別は独立して試す。WRITE・ブロードキャスト・左脚への要求なし。200msの待ち時間に加えて各要求の通信時間と描画時間がかかる。

USBシリアルの出力例（数値は例）：

```text
@bus id=19 op=ping status=ok err=0 tx=6 rx=6 frames=1 echo=0 other=0 crc=0 lenerr=0 drop=0 overflow=0 raw=FFFF130200EA
@diag cycle=1 servo_ok=5/5 ping=ok identity=ok voltage=ok
```

- `tx` / `rx` はUARTドライバへの送信バイト数／UARTから読み出したバイト数（電気信号の到達保証ではない）。`raw` は送信後に取り込んだ先頭48バイトを16進表示。送信直前に捨てた古いバイトは `rx` / `drop` に含まれる場合がある。
- `frames`: チェックサム正常フレーム、`echo`: 自分の送信の反射、`other`: 他ID、`crc`: FT-SCSチェックサム異常数（CRCとは異なる）、`lenerr`: 長さ異常、`drop`: 解析時に破棄したバイト、`overflow`: 受信解析バッファ満杯回数。
- サーボ5台も足もタイムアウト・RX=0 → CoreS3〜U094の給電、UART RX/TX、A/Bおよびバス配線を確認。
- サーボOK・足タイムアウト・ATOM緑 → 足側配線・A131受信を確認。黄/橙 → 受信データ/ID/チェックサム、青 → ATOM送信・戻り経路を確認。
- PING OK・識別NG → ID/識別レジスタ・ファーム、識別OK・ADC NG → 足側I2Cを確認。
- CoreS3の画面上の受信数は各要求の増分、下段UART統計は起動後累積。通信ログには同じ診断結果を各要求ごとに出力（USBバッファ不足時はログのみ省略）。

従来の4ch電圧ログも出力する。

```text
@foot id=19 status=ok A0_mV=251 A1_mV=342 A2_mV=128 A3_mV=193
```

- `identity_timeout`: ID19との通信なし。電源・A/B・GND・ID・ボーレート確認。
- `identity_invalid`: ID19の識別応答が期待値と異なる。
- `timeout`: 電圧READ応答なし。旧識別専用ファームのままの可能性もある。
- `adc_unavailable`: 足との通信は成立、ADS1115の測定は未完了または異常。GroveとI2C回路を確認。ATOMS3 Lite に単独USB給電した状態でシリアルモニターを開くと `@adc` のエラーも確認できる。
- `invalid_reply` / `device_error`: 応答形式・電圧範囲・機器エラー異常。

4点を一つずつ軽く押して対応するチャンネルが変化するか確認する。LCDのkg表示は未校正の推定値。USBシリアルには従来どおりmVを出力する。試験終了後はモニターを閉じ、通常の CoreS3 ファームに `pio run -e ver002 -t upload` で戻す。この専用試験中はRobotics HubのUSB v19ではなくテキストを使用する。

## テスト

```powershell
python core-rt/tests/run_ver002_tests.py
```

左右の実ファーム setup() における Wire.begin(SDA=2, SCL=1, 100kHz) の引数とUSB未接続時のLED点滅、模擬ADCの電圧換算、4点の順序・一括公開、FT-SCSフレームの往復、異常・欠測・復帰、電圧範囲、左右ID、診断の受信・エコー・他ID・チェックサム・タイムアウト・読取のみの要求順序・LED色・LCD文字範囲、5V荷重換算（テーブル各点・単調性・飽和・欠測表示）、USB v19の回帰を検証。実物のセンサー電圧・配線・レベル変換・ノイズは別途実機で確認する。
