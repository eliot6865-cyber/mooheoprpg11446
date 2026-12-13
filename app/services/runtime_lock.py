"""Runtime synchronization primitive for server and single-threaded browser workers.

Pyodide executes synchronous Python calls on a single worker event loop and does
not provide functional Python threading. Browser callers must serialize messages
to this runtime; native server processes retain the re-entrant thread lock.
"""
from contextlib import nullcontext
import sys


def create_runtime_lock(runtime_platform: str | None = None):
    """Return a real re-entrant lock on servers and a no-op context in Pyodide.

    The no-op branch is safe only for a single-threaded runtime whose caller
    serializes all state transitions. It must not be used by threaded servers.
    runtime_platform is injectable for deterministic platform tests.
    """
    platform_name = sys.platform if runtime_platform is None else runtime_platform
    if platform_name == "emscripten":
        return nullcontext()

    from threading import RLock

    return RLock()
