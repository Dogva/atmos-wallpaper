"""Timing shared by the classic desktop players and preview."""

import time

DEFAULT_FPS = 60
BACKGROUND_FPS = 10
CLEAR, PARTIAL, COVERED = range(3)  # desktop_visibility in packaging/desktop.c


def next_frame(now, due, fps):
    # Keep the cadence through timer jitter, but never burst to catch up.
    period = 1 / fps
    return due + period if due + period > now else now + period


def until_minute():
    return 60 - time.time() % 60
