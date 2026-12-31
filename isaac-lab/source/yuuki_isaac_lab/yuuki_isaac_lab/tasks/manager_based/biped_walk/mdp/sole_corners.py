"""足裏の1点の荷重を、DF9-40 の四隅 [N] にバッチで分配する。

`robot_description/sole_pressure.py` と同じ式である。あちらは Hub 用の
1枚ずつ、こちらは学習の全環境を一度に扱う。接触センサは足ごとに
床との合力と平均位置を出すので、入力は圧力中心に置いた1点で足りる。

隅の順は top_left, top_right, bottom_left, bottom_right。
つま先が top、左が left。左右の足で式は同じで、ミラーしない。
"""

from __future__ import annotations

import torch

# sole_pressure.CORNER_KEYS と同じ順。
CORNER_COUNT = 4
GRAVITY_MPS2 = 9.81
DF9_MAX_KG = 2.0
DEADZONE_KG = 0.02

# USB: ID19 then ID29, A0/A1/A2/A3 = TL/TR/BR/BL. Policy: left then right, TL/TR/BL/BR.
USB_TO_POLICY = (4, 5, 7, 6, 0, 1, 3, 2)


def usb_grams_to_policy_kg(grams: torch.Tensor) -> torch.Tensor:
    """Only pass valid USB samples. Missing nodes must be handled before conversion."""
    if grams.shape[-1] != 8:
        raise ValueError("Expected two valid four-channel USB samples")
    return grams.float()[..., list(USB_TO_POLICY)] / 1000.0


def to_kg(force_n: torch.Tensor) -> torch.Tensor:
    """ニュートンを kg 表示にし、応答点未満は 0、満量は 2 kg で止める。"""
    kg = force_n.clamp(min=0.0) / GRAVITY_MPS2
    kg = torch.where(kg < DEADZONE_KG, torch.zeros_like(kg), kg)
    return kg.clamp(max=DF9_MAX_KG)


def corner_newtons(
    total: torch.Tensor,
    x_cop: torch.Tensor,
    y_cop: torch.Tensor,
    half_x: float,
    half_y: float,
) -> torch.Tensor:
    """合計 [N] と圧力中心 [m] から、四隅の圧縮力 [N] を返す。形は (環境数, 4)。

    矩形の四隅の反力を非負に保つ。圧力中心が足板の外側なら最も近い辺まで戻す。
    """
    if half_x <= 0.0 or half_y <= 0.0:
        raise ValueError("足板の半寸は正である必要があります")
    # In the rectangular support polygon the force/moment constraints leave
    # one free diagonal term q. Choose the closest feasible q to zero (four
    # equal springs). At the boundary one or two loads vanish. Project an
    # outside CoP to the nearest edge first. No per-batch host synchronization.
    x = (x_cop.reshape(-1) / half_x).clamp(-1.0, 1.0)
    y = (y_cop.reshape(-1) / half_y).clamp(-1.0, 1.0)
    q = (x + y).abs().sub(1.0).relu() - (x - y).abs().sub(1.0).relu()
    weights = torch.stack((1 + x + y + q, 1 + x - y - q, 1 - x + y - q, 1 - x - y + q), dim=-1)
    total = total.reshape(-1, 1)
    return weights.clamp_min(0.0) * torch.where(total > 1e-6, total * 0.25, 0.0)


def _check() -> None:
    """スカラー版と同じ代表例。Isaac は起動しない。"""
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[8]
    description = root / "robot_description"
    if str(description) not in sys.path:
        sys.path.insert(0, str(description))
    from sole_pressure import CORNER_KEYS, distribute_newtons

    half_x = 0.10
    half_y = 0.05
    cases = [
        (30.0, 0.0, 0.0),
        (30.0, 0.05, 0.0),
        (30.0, 0.10, 0.05),
        (12.0, -0.04, 0.03),
        (0.0, 0.02, -0.01),
    ]
    totals = torch.tensor([item[0] for item in cases])
    xs = torch.tensor([item[1] for item in cases])
    ys = torch.tensor([item[2] for item in cases])
    batched = corner_newtons(totals, xs, ys, half_x, half_y)
    for row, (total, x_cop, y_cop) in enumerate(cases):
        scalar = distribute_newtons([(x_cop, y_cop, total)], half_x, half_y)
        expected = torch.tensor([scalar[key] for key in CORNER_KEYS])
        if not torch.allclose(batched[row], expected, atol=1.0e-4):
            raise SystemExit(f"corner mismatch row {row}: {batched[row].tolist()} != {expected.tolist()}")
    print("sole_corners ok")


if __name__ == "__main__":
    _check()
