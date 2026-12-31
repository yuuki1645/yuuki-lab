# ylab — Ver_002 の関節テスト

Windows PowerShell 用。Robotics Hub（画面 5173）と Isaac Sim（物理演算）の間で、Bridge が Socket.IO 8795 と TCP 8796 を中継します。実機の 8794 や Isaac Lab の学習ジョブは管理しません。

## 初回セットアップ

Python 3.11 以上、Node.js と npm、セットアップ済みの Isaac Sim を使います。Hub の依存関係が未導入なら robotics-hub で npm install を実行します。pipx が未導入なら以下を実行し、ターミナルを開き直します。

```powershell
py -m pip install --user pipx
py -m pipx ensurepath
```

ローカルのリポジトリを参照するので editable でインストールします。

```powershell
pipx install --editable Z:\Projects\yuuki-lab\ylab
ylab doctor
ylab sim start --dry-run
ylab sim start
```

Bridge は ylab の Python を使います。Isaac Sim は既定で C:\isaacsim\python.bat を使用します。別の場所にある場合は起動前に `$env:YLAB_ISAAC_PYTHON = 'D:\isaacsim\python.bat'` のように実行ファイルを指定します。doctor はファイルと npm の確認です。実際の機体チェックは Sim 起動時に行います。

## 日常の操作

| コマンド | 動作 |
|---|---|
| `ylab` / `ylab status` / `ylab sim` | 停止中も含めた構成・役割・状態・管理元を表示 |
| `ylab sim start --dry-run` | 状態と起動順、作業場所、コマンドを表示。プロセスは起動しません |
| `ylab sim start` | Hub → Bridge → Sim の順で確認。Sim 新規起動時は --self-check 成功後に再生。10軸の接続確認後に[操作画面](http://localhost:5173/m5-telemetry?source=isaac)を開く |
| `ylab sim stop` | 逆順に管理中のプロセスと子プロセスを終了 |
| `ylab sim restart` | 停止後に再度起動。外部プロセスはそのまま再利用 |
| `ylab sim restart bridge` | 単体操作。start / stop / restart の対象は hub、bridge、isaac のいずれか |
| `ylab sim logs bridge` | 指定対象の ylab 起動ログの末尾80行と保存先を表示 |

一括 start / restart に --no-browser を付けるとブラウザを開きません。単体起動では依存サービスを起動しません。Bridge なしの isaac 単体起動は接続待ちのまま戻ります。
10軸接続は Bridge が BipedAssembly2_v14 の手動フレームを受け取った状態です。画面側の接続や物理演算の進行は別途確認してください。

## 困ったとき

- 競合表示ならポートを使っているプロセスを確認。旧版 Bridge は /ylab/status がないため、手動で閉じてから新しい版を起動してください。[個別コマンド](../isaac-sim/README.md)も使用できます。
- 応答待ちは Hub と Bridge が各30秒、Sim は事前チェック120秒、接続待ち300秒が目安です。失敗時も先に起動したサービスは残ります。ylab sim と logs で確認してください。
- %LOCALAPPDATA%\yuuki-lab\sim にログと管理記録を保存します。リポジトリ位置・PID・生成時刻が一致するプロセスだけを停止します。Windows の停止処理は強制終了なので、必要な姿勢などは先に保存してください。
- editable のためブランチ変更も反映されます。ylab が存在しないブランチに移る前に停止してください。

## テスト

リポジトリ直下で実行。統合テストは空いている 5173、8795、8796 を使い、実際の Bridge に模擬 Hub と模擬 Sim を接続します。

```powershell
py -m venv .venv-ylab
.\.venv-ylab\Scripts\python.exe -m pip install -e .\ylab
$env:YLAB_INTEGRATION = '1'
.\.venv-ylab\Scripts\python.exe -m unittest discover -s ylab/tests -v
```
