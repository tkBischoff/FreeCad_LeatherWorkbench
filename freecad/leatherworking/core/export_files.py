"""Publish a finished export without destroying the previous one on failure."""

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory


def publish_export(destination: Path, writer: Callable[[Path], None]) -> None:
    """Run a synchronous writer beside the destination, then replace it atomically."""
    destination = destination.absolute()
    with TemporaryDirectory(prefix=".leather-export-", dir=destination.parent) as directory:
        candidate = Path(directory) / destination.name
        writer(candidate)
        if candidate.stat().st_size == 0:
            raise OSError(f"Cannot publish empty export: {destination}")
        candidate.replace(destination)
