# core-rt

## 現行 Ver_002（直接 RS485 の ID 疎通）

`ver002` は既定環境。腰の CoreS3 の PORT.B に U094 をつなぎ、確定 ID の全12機器を直接読み取ります。 [配線と ID](../docs/ver002_wiring.md) を参照してください。

```text
pio run -e ver002
pio run -e ver002 -t upload
# USB ver 16 のデコード済み診断（COM は実際の CoreS3 に置換）
cd ..
python link/host/ver002_bridge.py --port COM10 --console
```

読み取り専用の USB ver 16 は旧 ver 15 と別のペイロードで、AA55 / CRC16 フレームを継承します。USB の HELLO と PING のみ受付。トルク・目標位置・EEPROM・旧歩行方策は書き込みません。実機の取り付け方向・制限・制御周期は未検証です。Hub の起動は [USB ver 16 の手順](../docs/ver002_usb.md)。バイナリのため通常のシリアルモニタでは可読テキストは出ません。

## 旧機体用 core-s3（以下は旧仕様の記録）

腰の CoreS3 用ファームです。制御周期は 33333 µs（約 30 Hz）で、シミュの方策と同じ間隔です。左右の ATOM S3R から CAN で 10 軸と両足を受け、USB でサブ PC へ出します。機体の全体は [docs/robot_control.md](../docs/robot_control.md)、関節角の正本は [docs/joint_angles.md](../docs/joint_angles.md) です。

方策 `model_2200` の重みは `src/policy_weights.hpp` に入っています。ネットは CoreS3 が回します。起動時は切れています。サブ PC は書き込みと、USB のスイッチだけを担当します。

脚の I2C はここでは開きません。下の PaHub は各脚の ATOM S3R 上にあります。配線の正本は `src/topology.hpp` で、脚のファームに焼き込みます。腰は配線表を CAN で送りません。

USB のフレームとメッセージ番号は [link/include/usb_frame.hpp](../link/include/usb_frame.hpp) です。このボードは **ver 15** です。片脚の ATOM は [atom-rt](../atom-rt/) の `can-leg` です。机上の疎通試験 `can-ping` とは別のファームです。

サブ PC では [link/host/lab_debug.py](../link/host/lab_debug.py) が COM を開きます。操作は robotics-hub の実機テレメトリです。

## 配線

| PaHub | アドレス |
|---|---|
| 右もも | `0x70` |
| 左もも | `0x71` |
| 右すね | `0x72` |
| 左すね | `0x73` |

股ロール、股ピッチ、かかとロールは Grove 直下の 8Servos（`0x26`）です。出力 0 が股ロール、1 が股ピッチ、2 がかかとロールで、左右とも同じです。ひざとかかとピッチは SM105BL なので PWM は出しません。足スレーブ（`0x28`）は右がチャンネル 1、左がチャンネル 4 です。センサーのチャンネルは左右で違います。表は `src/topology.hpp` です。

校正は論理軸 0〜9（右 0〜4、左 5〜9）に保存します。置き場所はフラッシュ上の NVS 64 KB です。PSRAM と microSD は使いません。

## 書き込み

```text
cd core-rt
pio run -e core-s3 -t upload
```

CoreS3 はリセット長押しでダウンロードモードに入ります。`lab_debug.py` が COM を開いたままだと書けません。USB 監視はフレームの無いポートを握り続けません。Hub がすでに上がっているときは、書く前にその窓を閉じます。

ビルドログのボード名は DevKitC-1-N8 のままです。容量の行は 16 MB、アプリは `0x20000` から 3 MB、校正用 NVS は `0x10000` から 64 KB です。PSRAM は使いません。

起動直後は Lab です。PWM は、出した軸だけ動きます。方策は切れたままです。

## 方策

重みを作り直すとき（メイン PC。Torch がある環境）:

```text
python tools/export_policy_weights.py
```

サブ PC から入れるとき。画面の実機テレメトリに「方策」ボタンがある。COM は `lab_debug.py` が握ったまま送れる。押すと前進 0 で入り、もう一度でトルクを残して直立へ戻る。全停止はトルクを切る。

スクリプトで送るときだけ、`lab_debug.py` が COM を開いているあいだは使えない。

```text
python tools/send_policy.py --port COMx --enable 1 --vx 0
python tools/send_policy.py --port COMx --enable 0
```

直立で重力の z が約 −1 にならないときは、`src/bmi270_waist.cpp` の軸の表だけを直します。自由な歩行は、docs/sim_to_real.md の確認が合うまで出しません。脚の周期も 33 ms にしたので、腰と一緒に `atom-rt` の `can-leg` を書き込みます。机上の `rt-usb` は 50 ms のままです。

## I2C スキャン

`src/i2c_scan/main.cpp` は、Grove の 5V を入れてから PaHub の各チャンネルを歩き、応答したアドレスをテキストで出します。結果は 2 秒ごとに繰り返します。モニタを開いたあと、リセットを押さなくても同じ文章が届きます。USB の ver 15 は話しません。総合デバッグはこの間 HELLO を受け取れません。

```text
cd core-rt
pio run -e i2c-scan -t upload
pio device monitor -e i2c-scan

pio run -e core-s3 -t upload
```

最後の 1 行で旧機体ファームに戻します。環境名を省略すると現行 Ver_002 が選ばれます。

## チャンネルを開いたまま測る

`src/i2c_hold/main.cpp` は、左もも PaHub `0x71` の CH4 だけを開いたままにします。プローブは、そのポートの黄と黒です。モニタには `hub 71 ch4 open` と、`0x36` の返事の有無が出ます。

```text
cd core-rt
pio run -e i2c-hold -t upload
pio device monitor -e i2c-hold
```

測り終わったら `pio run -e core-s3 -t upload` で腰の本線に戻します。

## CAN 疎通

`src/can_ping/main.cpp` は、PORT.C の Unit CAN で 1 秒ごとに `0x100` を送り、受け取ったフレームをテキストで出します。相手は `atom-rt` の `can-ping`（`0x101`）です。USB の ver 15 は話しません。

机上の 2 台は両方ともバスの端です。120 Ω は両方に付けます。CANH、CANL、絶縁側の G を繋ぎます。Grove の 5V が出ないとユニットは動きません。起動ログの `grove 5V on` を見てください。

```text
cd core-rt
pio run -e can-ping -t upload
pio device monitor -e can-ping
```

相手の `seq` が毎秒増え、`TX ... ok` と `bus=running` が続けば通っています。線を外すと `bus-off` になり、戻すと `running` に戻ります。終わったら `pio run -e core-s3 -t upload` で腰の本線に戻します。
