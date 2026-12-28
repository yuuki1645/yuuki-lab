# Ver_002 実機の RS485 配線と ID

2026-12-18 の新機体構成、12-25/26 の ID 決定、12-28 の単一バス確認に基づく。
CoreS3（腰）が唯一の FT-SCS マスター。絶縁 Unit RS485-ISO（U094）1 台で、SM105BL-C001 10 台と足裏 ATOMS3 Lite（A131 にドッキング）2 台を同じ半二重バスにつなぐ。脚側 ATOM S3R 中継、CAN、8Servos、AS5600、INA226 は新機体の構成に含めない。足裏はそれぞれ Grove の ADS1115 と DF9-40 × 4。CoreS3 の内蔵 IMU を利用する。

## ID の正本

実装は [link/include/ver002_bus.hpp](../link/include/ver002_bus.hpp)。Hub / URDF の論理 ch とは区別する。

| 機器 | 右 ID / ch | 左 ID / ch |
|---|---|---|
| 股ロール | 11 / 0 | 21 / 5 |
| 股ピッチ | 12 / 1 | 22 / 6 |
| 膝ピッチ | 13 / 2 | 23 / 7 |
| 足首ピッチ | 14 / 3 | 24 / 8 |
| 足首ロール | 15 / 4 | 25 / 9 |
| 足圧 ATOMS3 Lite | 19 / 足 0 | 29 / 足 1 |

16–18、26–28 は予約。旧 ID 1〜4 を新機体に送らない。115200 bps / 8N1 は机上テストで使った設定を継続する（全機器で通信速度を合わせる）。サーボの中立は 2048 カウントを基準とする。実機の取り付け方向や可動範囲は個別検証が残る。

## CoreS3 からの配線

PORT.B を使用する実装（旧機体の PORT.B の使用実績に合わせた選択。2026-12-28 ID11 の読み取りを実機ログで確認済み。全12機器は未確認）。U094 をストレート Grove ケーブルで接続する。

| 色 | CoreS3 PORT.B | CoreS3 側の向き |
|---|---|---|
| 黒 | GND | TTL 側 GND |
| 赤 | 5V | U094 の TTL 側電源 |
| 黄 | GPIO9 | UART TX → U094 UART RX |
| 白 | GPIO8 | UART RX ← U094 UART TX |

U094 のバス側 A / B をサーボと A131 の A / B に接続し、バス側 GND は機器の信号基準 GND と共通にする。U094 の絶縁を保つため、その TTL 側 GND とバス側 GND は意図的に短絡しない。12 V は U094 の Grove へ接続しない。
信号は片足末端から腰を経由して他方の末端までの一本の幹線を基本とし、各機器への分岐は短くする。終端は機器の内蔵抵抗の有無を確認した上で、必要な両物理端にケーブルの特性インピーダンスに合った抵抗（一般に 120 Ω）。各機器や腰の中間点に重複して追加しない。

脚の電源は 3S LiPo の電源系統から供給し、サーボへは専用電源入力、A131 へは規定の DC 入力へ接続する。A131 は DC-DC で ATOMS3 Lite に給電する。CoreS3 は独立給電。A/B は電源線ではない。複数バッテリーの正極を根拠なく並列接続しない。給電区画・ヒューズ・電線容量は実機配線で確定する。作業時はバッテリーを外し、コネクタの刻印と導通を確認する。USB と A131 からの二重給電を避ける。

資料: [M5Stack U094](https://docs.m5stack.com/ja/unit/Unit_RS485-ISO)、[M5Stack A131](https://docs.m5stack.com/ja/atom/Atomic_RS485_Base)、[TI RS485設計ガイド](https://www.ti.com/lit/an/slla272d/slla272d.pdf)、[SM105BL-C001仕様書](https://www.feetechrc.com/Data/feetechrc/upload/file/20251106/6389803589838472876720704.pdf)。

## 今回のファームの対象

- `core-rt` の `ver002`（新しい既定環境）は、直接 FT-SCS で 10 サーボの現在位置と足裏 2 台の識別情報を読む。旧 ID、CAN、PWM、旧方策、目標角書込み、トルク ON/OFF、EEPROM 書換えは行わない。USB ver 16 で生カウントと応答状態を送信し、物理的な正方向を仮定しない。
- `atom-foot` の `rs485-id-right` / `rs485-id-left` はそれぞれ ID 19 / 29 のみで、PING と識別用 READ (0x00, 4 bytes: YF/version/ID) に応答する。識別用の暫定プロトコルであり、ADS1115 読み出しや足圧レジスタはまだ実装しない。乱数やダミー値を足圧として返さない。
- 旧 `core-s3`、`i2c_slave`、`atom-ftscs` の ID 1/2 の机上実験、旧シミュレーション/方策を維持する。Ver_002 の機体では使用しない。

PlatformIO で環境名を明示する。最初に各機器の電源を切った状態で配線・ID・短絡・終端を確認し、動作中の機体を固定してから、制御を入れない読み取り試験を行う。サーボが別の機器から既にトルク ON になっている場合に、このファームはトルクを停止しない。

```powershell
cd core-rt
pio run -e ver002
# ビルド成功後、対象ボードを確認してから書き込み
pio run -e ver002 -t upload
cd ..
python link/host/ver002_bridge.py --port COM10 --console
```

足裏のファームは `atom-foot` で `pio run -e rs485-id-right` と `pio run -e rs485-id-left` を別々にビルドし、対象ボードを確認してから同じ環境名で upload する。

[USB ver 16 の診断・Hub](ver002_usb.md) で 12/12 の応答が継続し、名前と物理的な ID がすべて対応することを確認する。これは疎通と識別の確認であり、歩行や指令の検証ではない。全軸トルク制御、停止、IMU、ADS1115、制御周期は別途検証・実装する。Hub は疎通スイープの周期のみ表示する。

ホスト上の ID / 応答のテスト: `python core-rt/tests/run_ver002_tests.py`（C++11 の g++。ESP32 ビルドや実機試験の代替ではない）。
