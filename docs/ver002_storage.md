# Ver_002 の実験保存基盤

Phase 19–20 では実機用の記録ライブラリと、完了した実験を整理するワーカーを提供する。
現時点で USB を挿しても自動記録は始まらない。既存の Hub 本記録・再生・カメラはそのまま使える。
新形式は実機専用。既存のシミュレーション再生は sim/ 以下を使う。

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
  作業用ディレクトリで検証後に確定名に変更する。競合時は上書きしない。原本は自動削除しない。
- .copied は同期フォルダへのコピー完了を示す。クラウド反映や他PCへの配布完了は保証しない。
  別PCでは同期後に verify で確認する。コピー後に消したデータを再転送する場合はSSD側の該当 .copied を外す。
- 日別 index.csv で実験ID・開始時刻・件数を調べ、対象の context.json、schema.md、各ログを読む。
  ChatGPT に依頼するときは対象日・症状と非公開のフォルダパスを指定する。自動要約は後続の機能。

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
python link/tests/test_ver002_take.py -v
python link/tests/test_experiment_log.py
python link/tests/test_sim_play_log.py
```

ワーカー停止中の再試行は `python link/py/ver002_archive.py`。空の辞書ならエラーなし。
設定済みの非公開同期先にのみコピーする。手動の m5_take_v1 を取り込む処理はない。
