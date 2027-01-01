"""BMI270 batches -> body (+X forward, +Y left, +Z up) -> world, wxyz.
No drive or serial writes. Device time drives fusion, independent of LAN jitter.
"""
from collections import deque
import json
import math
from pathlib import Path
import struct

FRAME = 0x24
BATCH = struct.Struct("<III" + "I6h"*4 + "4B")
G = 9.80665
ZERO = (0., 0., 0.)
IDENTITY = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
CONFIG = Path.home() / ".yuuki-lab" / "waist_imu.json"


def cross(a, b):
    x, y, z = a
    i, j, k = b
    return y*k-z*j, z*i-x*k, x*j-y*i


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def unit(a):
    length = math.hypot(*a)
    if length < 1e-8:
        raise ValueError("姿勢を判定できません")
    return tuple(x/length for x in a)


def mul(a, b):
    w, x, y, z = a
    h, i, j, k = b
    return (w*h-x*i-y*j-z*k, w*i+x*h+y*k-z*j,
            w*j-x*k+y*h+z*i, w*k+x*j-y*i+z*h)


def up(q):
    w, x, y, z = q
    return (2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y))


def yaw(q):
    w, x, y, z = q
    return math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z))


def heading(rad):
    return (math.cos(rad/2), 0., 0., math.sin(rad/2))


def tilt(a):
    x, y, z = a
    r, p = math.atan2(y, z)/2, math.atan2(-x, math.hypot(y, z))/2
    return mul((math.cos(p), 0., math.sin(p), 0.), (math.cos(r), math.sin(r), 0., 0.))


def defaults():
    return dict(matrix=IDENTITY, bias=ZERO, level=False, forward=False, gyro=False)


def load(path=CONFIG):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        a, b, c = data["matrix"]
        for v in (a, b, c, data["bias"]):
            if len(v) != 3 or not all(type(x) in (float, int) and math.isfinite(x) for x in v):
                raise ValueError()
        if (any(abs(math.hypot(*v)-1) > 1e-6 for v in (a, b, c)) or
                abs(dot(cross(a, b), c)-1) > 1e-6 or math.hypot(*data["bias"]) > .2 or
                set(data) != set(defaults()) or
                any(type(data[k]) is not bool for k in ("level", "forward", "gyro"))):
            raise ValueError()
        return data, None
    except FileNotFoundError:
        return defaults(), None
    except (ValueError, OSError, TypeError, KeyError, OverflowError):
        return defaults(), "IMU 補正ファイルを確認してください"


