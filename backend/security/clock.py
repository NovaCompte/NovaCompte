"""The clock of the lock delay: it must go on while the computer sleeps.

On a Mac time.monotonic stops during sleep. With it, closing the lid for a night would leave the
accounts open in the morning. CLOCK_MONOTONIC_RAW goes on there, and
unlike CLOCK_MONOTONIC a change of the date of the Mac does not touch it. Windows already counts sleep.
"""

import time

from backend import platforms


def elapsed() -> float:
    """Seconds since an arbitrary moment, sleep included on Windows and on a Mac; never goes back."""
    if platforms.is_mac():
        return time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
    return time.monotonic()
