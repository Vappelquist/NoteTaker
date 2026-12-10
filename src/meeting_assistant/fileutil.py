"""Atomic file writes that tolerate Windows' file locking."""

from __future__ import annotations

import os
import time
from pathlib import Path

RETRIES = 40
RETRY_DELAY_S = 0.05


def write_text_atomic(path: Path, text: str) -> None:
    """Write via a temp file and rename over the target.

    On Windows the rename fails with PermissionError while another process
    (OneDrive, antivirus, the MCP server reading it) has the target open, so retry
    for up to ~2 s before giving up.
    """
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(RETRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == RETRIES - 1:
                raise
            time.sleep(RETRY_DELAY_S)
