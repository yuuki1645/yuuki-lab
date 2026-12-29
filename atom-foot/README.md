# 足裏 ATOMS3 Lite — Ver_002

A131 と一緒に CoreS3 の単一 RS485 バスに接続する。右 ID 19 / 左 ID 29。
Grove の ADS1115 で片足4点の DF9-40 の分圧電圧を測定し、FT-SCS の PING / READ に応答する。
左右共通の Grove 配線は黒 GND、赤 5V、黄 GPIO2 (SDA)、白 GPIO1 (SCL)。I2C 信号のレベル変換は下記の配線仕様を確認する。
正面RGB LED（GPIO35）は起動完了後、緑で0.5秒点灯／0.5秒消灯を繰り返す。USB未接続・ADC未検出・RS485未接続でも動作。点滅はファームのループ動作確認であり、通信やADCの正常性を保証しない。初期チェックサム検査失敗時は赤点灯。
旧 I2C マスター／スレーブおよび識別のみのファームは廃止。歩行用荷重換算はまだ行わない。

```powershell
pio run -e rs485-foot-right
pio run -e rs485-foot-left
```

対象ボードと左右を確認して `-t upload` を付ける。今回の右足試験では右だけを書き込む。
[足圧試験の手順・レジスタ・配線](../docs/ver002_foot_voltage.md)。
