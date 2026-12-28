# CoreS3 — Ver_002

全10軸 SM105BL と足裏 2 台を U094 1 台の RS485 バスで読み取る。
[配線・ID](../docs/ver002_wiring.md)・[USB 契約と起動](../docs/ver002_usb.md)。
旧 CAN/PWM/外部角度センサー・電流センサーの経路は廃止した。

```powershell
pio run -e ver002
pio run -e ver002 -t upload
```

USB は HELLO/PING とスナップショットのみ。駆動・トルク切替・EEPROM 書込みは行わない。
SM105BL の角度、電源、温度等を取得する。足裏は識別のみ、IMU は未実装。
PC との接続は新しいブリッジと一緒に更新する。

ホスト試験: リポジトリ直下で `python core-rt/tests/run_ver002_tests.py`。
