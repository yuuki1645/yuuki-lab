"""Host-only regression tests: IDs, session-scoped right-leg requests, and the two firmware sources.

No ESP32 toolchain or devices are required. This does not replace PlatformIO
firmware builds or hardware validation.
"""
from pathlib import Path
import os
import subprocess
import tempfile
import sys

root = Path(__file__).resolve().parents[2]
subprocess.run([sys.executable, str(root / "config/generate_ver002_limits.py"), "--check"], check=True)
compiler = os.environ.get("CXX", "g++")
includes = [
    "core-rt/tests/stubs", "core-rt/src", "link/include", "atom-ftscs/include", "atom-foot/include"
]
flags = [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror"] + [
    f"-I{root / path}" for path in includes
]
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "test_ver002_bus"
    subprocess.run(flags + [str(root / "core-rt/tests/test_ver002_bus.cpp"),
                            "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
    drive_exe = Path(tmp) / "test_right_test"
    subprocess.run(flags + [str(root / "core-rt/tests/test_right_test.cpp"),
                            "-o", str(drive_exe)], check=True)
    subprocess.run([str(drive_exe)], check=True)
    joint_exe = Path(tmp) / "test_joint_control"
    subprocess.run(flags + [str(root / "core-rt/tests/test_joint_control.cpp"),
                            "-o", str(joint_exe)], check=True)
    subprocess.run([sys.executable, str(root / "link/tests/check_v20.py"), str(joint_exe)],
                   check=True)
    foot_exe = Path(tmp) / "test_foot_voltage"
    subprocess.run(flags + [str(root / "core-rt/tests/test_foot_voltage.cpp"),
                            "-o", str(foot_exe)], check=True)
    subprocess.run([str(foot_exe)], check=True)
    diag_exe = Path(tmp) / "test_ft_diagnostics"
    subprocess.run(flags + [str(root / "core-rt/tests/test_ft_diagnostics.cpp"),
                            "-o", str(diag_exe)], check=True)
    subprocess.run([str(diag_exe)], check=True)
    usb_exe = Path(tmp) / "test_ver002_usb"
    subprocess.run(flags + [str(root / "core-rt/tests/test_ver002_usb.cpp"),
                            "-o", str(usb_exe)], check=True)
    golden = Path(tmp) / "golden.txt"
    with golden.open("w") as out:
        subprocess.run([str(usb_exe), "--golden"], stdout=out, check=True)
    subprocess.run([sys.executable, str(root / "link/tests/test_ver002_usb.py")],
                   env={**os.environ, "VER002_GOLDEN": str(golden)}, check=True)
    subprocess.run([sys.executable, str(root / "link/tests/test_ver002_v20.py")], check=True)
    imu_exe = Path(tmp) / "test_waist"
    subprocess.run(flags + [str(root / "core-rt/tests/test_waist.cpp"),
                            str(root / "core-rt/src/bmi270_waist.cpp"), "-o", str(imu_exe)], check=True)
    subprocess.run([str(imu_exe)], check=True)
    loop_exe = Path(tmp) / "test_ver002_foot_loop"
    subprocess.run(flags + ["-DVER002_SIMULATED_BUS", "-DARDUINO_USB_MODE=1", "-DCONFIG_IDF_TARGET_ESP32S3=1",
                            str(root / "core-rt/tests/test_ver002_foot_loop.cpp"),
                            str(root / "core-rt/src/bmi270_waist.cpp"), "-o", str(loop_exe)], check=True)
    subprocess.run([str(loop_exe)], check=True)
    pid_exe = Path(tmp) / "test_servo_pid_maintenance"
    subprocess.run(flags + [str(root / "core-rt/tests/test_servo_pid_maintenance.cpp"),
                            "-o", str(pid_exe)], check=True)
    subprocess.run([str(pid_exe)], check=True)
    subprocess.run(flags + ["-c", str(root / "core-rt/src/servo_pid_maintenance/main.cpp"),
                            "-o", str(Path(tmp) / "pid_maintenance.o")], check=True)
    print("PASS: maintenance-only P36/P32, mixed-profile recovery, clean-silence readback, strict failure stop and relock")
    display_exe = Path(tmp) / "test_foot_display"
    subprocess.run(flags + [str(root / "core-rt/src/foot_voltage_test/main.cpp"),
                            str(root / "core-rt/tests/test_foot_display.cpp"),
                            "-o", str(display_exe)], check=True)
    subprocess.run([str(display_exe)], check=True)
    for side in (0, 1):
        pins_exe = Path(tmp) / f"test_foot_pins_{side}"
        subprocess.run(flags + [f"-DVER002_FOOT_INDEX={side}",
                                str(root / "atom-foot/src/rs485_foot/main.cpp"),
                                str(root / "core-rt/tests/test_foot_pins.cpp"),
                                "-o", str(pins_exe)], check=True)
        subprocess.run([str(pins_exe)], check=True)
print("PASS: ten-axis and legacy right-leg controllers, lease and fault tests, 12 unique IDs, old/reserved IDs rejected, request/reply checks, both foot IDs and actual I2C setup pins, ADS1115 conversion, FT-SCS diagnostics, LCD and load tests, production sweep with both feet, host firmware checks")
