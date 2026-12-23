"""Settings files (JSON) in data/ that survive a power cut: written to a
temporary file beside the old one, which then takes its place in one step. A
file that cannot be read is put aside (<name>.damaged-<time>) instead of being
overwritten by the next save."""

import json
import os
import time


def load(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        if isinstance(v, type(default)):
            return v
        why = f"{type(v).__name__} instead of {type(default).__name__}"
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as e:
        why = str(e)
    aside = f"{path}.damaged-{int(time.time())}"
    try:
        os.replace(path, aside)
        print(f"[settings] {os.path.basename(path)} cannot be read ({why}); kept as {os.path.basename(aside)}")
    except OSError as e:
        print(f"[settings] {os.path.basename(path)} cannot be read ({why}): {e}")
    return default


def save(path: str, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
