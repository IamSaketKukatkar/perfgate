"""Save and load measurements as JSON, so a baseline can be kept and reused."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from .measure import Sample, machine_info

FORMAT_VERSION = 1


def save(path: Path, command: list[str], samples: list[Sample], warmup: int) -> None:
    data = {
        "format_version": FORMAT_VERSION,
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "command": command,
        "warmup": warmup,
        "machine": machine_info(),
        "samples": [asdict(s) for s in samples],
    }
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def load(path: Path) -> tuple[dict, list[Sample]]:
    """Return ``(metadata, samples)``."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format_version") != FORMAT_VERSION:
        raise ValueError(f"{path}: unsupported results format")
    samples = [Sample(**s) for s in data.pop("samples")]
    return data, samples
