# CoreS3 — Ver_002

全10軸 SM105BL と足裏 2 台を U094 1 台の RS485 バスで読み取る。
[配線・ID](../docs/ver002_wiring.md)・[USB 契約と起動](../docs/ver002_usb.md)。
旧 CAN/PWM/外部角度センサー・電流センサーの経路は廃止した。

```powershell
pio run -e ver002
pio run -e ver002 -t upload
```

USB v20 で全10軸を選択できる。起動時は駆動せず、EEPROM 書込みは行わない。[関節動作確認の手順](../docs/ver002_joint_control_v20.md)。
SM105BL の角度、電源、温度等を取得する。通常の `ver002` では左右足裏4点の電圧を読み、5V・10kΩ前提の推定kgをUSB経由でHubに送る。腰の BMI270 は独立タスクで取得し、[腰・IMU の補正と確認](../docs/ver002_waist_imu.md) はサブPCで行う。

専用の `foot-voltage-test` 環境では ID11〜15 の位置READ、ID19のPING・識別・4点電圧READとUART診断を行い、CoreS3 LCD とUSBシリアルに表示する（サーボへの書き込みなし）。[足圧試験の手順](../docs/ver002_foot_voltage.md)。
PC との接続は新しいブリッジと一緒に更新する。

ホスト試験: リポジトリ直下で `python core-rt/tests/run_ver002_tests.py`。
