"""Tolerance for tests that check a wait lasted at least its timeout."""

import time

# asyncio may fire a timer up to one clock tick early: about 16 ms on Windows, next to nothing on
# Linux and macOS. A timeout that ends a tick early is harmless; only waiting too long would matter.
CLOCK_TICK = time.get_clock_info("monotonic").resolution