class Waist:
    def __init__(self, calibration=None):
        self.cal = calibration or defaults()
        self.seq = self.us = self.at = self.last = self.q = None
        self.history = deque(maxlen=100)
        self.integral = ZERO
        self.gaps = 0
        self.hz = 0.

    def snapshot(self, now):
        if self.last is None:
            return None
        age = max(0, round((now-self.at)*1000))
        if age > 250:
            return dict(valid=False, issue="stale", age_ms=age)
        return dict(self.last, age_ms=age)

    def prepare(self, action, now):
        if action == "clear":
            return defaults()
        if self.at is None or now-self.at > .25 or not self.last["valid"]:
            raise ValueError("新しい IMU データを待っています")
        if action == "yaw":
            return self.cal
        if action not in ("level", "forward", "gyro"):
            raise ValueError("不明な操作")
        if len(self.history) < 100:
            raise ValueError("約1秒静止してください")
        acc, gyro = zip(*self.history)
        a, g = [tuple(sum(col)/len(rows) for col in zip(*rows)) for rows in (acc, gyro)]
        if (abs(math.hypot(*a)-G) > .6 or math.hypot(*g) > .12 or
                any(math.dist(x, a) > .55 or math.dist(y, g) > .04 for x, y in self.history)):
            raise ValueError("揺れています。約1秒静止して再操作してください")
        if action == "gyro":
            return dict(self.cal, bias=g, gyro=True)
        if action == "level":
            z = unit(a)
            # Arbitrary initial heading. The second pose fixes the forward axis.
            seed = IDENTITY[0] if abs(z[0]) < .95 else IDENTITY[1]
        else:
            if not self.cal["level"]:
                raise ValueError("先に水平補正を行ってください")
            z = self.cal["matrix"][2]
            if not math.cos(math.radians(46)) <= dot(unit(a), z) <= math.cos(math.radians(19)):
                raise ValueError("腰の前側を下げて 20〜45° 傾けてください")
            seed = tuple(-v for v in a)
        y = unit(cross(z, seed))
        return dict(self.cal, matrix=(cross(y, z), y, z), level=True, forward=action == "forward")

    def apply(self, action, cal):
        if action == "yaw":
            self.q = mul(heading(-yaw(self.q)), self.q)
        else:
            self.cal = cal
            self.integral = ZERO
            self.q = None
            self.history.clear()
        self.last = self.at = None

    def fuse(self, a, gyro, dt):
        norm = math.hypot(*a)
        if self.q is None:
            if abs(norm-G) > 1.5:
                return
            self.q = tilt(a)  # Start tilted if the tether already tilted the waist.
            self.integral = ZERO
            return
        # Six-axis Mahony PI feedback. Reject acceleration far from gravity.
        error = ZERO
        if abs(norm-G) < 1.2:
            error = cross(unit(a), up(self.q))
            self.integral = tuple(max(-.05, min(.05, b+.05*e*dt))
                                  for b, e in zip(self.integral, error))
        rate = tuple(g+3*e+b for g, e, b in zip(gyro, error, self.integral))
        dq = mul(self.q, (0., *rate))
        self.q = unit(tuple(v+.5*dt*d for v, d in zip(self.q, dq)))

    def ingest(self, payload, boot, now):
        device, seq, errors, *values = BATCH.unpack(payload)
        version, mask, ready, reserved = values[-4:]
        if version != 20 or mask > 15 or ready > 1 or reserved or (not ready and mask):
            raise ValueError("Invalid IMU batch")
        if device != boot:
            return []
        if self.seq is not None:
            step = (seq-self.seq) & 0xffffffff
            if not 0 < step < 0x80000000:
                return []
            self.gaps += step-1
            if step > 1:
                self.history.clear()
        self.seq = seq
        rows = []
        for i in range(4):
            us, *counts = values[7*i:7*i+7]
            dt = ((us-self.us) & 0xffffffff)*1e-6 if self.us is not None else 0.
            self.us = us
            row = dict(boot_id=boot, seq=seq, index=i, device_us=us, errors=errors,
                       gaps=self.gaps, valid=False, calibration=self.cal)
            if not 0 < dt <= .1:
                self.history.clear()
                self.q = None
                self.hz = 0.
            if not mask & (1 << i):
                row["issue"] = "read" if ready else "init"
                self.history.clear()
                self.q = None
            else:
                raw_a = tuple(v*G/8192 for v in counts[:3])
                raw_g = tuple(math.radians(v*2000/32768) for v in counts[3:])
                self.history.append((raw_a, raw_g))
                unbiased = tuple(v-b for v, b in zip(raw_g, self.cal["bias"]))
                a, g = [tuple(dot(axis, v) for axis in self.cal["matrix"]) for v in (raw_a, unbiased)]
                self.fuse(a, g, dt)
                if 0 < dt <= .1:
                    self.hz = .96*self.hz + .04/dt if self.hz else 1/dt
                row.update(raw=counts, accel_m_s2=a, gyro_rad_s=g, hz=round(self.hz, 1))
                if self.q is None:
                    row["issue"] = "gravity"
                else:
                    x, y, z = up(self.q)
                    row.update(valid=True, orientation_wxyz=self.q, projected_gravity=(-x, -y, -z),
                               roll_deg=math.degrees(math.atan2(y, z)),
                               pitch_deg=math.degrees(math.atan2(-x, math.hypot(y, z))),
                               yaw_deg=math.degrees(yaw(self.q)))
            rows.append(row)
        self.at, self.last = now, rows[-1]
        return rows
