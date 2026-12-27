"""Publish completed files and directories with a single rename."""

import os
import time

RETRY_DELAYS = (0.025, 0.05, 0.1, 0.2, 0.4, 0.8)


def publish_atomic(src, dest, *, replace=True, delays=RETRY_DELAYS):
    """Retry transient Windows locks. Never fall back to a partial copy."""
    move = os.replace if replace else os.rename
    for delay in (*delays, None):
        try:
            # POSIX rename can silently replace a file or an empty directory.
            if not replace and os.path.lexists(dest):
                raise FileExistsError(dest)
            move(src, dest)
            return
        except PermissionError as exc:
            if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)
