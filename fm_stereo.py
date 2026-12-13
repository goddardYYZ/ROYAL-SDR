"""FM multiplex helpers for stereo and RDS/RBDS."""
import array
import json
import os
from pathlib import Path
import shutil
import sys
import time

MPX_RATE = 192000
AUDIO_RATE = 48000


def tool(name):
    # Our installer uses an unprivileged, dedicated binary directory.
    path = Path(os.environ.get("XDG_DATA_HOME", Path.home()/".local/share")) / "royal-sdr" / "fm-tools" / name
    return str(path) if path.is_file() and os.access(path, os.X_OK) else shutil.which(name)


def clean(value):
    return "".join(c for c in value if c.isprintable()).strip()[:128] if isinstance(value, str) else ""


def rds_update(previous, line):
    try:
        data = json.loads(line)
    except (ValueError, TypeError):
        return previous
    if not isinstance(data, dict):
        return previous
    pi = clean(data.get("pi"))
    if not pi:
        return previous
    state = dict(previous) if previous.get("pi") == pi else {}
    state.update(pi=pi, seen=time.monotonic())
    state["groups"] = previous.get("groups",0)+1
    bler = data.get("bler")
    if isinstance(bler,(int,float)) and 0 <= bler <= 100:
        state["bler"] = bler
    for key in ("partial_ps", "partial_radiotext", "ps", "prog_type", "radiotext"):
        value = clean(data.get(key))
        if value:
            if key == "radiotext" and value != state.get(key):
                state.pop("title", None)
                state.pop("artist", None)
            state[key] = value
    rt = data.get("radiotext_plus")
    if isinstance(rt, dict):
        if rt.get("item_running") is False or ("item_toggle" in rt and rt["item_toggle"] != state.get("toggle")):
            state.pop("title", None)
            state.pop("artist", None)
        if "item_toggle" in rt:
            state["toggle"] = rt["item_toggle"]
        tags = rt.get("tags")
        if rt.get("item_running") is not False and isinstance(tags, list):
            for tag in tags:
                if isinstance(tag, dict):
                    key = {"item.title":"title", "item.artist":"artist"}.get(tag.get("content-type"))
                    value = clean(tag.get("data"))
                    if key and value:
                        state[key] = value
    return state


def pcm_blend(pcm, percent):
    """Attenuate the noisy L-R signal while preserving L+R."""
    if percent >= 100: return pcm
    if percent <= 0: return pcm_mono(pcm)
    for i in range(0,len(pcm)-1,2):
        left,right=pcm[i],pcm[i+1]
        pcm[i]=round((left*(100+percent)+right*(100-percent))/200)
        pcm[i+1]=round((right*(100+percent)+left*(100-percent))/200)
    return pcm


def pcm_mono(pcm):
    """Mix interleaved stereo into two identical output channels."""
    for i in range(0, len(pcm)-1, 2):
        mixed = (pcm[i]+pcm[i+1])//2
        pcm[i] = pcm[i+1] = mixed
    return pcm


def write_all(stream, data, stop):
    view = memoryview(data)
    while view and not stop.is_set():
        n = stream.write(view)
        if not n:
            raise BrokenPipeError("FM pipe closed")
        view = view[n:]
