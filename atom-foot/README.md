# 足裏 ATOMS3 Lite — Ver_002

A131 と一緒に CoreS3 の単一 RS485 バスに接続する。右 ID 19 / 左 ID 29。
Grove の ADS1115 で片足4点の DF9-40 の分圧電圧を測定し、FT-SCS の PING / READ に応答する。
左右共通の Grove 配線は黒 GND、赤 5V、黄 GPIO2 (SDA)、白 GPIO1 (SCL)。I2C 信号のレベル変換は下記の配線仕様を確認する。
正面RGB LED（GPIO35）は0.5秒点灯／0.5秒消灯。緑=ループ動作中・直近の受信なし、黄/橙=UART受信あり、青=自分宛て要求に応答バイトをUARTへ送信、赤点灯=初期チェック失敗。USB接続時は `@adc` と `@rs485` で診断。青は相手への到達保証ではない。
旧 I2C マスター／スレーブおよび識別のみのファームは廃止。試験用と実機搭載用は同じファーム。kg換算は通常のCoreS3側で行い、USB v19でHubへ送る。足圧の実機校正・歩行への利用は未検証。

```powershell
pio run -e rs485-foot-right
pio run -e rs485-foot-left
```

対象ボードと左右を確認して `-t upload` を付ける。右足だけ実機搭載する場合は右のみを書き込む。
[足圧試験の手順・レジスタ・配線](../docs/ver002_foot_voltage.md)。
