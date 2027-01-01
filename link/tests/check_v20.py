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

wire = subprocess.check_output([sys.argv[1], "--feedback"])
[(kind, payload), (arm_kind, arm_payload)] = v.FrameParser().feed(wire, 0)
assert kind == v.FEEDBACK_FAULT
diag = v.decode_feedback_fault(payload)
assert diag["reasons"] == ["overtemperature", "overcurrent"]
assert diag["channel"] == 7 and diag["servo_id"] == 23 and diag["joint"] == "left_knee_pitch"
assert diag["phase"] == "holding" and diag["elapsed_since_arm_ms"] == 28
assert diag["threshold"]["current_raw_max"] == 230
assert diag["measurement"]["current_a"] == 1.612 and diag["measurement"]["torque"] == 1
print("PASS: feedback diagnostic from C++ OFF through CRC to Python")

assert arm_kind == v.ARM_TIMING
arm = v.decode_arm_timing(arm_payload)
assert arm["arm_transactions"] == 80 and arm["setting_writes"] == 30
assert arm["completed"] and arm["arm_request_id"] == 45 and arm["deadline_ms"] == 125
assert arm["axes"][7]["settings_raw"] == dict(acceleration=1, speed=69, torque_limit=250)
