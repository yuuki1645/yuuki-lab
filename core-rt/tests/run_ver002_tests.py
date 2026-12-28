"""Host-only regression tests: IDs, read-only requests, and the two firmware sources.

No ESP32 toolchain or devices are required. This does not replace PlatformIO
firmware builds or hardware validation.
"""
from pathlib import Path
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
compiler = os.environ.get("CXX", "g++")
includes = [
    "core-rt/tests/stubs", "core-rt/src", "link/include", "atom-ftscs/include"
]
flags = [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror"] + [
    f"-I{root / path}" for path in includes
]
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "test_ver002_bus"
    subprocess.run(flags + [str(root / "core-rt/tests/test_ver002_bus.cpp"),
                            "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
    subprocess.run(flags + ["-fsyntax-only", str(root / "core-rt/src/ver002/main.cpp")], check=True)
    for side in (0, 1):
        subprocess.run(flags + [f"-DVER002_FOOT_INDEX={side}", "-fsyntax-only",
                                str(root / "atom-foot/src/rs485_id/main.cpp")], check=True)
print("PASS: 12 unique IDs, old/reserved IDs rejected, request/reply checks, both foot IDs, host syntax checks")
