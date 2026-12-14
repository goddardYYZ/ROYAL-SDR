"""Release identity and isolated per-branch user storage."""
import os
from pathlib import Path

VERSION = "1.12.26.1"


def channel(root=None):
    override = os.environ.get("ROYAL_SDR_CHANNEL")
    if override in ("main", "testing"):
        return override
    root = Path(root) if root is not None else Path(__file__).resolve().parent
    try:
        head = (root / ".git" / "HEAD").read_text().strip()
        if head == "ref: refs/heads/testing":
            return "testing"
    except OSError:
        pass
    # Source archives and normal installations default to the stable channel.
    return "main"


def namespace(root=None):
    return "royal-sdr-testing" if channel(root) == "testing" else "royal-sdr"
