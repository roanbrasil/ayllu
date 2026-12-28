"""Local evidence reuse for exact historical test batches only."""

import json
import os
import platform
import sys
import time
from importlib import metadata
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import patch_trials
from .record import digest

TTL = 3600


def environment():
    packages = sorted(
        (dist.name or "", dist.version or "") for dist in metadata.distributions()
    )
    return digest(
        [
            sys.executable,
            sys.version,
            sys.prefix,
            platform.platform(),
            packages,
            Path(patch_trials.__file__).read_text(),
            Path(__file__).read_text(),
        ]
    )


class EvidenceCache:
    def __init__(self, directory, refresh=False):
        self.directory = Path(directory)
        self.refresh = refresh
        self.runtime = environment()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)

    def key(self, plan, revision, selected):
        return digest(["impact-v1", self.runtime, plan, revision, selected])

    def read(self, key, selected):
        if self.refresh:
            return None
        path = self.directory / (key + ".json")
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
                return None
            data = json.loads(path.read_bytes())
            if (
                not isinstance(data, dict)
                or data.pop("digest") != digest(data)
                or data["key"] != key
            ):
                return None
            created = data["created"]
            checks = data["checks"]
            if (
                type(created) is int
                and 0 <= time.time() - created < TTL
                and isinstance(checks, dict)
                and set(checks) == set(selected)
                and all(type(v) is bool for v in checks.values())
            ):
                return checks, created
        except (KeyError, ValueError, RecursionError, OverflowError):
            return None
        return None

    def save(self, key, checks, created):
        data = {"key": key, "checks": checks, "created": created}
        data["digest"] = digest(data)
        with NamedTemporaryFile(dir=self.directory, delete=False) as tmp:
            path = Path(tmp.name)
        try:
            path.write_text(json.dumps(data))
            os.replace(path, self.directory / (key + ".json"))
        finally:
            path.unlink(missing_ok=True)
