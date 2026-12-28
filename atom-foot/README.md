# 足裏 ATOMS3 Lite — Ver_002

A131 と一緒に CoreS3 の単一 RS485 バスに接続する。
右 ID 19 / 左 ID 29。現段階は FT-SCS PING と識別用 READ 応答のみ。
ADS1115 / DF9-40 の実圧読み取りは今後実装する。旧 I2C マスター／スレーブは廃止。

```powershell
pio run -e rs485-id-right
pio run -e rs485-id-left
```

書き込みは正しいボードと ID を確認して各コマンドに `-t upload` を付ける。
[配線と ID](../docs/ver002_wiring.md)。
