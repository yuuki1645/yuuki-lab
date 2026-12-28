# Robotics Hub のシミュレーショントルク

joints 行と m5/frame に任意の torque_nm を追加する。角度と同じ右5軸、左5軸の順。符号は URDF の正方向に従い、単位は N·m。欠測は null とし、前回値を保持しない。

- torque_source = projected は Isaac Sim の関節軸に投影された駆動トルク。
- torque_source = estimated は Isaac Lab のアクチュエータモデルによる推定値。
- 実機 SM105BL の負荷値は換算しない。

確認時は手動操作、歩行再生、踵操作で左右の関節名と値を照合する。切断・旧送信元への切替時に値が残らないことも確認する。
