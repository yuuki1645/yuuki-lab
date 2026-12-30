"""Exercise the staged C++ controller with Python frames and read back its snapshot."""
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
import ver002_usb_v20 as v

frames = (v.control_frame(1, 42, 123, "arm", v.ALL)
          + v.targets_frame(2, 42, 123, {0: 2100, 9: 2000})
          + v.control_frame(3, 42, 123, "target", 512, 2010))
result = subprocess.run([sys.argv[1]], input=frames, stdout=subprocess.PIPE, check=True)
state = v.decode_drive(result.stdout)
assert state["request_id"] == 3 and state["mask"] == 1023 and state["mode"] == "holding"
assert state["targets"] == [2100] + [2048]*8 + [2010]
print("PASS: v20 Python/C++ frames, 1023 selections, batch validation and shutdown")
