"""Windows runs a program that has no window yet on the slow efficiency cores when it is opened from
a shortcut: the same start-up work took about 4 times as long. Standard library only, so that the
entry point can call it before the slow imports."""
import sys

PROCESS_POWER_THROTTLING = 4       # PROCESS_INFORMATION_CLASS
EXECUTION_SPEED = 1


def full_speed(on: bool) -> bool:
    """True: never slow this process down. False: Windows decides again (its default)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        state = (ctypes.c_ulong * 3)(1, EXECUTION_SPEED if on else 0, 0)     # version, control mask, throttled
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        return bool(kernel32.SetProcessInformation(ctypes.c_void_p(kernel32.GetCurrentProcess()),
                                                   PROCESS_POWER_THROTTLING, state, ctypes.sizeof(state)))
    except (OSError, AttributeError):      # older Windows: no such setting
        return False
