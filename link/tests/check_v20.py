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
assert arm["axes"][7]["settings_raw"] == dict(acceleration=1, speed=69, torque_limit=400)

wire = subprocess.check_output([sys.argv[1], "--tx"])
frames = v.FrameParser().feed(wire, 0)
assert [kind for kind, _ in frames] == [v.v19.SNAPSHOT, v.TIMING, v.FEEDBACK_FAULT, v.USB_TX]
tx = v.decode_usb_tx(frames[-1][1])
assert tx["boot_id"] == 42 and tx["seq"] == 9 and tx["tx_drops"] == 2
assert tx["accepted_bytes"] == 426 + 249 + 313 and tx["short_writes"] == 2
assert tx["min_free"] == 2048-373 and tx["capacity"] == 2048
assert tx["frames"]["snapshot"] == dict(attempts=4, refused=1, incomplete=1)
assert tx["frames"]["timing"] == dict(attempts=4, refused=1, incomplete=2)
assert tx["frames"]["usb_tx"]["refused"] == 1
print("PASS: bounded USB batch, pressure and partial writes through v20 parser")

wire = subprocess.check_output([sys.argv[1], "--progress"])
[(kind, payload)] = v.FrameParser().feed(wire, 0)
assert kind == v.USB_PROGRESS
progress = v.decode_usb_progress(payload)
assert progress == dict(boot_id=42, kicks=3, stalls=3, max_stall_ms=20,
                        pending_bytes=373, usb_init_core=0, loop_core=1)
print("PASS: bounded USB re-drive, drain detection and wraparound through v20 parser")

wire = subprocess.check_output([sys.argv[1], "--schedule"])
frames = v.FrameParser().feed(wire, 0)
assert [kind for kind, _ in frames] == [v.v19.SNAPSHOT, v.TIMING, v.SCHEDULE]
assert v.decode_schedule(frames[-1][1]) == dict(
    boot_id=42, seq=17, control_us=58000, foot_path_us=12000,
    publish_us=70000, completed_sweeps=5, fast=True, foot_reads=3,
    foot_deferred_mask=2, foot_age_ms=[5, None])
print("PASS: optional scheduling diagnostics with unchanged USB pressure budget")

wire = subprocess.check_output([sys.argv[1], "--evidence"])
[(kind, payload)] = v.FrameParser().feed(wire, 0)
assert kind == v.FAULT_EVIDENCE
diag = v.decode_fault_evidence(payload)
assert diag["cause"] == "hard_following" and diag["servo_id"] == 23
assert diag["measurement"]["torque"] == 1 and diag["measurement"]["torque_limit_raw"] == 400
assert diag["error_raw"] == 92 and diag["threshold"]["follow_counts"] == 91
assert diag["threshold"]["pause_counts"] == 68 and diag["threshold"]["stall_ms"] == 4000
print("PASS: first-fault evidence from C++ through CRC to Python")


wire = subprocess.check_output([sys.argv[1], "--pid"])
[(kind, payload), (kind2, payload2)] = v.FrameParser().feed(wire, 0)
assert kind == v.SERVO_CONFIG and kind2 == v.TRACKING
cfg = v.decode_servo_config(payload)
assert cfg["servo_id"] == 23 and cfg["settings"]["position_p_raw"] == 32
assert cfg["settings"]["position_d_raw"] == 4 and cfg["settings"]["position_i_raw"] == 2
track = v.decode_tracking(payload2)
assert track["goals67"][7] == 2084 and track["lag_ages_ms"][7] == 250
print("PASS: optional configuration and tracking C++/Python wire layouts")
