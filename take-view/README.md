# 実験データの画面

閉じた take を、診断と異常マップで見ます。ファイルは書き換えません。

## 見る

1. [Python](https://www.python.org/downloads/) を入れる。インストール時に Add python.exe to PATH をオンにする。
2. [Node.js](https://nodejs.org/) を入れる。
3. このリポジトリをクローンする。
4. `take-view/start.bat` をダブルクリックする。

ブラウザが `http://127.0.0.1:8780/lab` を開きます。最初の画面は公開データの一覧です。take を開くと、その 1 本だけを Dropbox から落とします。一度落とした take は、次からは手元のコピーを開きます。

`~/.yuuki-lab/storage.yaml` がある PC には「自分の記録」タブも出ます。そちらは [保存設定](../docs/ver002_storage.md) の dropbox_root（無指定時は local_root）をファイルとして読みます。旧 archive_root は参照しません。新しい ver002_take_v1 の分析画面は後続のPhase 23以降で接続します。

画面を止めるときは、起動した窓で Ctrl+C を押します。

## 開発

画面のソースを直しているあいだは、別の端末で `python serve.py` を動かしたまま `take-view/web` で `npm run dev` を使います。画面は `http://127.0.0.1:5178/lab` で、API は 8780 へ渡します。

公開一覧 `public_takes.json` は、デスクトップの発行スクリプトが書き換えます。Dropbox の鍵はそのスクリプトの隣にあり、このリポジトリには入りません。
