"""Read and write the app's JSON files without losing data.

Writes go to a temp file that replaces the original, so a crash mid-save can't
truncate it. A file that can't be parsed is moved aside rather than treated as
empty, because the next save would otherwise overwrite whatever it held.
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path


def load_json(path: Path) -> tuple[dict, Path | None]:
    """Return (data, backup), where backup is set only if the file was damaged."""
    if not path.exists():
        return {}, None
    try:
        data = json.loads(path.read_text())
    except ValueError:
        data = None
    if isinstance(data, dict):
        return data, None
    backup = path.with_name(f"{path.name}.damaged-{datetime.now():%Y%m%d_%H%M%S_%f}")
    os.replace(path, backup)
    return {}, backup


def write_json(path: Path, data: dict) -> None:
    text = json.dumps(data, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.part")
    try:
        tmp.write_text(text)
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
