"""Point-in-time hints for an operator. No background monitor or automatic launch."""

import ctypes
import sys


def session_status() -> tuple[int | None, bool | None]:
    if sys.platform != "win32":
        return None, None

    class LastInput(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("tick", ctypes.c_uint32)]

    class PowerStatus(ctypes.Structure):
        _fields_ = [
            ("ac", ctypes.c_ubyte),
            ("battery", ctypes.c_ubyte),
            ("percent", ctypes.c_ubyte),
            ("status", ctypes.c_ubyte),
            ("life", ctypes.c_uint32),
            ("full", ctypes.c_uint32),
        ]

    idle = ac = None
    try:
        info = LastInput(ctypes.sizeof(LastInput), 0)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            elapsed = (ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xFFFFFFFF
            # A non-monotone timestamp must not be mistaken for weeks of idle time.
            if elapsed < 0x80000000:
                idle = elapsed // 1000
    except (AttributeError, OSError):
        pass
    try:
        power = PowerStatus()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power)) and power.ac in (0, 1):
            ac = bool(power.ac)
    except (AttributeError, OSError):
        pass
    return idle, ac


def resource_advice():
    idle, ac = session_status()
    supply = {True: "接电", False: "电池供电", None: "供电未知"}[ac]
    activity = "空闲时长未知" if idle is None else f"无输入 {idle} 秒"
    prefix = f"科研资源建议 · {supply} · {activity} · "
    if ac is True and idle is not None and idle >= 300:
        return prefix + "核实空闲后 CPU ≤75%、内存 ≤50%，可按需用 GPU，恢复操作立即降载"
    hold = "，暂停重计算" if ac is not True or idle is None else ""
    return prefix + "CPU、内存各 ≤15%，禁用 GPU，避免大下载" + hold
