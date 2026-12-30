# link

現行 Ver_002 の CoreS3 USB とサブ PC。[USB 契約と起動](../docs/ver002_usb.md)。
- `include/usb_frame.hpp` / `py/usb_frame.py`: フレーム、CRC
- `include/ver002_bus.hpp`: 確定 ID
- `include/ver002_usb.hpp` / `py/ver002_usb_proto.py`: USB基本形式。v20 は ver002_usb_v20 で両脚10軸に対応
- `host/ver002_bridge.py`: COM と Socket.IO :8794
- `py/m5_record_store.py` / `ver002_record_api.py`: Hub の記録／再生。保存先 `link/data/recordings`

[Windows の USB 自動監視・トレイ・Chrome 表示](../docs/ver002_usb_watch.md) は任意。手動起動も利用できる。
既存ローカル録画は必要なら `atom-rt/data/recordings` から `link/data/recordings`、方策トレースは `atom-rt/data/policy_traces` から `link/data/policy_traces` にコピーする（元を消さない）。

## 実験記録（Phase 19–22）

[保存と検証の手順](../docs/ver002_storage.md) ／ [実機スキーマ](schema/ver002_take_v1.md) ／ [分析ガイド](schema/PROJECT.md)

- `py/ver002_take.py` はUSB v20のデコード済みデータを受け取り、SSDで1実験を確定する。
- `py/ver002_archive.py` は確定済み実験の検証、日別索引、非公開Dropboxフォルダへのコピーを担当する。
- 既存のHubの「本記録」は引き続き手動。別途 `py/ver002_auto.py` が実機接続ごとに自動記録。確定した記録は [take-view](../take-view/README.md) で開き、比較・診断・ChatGPT用ZIPの保存ができます。
- 旧記録を変換・削除しない。公開カタログへの登録も行わない。
- [シミュレーション](schema/sim_play_v1.md) は引き続き sim/ 以下に分離する。
