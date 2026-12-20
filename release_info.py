"""Release identity and isolated per-branch user storage."""
import os
from pathlib import Path

VERSION = "1.12.26.2"
CHANNELS = {
    "main": "royal-sdr",
    "main-testing": "royal-sdr-main-testing",
    "kitty-main": "royal-sdr-kitty",
    "kitty-testing": "royal-sdr-kitty-testing",
    "testing": "royal-sdr-testing",  # legacy checkout
}


def channel(root=None):
    override = os.environ.get("ROYAL_SDR_CHANNEL")
    if override in CHANNELS:
        return override
    root = Path(root) if root is not None else Path(__file__).resolve().parent
    try:
        head = (root / ".git" / "HEAD").read_text().strip()
        prefix = "ref: refs/heads/"
        if head.startswith(prefix) and head[len(prefix):] in CHANNELS:
            return head[len(prefix):]
    except OSError:
        pass
    # Unlabelled archives default to main; set ROYAL_SDR_CHANNEL for other builds.
    return "main"


def namespace(root=None):
    return CHANNELS[channel(root)]
