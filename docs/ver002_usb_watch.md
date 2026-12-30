# Windows で CoreS3 を接続して Robotics Hub を開く

サインインしたユーザーのトレイで監視する。管理者権限やサービス登録は不要。
CoreS3 と PC は同じ USB v20 対応版を使用する。監視だけのためにファームを更新する必要はない。
監視からは ARM・位置指令・自動再開を送らない。本記録は従来どおり手動。[実機データの自動記録](ver002_storage.md) はUSB v20の接続成立時に始まる。

## 初回登録

1. Hub の記録を終え、機体を外部支持して「停止・トルクOFF」を確認する。サーボ電源を切る。
2. 手動起動の Hub、ブリッジ、シリアルモニターを終了する。旧監視を利用していた場合のみ先に
   `just usb-watch-off` で解除する。
3. CoreS3 を USB 接続する。リポジトリ直下の PowerShell で次を実行する。
   Python 3.10 以上の Windows 版（pythonw.exe 同梱）と Node.js が必要。既に npm ci 済みなら再実行不要。

```powershell
python -m pip install -r link/host/requirements-watch.txt
npm ci --prefix robotics-hub
python -m serial.tools.list_ports -v
just usb-watch-on COM10
```

COM10 は実際の CoreS3 に合わせる。just 未導入時は `link\host\install_usb_watch.cmd COM10` でもよい。
引数を省略できるのは標準の USB VID:PID 303A:1001 が1台のとき。ほかの ESP32-S3 も同じIDを
持つことがあるため、対象が明確な状態で登録する。USBシリアル番号が空・重複の場合は登録せず
[手動起動](ver002_usb.md) を使用する。

登録時はポート一覧を読み、VID・PID・USBシリアル番号の組のハッシュ、Python と Node のパスを
`%USERPROFILE%\.yuuki-lab\usb-watch\device.json` に保存する。スタートアップに
`yuuki-lab USB Hub.lnk` を登録してその場で開始する。PC再起動後もサインインで開始する。
リポジトリ移動、Python環境の変更、基板交換時はトレイから終了し、登録をやり直す。

## 普段の操作

- 登録した機器を一意に特定した場合だけブリッジを起動する。COM番号が変わっても再検出する。
  シリアルを開くのはブリッジのみ。USB v20 の HELLO 照合・RS485 ready・有効サンプル受信後に
  Hub を起動し、HTTP応答を確認して Chrome で [実機画面](http://127.0.0.1:5173/m5-telemetry?source=ver002)
  を開く。Chrome が標準の配置場所にない場合は既定ブラウザで開く。
- USB を抜いても Hub は残す。再接続では既存画面を使用し、タブを増やさない。
  タブを閉じたらトレイの「Robotics Hubを開く」で再表示する。
- iPad からは従来どおりサブPCの LAN アドレスとポート5173を使用する。
- トレイで接続先、記録フォルダ、監視ログを確認できる。ログは device.json と同じ場所の watch.log。
  8794 使用中なら手動ブリッジを優先する。5173 は既存の Robotics Hub を再利用し、他アプリが
  使用中なら待つ。別ポートでの二重起動はしない。手動運用へ戻す際は先にトレイから終了する。

## ファーム書き込み・解除

1. 手動の本記録を終了、機体支持、トルクOFF確認、サーボ電源遮断後に「一時停止（書き込み用）」を選ぶ。
2. 「一時停止中・自動ブリッジ停止済み」または「一時停止中・COM解放済み・記録の保存処理中」を確認する。自動記録は一時停止で確定する。操作中、異常未解除、OFF確認待ち、手動の本記録中は
   通常の一時停止・終了を拒否する。別の手動ブリッジやシリアルモニターは別途終了する。
3. 例としてリポジトリ直下から `pio run -d core-rt -e ver002 -t upload --upload-port COM10`。
4. 書き込み完了後に「監視を再開」。一時停止中は監視プロセスと既存の Hub 画面だけを残す。

「終了」は監視が起動したブリッジと Vite を終了する。サインイン時の登録も外す場合は
`just usb-watch-off` または `link\host\uninstall_usb_watch.cmd` を実行する。
拒否された場合は記録と駆動の停止を確認してトレイから再度終了する。手動プロセスは終了しない。

## 検証

```powershell
python link/tests/test_usb_watch.py -v
```

POSIX の疑似端末試験は `python link/tests/test_usb_watch_integration.py -v`。
Windows ではサーボ電源を切った状態で、登録直後と再サインイン後のトレイ表示、
接続時の単一起動、抜き差し時の再接続、Chrome表示、トルクOFF、書き込み用一時停止と
監視再開、登録解除を順に確認する。
