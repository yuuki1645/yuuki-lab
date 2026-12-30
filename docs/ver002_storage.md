# Ver_002 の実験保存基盤

## 自動記録（Phase 22）

WindowsのUSB監視、または手動で起動した実機Hubブリッジが、要求に一致するUSB v20 HELLOを受けた時点で開始する。
Chromeの起動や「記録開始」の操作は不要。実機画面の「自動記録中」でフォルダと書き込み件数を確認する。
トルクOFF、ブラウザ終了、同じ起動IDでの一時的な再ハンドシェイクでは分割しない。
COM切断・再オープン、CoreS3再起動の検出、ブリッジの通常終了で区切る。再接続は新しい実験になる。
コンソール専用起動とIsaac Simは対象外。カメラや従来の再生には手動の「本記録」を使う。
この画面の「ライブラリ」は手動記録用。新形式はSSDの日別フォルダで確認できる。

Hub表示の更新間隔にかかわらず、連番重複や破損を除いた各受信サンプルを専用スレッドへ渡す。
制御中にディスクやDropboxを待たない。待ち行列は4096件に加えてイベント等に64件を確保。
欠落件数と保存エラーはHubで確認する。空き容量不足でも制御条件は変えず、原本は自動削除しない。
設定ファイルの形式エラー時は警告を表示し、既定のローカル保存だけを試みる。

## Windows の設定

設定なしなら実機用ライブラリは %USERPROFILE%/YuukiLab_Data にだけ保存する。
Dropbox デスクトップの非共有フォルダを使う場合は、同期先の実際の場所と共有状態を先に確認する。
フォルダ名だけでは共有状態は判別できない。Dropbox API・認証情報・共有リンクは使用しない。

リポジトリ直下で次を実行する。設定が既にあれば上書きせずに開く。

```powershell
$dir = Join-Path $HOME '.yuuki-lab'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$file = Join-Path $dir 'storage.yaml'
if (!(Test-Path $file)) { Copy-Item link/storage.example.yaml $file }
notepad $file
```

旧 data_root / archive_root は削除し、[設定例](../link/storage.example.yaml) の2行に置き換える。
UTF-8。パスは絶対パスか ~/ で始め、Windowsでも / を使う。旧設定は実機用ライブラリでエラーにし、
従来のシミュレーションでは未設定時のローカル保存先に戻す。旧ネットワークドライブを探索しない。
dropbox_root の末尾は Private_YuukiLab_Data に限定。空文字ならコピーを停止する。
Public_YuukiLab_Data への発行は別途内容を確認して手動で行う。

## 配置と処理

- 原本とコピー先の両方で experiments/YYYY/MM/DD/連番_HHMMSS/ を使う。1台の実験PCから書き込む。
- ルートに PROJECT.md と DATA_SCHEMA.md を初回作成する。既存の編集内容は保持する。
- SSD は記録終了時にファイルを閉じ、最後に manifest.json を書く。中断で未確定のものは残すが転送しない。
- Archive は起動時に未転送分を再試行する。実験終了後に submit すると、同じワーカーで順番に処理する。
  SSDとDropboxが同一ボリュームならSSD原本のルート直下、別ボリュームなら転送先の日付フォルダに
  作業用の .copy-* を作り、検証後に確定名に変更する。競合時は上書きしない。原本は自動削除しない。
- Windowsの共有違反・ロック・アクセス拒否（32・33・5）は1回の転送につき最大5回、0.5、1、2、4、8秒後に再試行する。
  名前変更時の競合では検証済みフォルダを再利用する。後片付けに失敗した場合も最初のエラーをログに残す。
  以前の .copy-* を一括削除する処理はない。
- 未転送や索引作成の失敗が残る場合、ブリッジ稼働中は60秒周期で再確認する。
  Hubでコピー中・再試行中・コピー失敗・コピー完了と対象番号を確認できる。
  失敗が続く場合は watch.log で対象番号と例外を確認する。同期先の競合や破損は自動上書きしない。
- .copied は同期フォルダへのコピー完了を示す。クラウド反映や他PCへの配布完了は保証しない。
  別PCでは同期後に verify で確認する。コピー後に消したデータを再転送する場合はSSD側の該当 .copied を外す。
- 日別 index.csv で実験ID・開始時刻・件数を調べ、対象の context.json、schema.md、各ログを読む。
  ChatGPT に依頼するときは対象日・症状と非公開のフォルダパスを指定するか、[take-view](../take-view/README.md) で「ChatGPT用ZIP」を保存して添付する。ZIPの生成に外部送信は伴わない。

## 呼び出し例

link/py を import 可能にした記録専用ワーカー内で呼ぶ。実機通信スレッドでディスク処理や Future 待機をしない。
受信時刻は同じPCの time.monotonic_ns() を使う。時刻は記録開始以降に限る。

```python
from private_storage import settings
from ver002_take import Take
from ver002_archive import Archive

roots = settings()
worker = Archive(roots)
try:
    take = Take(roots, boot_id=boot_id, git_commit=revision, firmware=fw, controls=controls)
    try:
        take.snapshot(decoded_v20, received_ns=timestamp)
        take.append("events", {"source": "hub", "reason": "USER_STOP"})
        result = worker.submit(take.finish("disconnect"))
    finally:
        take.abort()  # 既に閉じていれば何もしない
    print(worker.recovery.result(), result.result())
finally:
    worker.close()
```

## 検証と再試行

```powershell
python link/tests/test_ver002_auto.py -v
python link/tests/test_ver002_take.py -v
python link/tests/test_experiment_log.py
python link/tests/test_sim_play_log.py
```

ワーカー停止中の再試行は `python link/py/ver002_archive.py`。空の辞書ならエラーなし。
設定済みの非公開同期先にのみコピーする。手動の m5_take_v1 を取り込む処理はない。

## 強制終了後の復旧

書き込み中は約0.5秒ごとにバッファをフラッシュする。電源断時の永続化や末尾の完全性は保証できない。
監視とブリッジを終了し、SSD上で .open.json があり manifest.json がないフォルダだけを指定する。
次の引数を実際の日付とフォルダに置き換える。

```powershell
python link/py/ver002_recover.py 2026/12/30/001_143200
```

元フォルダを変更せず、改行まで書き終えた行を同日の別番号で確定する。途中の破損行はエラーになる。
INTERRUPTED の終了時刻は最終行による推定。失われた総数は不明。次回起動時に索引作成・設定済みの非公開コピー対象になる。
