# link

現行 Ver_002 の CoreS3 USB とサブ PC。[USB 契約と起動](../docs/ver002_usb.md)。
- `include/usb_frame.hpp` / `py/usb_frame.py`: フレーム、CRC
- `include/ver002_bus.hpp`: 確定 ID
- `include/ver002_usb.hpp` / `py/ver002_usb_proto.py`: v19 拡張フィードバック・左右足圧・右脚動作確認
- `host/ver002_bridge.py`: COM と Socket.IO :8794
- `py/m5_record_store.py` / `ver002_record_api.py`: Hub の記録／再生。保存先 `link/data/recordings`

旧起動監視を登録していた場合は停止して `just usb-watch-off` を実行する。
既存ローカル録画は必要なら `atom-rt/data/recordings` から `link/data/recordings`、方策トレースは `atom-rt/data/policy_traces` から `link/data/policy_traces` にコピーする（元を消さない）。

## 既存実験記録（履歴データ・シミュレーション）

旧実機の自動 take 形式は保持するが、新しい実機ブリッジは Hub から明示開始する記録のみ。
保存先はリポジトリの外です。`storage.example.yaml` を次のファイルへコピーし、パスだけ書き換えます。

```text
C:\Users\<ユーザー名>\.yuuki-lab\storage.yaml
```

`data_root` は実験中に書くローカル SSD、`archive_root` は閉じたファイルを置く NAS 上の親フォルダです。NAS のホスト名やパスワードは書きません。フォルダは `年/月/日/連番_時分秒/` です。連番はその日の何本目かで、消しても詰めません。各 take には欄の説明 `schema.md` と、読む側の契約 `context.json` が入ります。方策の観測とネットの出力は `policy/` です。正本は [schema/core_take_v2.md](schema/core_take_v2.md) です。それより前の take は [schema/core_take_v1.md](schema/core_take_v1.md) で、`policy/` はありません。

閉じた take の診断と異常マップは [take-view](../take-view/README.md) です。`archive_root` だけを読み、自宅PCで常時起動します。

再生 `YuukiLab-BipedWalk-Play-v0` の方策ステップは、同じ二つの根の `sim/年/月/日/連番_時分秒/` です。形式は `sim_play_v1` で、実機の take とは混ぜません。開いている断片は NAS へ送りません。正本は [schema/sim_play_v1.md](schema/sim_play_v1.md) です。`storage.yaml` が無いときは、リポジトリの `link/data/policy_traces/sim/` にだけ残します。
