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

16–18、26–28 は予約。旧 ID 1〜4 を新機体に送らない。115200 bps / 8N1 は机上テストで使った設定を継続する（全機器で通信速度を合わせる）。全軸の中立は2048、増加方向は Fusion/URDF の正方向という組立仕様。可動範囲と物理角は実機で確認する。

## CoreS3 からの配線

PORT.B を使用する実装（旧機体の PORT.B の使用実績に合わせた選択。2026-12-28 に旧短形式の v16 で右脚 ID11〜15 の現在位置を確認。拡張フィードバックと全12機器の実機確認は今後）。U094 をストレート Grove ケーブルで接続する。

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

## 足裏 ATOMS3 Lite の Grove I2C 配線（左右共通）

| 色 | ATOMS3 Lite PORT.CUSTOM | ADS1115 側 |
|---|---|---|
| 黒 | GND | GND |
| 赤 | 5V | VDD（DF9-40 分圧回路も 5V） |
| 黄 | GPIO2 | SDA |
| 白 | GPIO1 | SCL |

I2C 信号は 3.3V GPIO に適合する双方向レベル変換を確認して接続する。5V プルアップを GPIO に直結しない。
詳細: [足圧試験の配線](ver002_foot_voltage.md)、[ATOMS3 Lite 公式ピンマップ](https://docs.m5stack.com/en/core/AtomS3-Lite)。

## 今回のファームの対象

- `core-rt` の `ver002`（新しい既定環境）は、直接 FT-SCS で 10 サーボの位置・目標レジスタ・電圧・電流・速度・負荷・温度・状態と足裏 2 台の識別情報と4点の電圧を読み、荷重に換算する。旧 ID、CAN、PWM、旧方策、EEPROM 書換えは行わない。右脚だけ明示操作で SRAM 目標角とトルク切替を許可する。USB ver 19 の拡張フィードバックを送り、全軸2048=0° の論理角を表示する。
- `atom-foot` の `rs485-foot-right` / `rs485-foot-left` は ID 19 / 29 で、既存の PING・識別 READ に加え ADS1115 の4点電圧を一括READで返す。別環境 `core-rt:foot-voltage-test` は右ID11〜15の現在位置とID19のPING・識別・電圧を診断する読み取り専用試験モード。[足圧試験の手順・レジスタ・配線](ver002_foot_voltage.md)。通常の `ver002` / USB v19 も足裏4点の荷重をHubに送る。
- 旧 CAN/PWM・I2C 中継ファームは削除。単体の SM105BL 設定ツールと既存シミュレーション実験の資産を維持する。

PlatformIO で環境名を明示する。最初に各機器の電源を切った状態で配線・ID・短絡・終端を確認し、動作中の機体を固定してから、制御を入れない読み取り試験を行う。サーボが別の機器から既にトルク ON になっている場合に、このファームはトルクを停止しない。

```powershell
cd core-rt
pio run -e ver002
# ビルド成功後、対象ボードを確認してから書き込み
pio run -e ver002 -t upload
cd ..
python link/host/ver002_bridge.py --port COM10 --console
```

足裏のファームは `atom-foot` で `pio run -e rs485-foot-right` と `pio run -e rs485-foot-left` を別々にビルドし、対象ボードを確認してから同じ環境名で upload する。

[USB ver 19 の診断・Hub](ver002_usb.md) で 12/12 の応答が継続し、名前と物理的な ID がすべて対応することを確認する。これは疎通と識別の確認であり、歩行や指令の検証ではない。右脚の初期動作確認は専用手順に従う。全軸制御、IMU、足圧の実機校正、歩行制御周期は別途検証・実装する。Hub は疎通スイープの周期のみ表示する。

ホスト上の ID / 応答のテスト: `python core-rt/tests/run_ver002_tests.py`（C++11 の g++。ESP32 ビルドや実機試験の代替ではない）。
