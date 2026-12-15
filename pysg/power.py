"""Power source of the PC: on a laptop running on battery Windows lowers the processor speed, and MAME (one emulated
CPU at a time, on one core) can run ten times slower: a sound test measured 10.8x on mains power, 1.0x on battery.
The app warns before a long job and notes it in the status bar while the job runs."""
from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class PowerState:
    on_battery: bool       # no mains power (a desktop without battery is never on battery)
    saver: bool            # Windows battery saver on


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),        # 0 offline, 1 online, 255 unknown
        ("BatteryFlag", ctypes.c_ubyte),         # 128 no system battery, 255 unknown
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),    # 1 battery saver on
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


def power_state() -> PowerState | None:
    """The PC's power source, None outside Windows or when Windows cannot tell."""
    if sys.platform != "win32":
        return None
    status = _SystemPowerStatus()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return None
    except (AttributeError, OSError):
        return None
    if status.ACLineStatus == 255 and status.BatteryFlag in (128, 255):
        return None
    return PowerState(on_battery=status.ACLineStatus == 0, saver=bool(status.SystemStatusFlag & 1))


def slowed(state: PowerState | None) -> bool:
    """True when the power settings are likely to slow a long job down."""
    return state is not None and (state.on_battery or state.saver)


def wav_speed(size_before: int, size_after: int, seconds: float, channels: int, rate: int) -> float | None:
    """Emulation speed (1.0 = real time) from the growth of a WAV MAME is recording (16-bit samples)."""
    if seconds <= 0 or channels <= 0 or rate <= 0 or size_after < size_before:
        return None
    return (size_after - size_before) / (channels * rate * 2) / seconds
