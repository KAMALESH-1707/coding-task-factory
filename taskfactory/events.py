"""Structured event log. Every pipeline decision is written here.

The dashboard tails this file live, and the evidence report is built from it,
so what judges see on screen and in the report is the same data.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

ICONS = {"start": "▶", "ok": "✅", "warn": "⚠️", "fail": "❌", "stop": "⛔", "info": "·"}


class EventLog:
    def __init__(self, path: Path, echo: bool = True):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.echo = echo
        self._lock = threading.Lock()

    def emit(self, task: str, stage: str, status: str, message: str, **data):
        ev = {"ts": round(time.time(), 3), "task": task, "stage": stage,
              "status": status, "message": message, "data": data}
        with self._lock:
            with self.path.open("a") as fh:
                fh.write(json.dumps(ev, default=str) + "\n")
        if self.echo:
            icon = ICONS.get(status, "·")
            print(f"{icon} [{task}] {stage:<11} {message}", file=sys.stderr, flush=True)
        return ev


def read_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out
