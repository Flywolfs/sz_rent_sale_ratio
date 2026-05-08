#!/usr/bin/env python3
"""轻量级触摸注入 — 使用 sendevent 绕过 INJECT_EVENTS 权限

原理: 直接向 /dev/input/eventX 写入触摸事件，内核级别注入。
"""

import subprocess, struct, time, re

def find_touch_device() -> str:
    """寻找触摸屏设备路径"""
    result = subprocess.run(
        "adb shell getevent -pl 2>/dev/null",
        shell=True, capture_output=True, text=True
    )
    lines = result.stdout.split("\n")
    current_dev = None
    for line in lines:
        if line.startswith("add device"):
            current_dev = line.split(":")[-1].strip()
        if "ABS_MT_POSITION_X" in line and current_dev:
            return current_dev
    return "/dev/input/event1"


TOUCH_DEV = find_touch_device()

EV_ABS = 3
EV_SYN = 0
SYN_REPORT = 0
ABS_MT_TRACKING_ID = 57
ABS_MT_POSITION_X = 53
ABS_MT_POSITION_Y = 54
ABS_MT_TOUCH_MAJOR = 48
ABS_MT_PRESSURE = 58


def _send(cmd: str):
    subprocess.run(f"adb shell {cmd}", shell=True, capture_output=True)


def tap(x: int, y: int):
    """在 (x,y) 坐标模拟一次点击"""
    dev = TOUCH_DEV
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_TRACKING_ID} 0")
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_POSITION_X} {x}")
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_POSITION_Y} {y}")
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_TOUCH_MAJOR} 5")
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_PRESSURE} 50")
    _send(f"sendevent {dev} {EV_SYN} {SYN_REPORT} 0")
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_TRACKING_ID} -1")
    _send(f"sendevent {dev} {EV_SYN} {SYN_REPORT} 0")


def swipe(x1: int, y1: int, x2: int, y2: int, steps: int = 20, duration_ms: int = 300):
    """从 (x1,y1) 滑动到 (x2,y2)"""
    dev = TOUCH_DEV
    step_delay = duration_ms / 1000.0 / steps if steps > 0 else 0.01

    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_TRACKING_ID} 0")
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_POSITION_X} {x1}")
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_POSITION_Y} {y1}")
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_TOUCH_MAJOR} 5")
    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_PRESSURE} 50")
    _send(f"sendevent {dev} {EV_SYN} {SYN_REPORT} 0")

    for i in range(1, steps + 1):
        cx = x1 + (x2 - x1) * i // steps
        cy = y1 + (y2 - y1) * i // steps
        _send(f"sendevent {dev} {EV_ABS} {ABS_MT_POSITION_X} {cx}")
        _send(f"sendevent {dev} {EV_ABS} {ABS_MT_POSITION_Y} {cy}")
        _send(f"sendevent {dev} {EV_SYN} {SYN_REPORT} 0")
        time.sleep(step_delay)

    _send(f"sendevent {dev} {EV_ABS} {ABS_MT_TRACKING_ID} -1")
    _send(f"sendevent {dev} {EV_SYN} {SYN_REPORT} 0")


if __name__ == "__main__":
    import json
    from pathlib import Path

    print(f"触摸设备: {TOUCH_DEV}")

    calib = Path(__file__).parent.parent.parent / "coords_calibrated.json"
    if calib.exists():
        data = json.loads(calib.read_text())
        W, H = data["resolution"]["width"], data["resolution"]["height"]
    else:
        W, H = 1080, 1920
    print(f"分辨率: {W}x{H}")

    print("测试点击屏幕中心...")
    tap(int(W * 0.5), int(H * 0.5))
    print(f"已发送点击 — 手机屏幕中间有反应吗？")
