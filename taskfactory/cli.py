"""Command line entry point.

  python -m taskfactory run      --config configs/click.yaml [--provider litellm|replay|session]
  python -m taskfactory harbor   [--tasks tasks] [--repeats 1]
  python -m taskfactory report   [--run RUN_ID]
  python -m taskfactory pending                     # prompts awaiting answers (session provider)
  python -m taskfactory dashboard                   # live web view
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from .config import ROOT, Paths, RepoConfig


def cmd_run(a):
    from .pipeline import Factory
    cfg = RepoConfig.load(a.config)
    f = Factory(cfg, ROOT, provider=a.provider, refresh=a.refresh, run_id=a.run_id)
    sandboxed = bool(f.P.sandbox)
    latest = ROOT / "evidence" / "runs" / "LATEST"
    latest.parent.mkdir(parents=True, exist_ok=True)
    if not sandboxed:                       # dashboard runs never replace the submission
        latest.write_text(f.run_id)
    s = f.run(only=a.only)
    print(json.dumps({k: s[k] for k in ("run_id", "accepted", "rejected", "pending", "seconds")},
                     indent=1))
    if s["pending"] or not s["accepted"]:
        pend = list((ROOT / "cache" / "pending").glob("*.prompt.md"))
        if pend:
            print(f"\n{len(pend)} prompt(s) awaiting a model answer in cache/pending/", file=sys.stderr)
            return 3
    if not sandboxed:
        from .report import build_report
        build_report(ROOT, f.run_id)
    return 0


def cmd_pending(a):
    for p in sorted((ROOT / "cache" / "pending").glob("*.prompt.md")):
        print(p.name, p.read_text().splitlines()[0])


def cmd_harbor(a):
    from .events import EventLog
    from .harbor_runner import validate_all
    run_id = time.strftime("harbor-%Y%m%d-%H%M%S")
    out = ROOT / "evidence" / "harbor" / run_id
    ev = EventLog(out / "events.jsonl")
    rows = validate_all(ROOT / a.tasks, out, ev, a.repeats)
    (out / "results.json").write_text(json.dumps(rows, indent=1))
    (ROOT / "evidence" / "harbor" / "LATEST").write_text(run_id)
    ok = all(r["pass"] for r in rows) and rows
    print(f"\n{'ALL PASS' if ok else 'FAILURES'}: {sum(r['pass'] for r in rows)}/{len(rows)} "
          f"harbor checks as expected -> {out / 'results.json'}")
    from .report import build_report
    build_report(ROOT, None)
    return 0 if ok else 1


def cmd_report(a):
    from .report import build_report
    print(build_report(ROOT, a.run))


def cmd_dashboard(a):
    return subprocess.call([sys.executable, "-m", "streamlit", "run",
                            str(ROOT / "dashboard" / "app.py"), "--server.port", str(a.port),
                            "--server.headless", "true"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="taskfactory", description="Coding Task Factory")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="generate + validate tasks")
    r.add_argument("--config", default="configs/click.yaml")
    r.add_argument("--provider", default="litellm", choices=["litellm", "replay", "session"])
    r.add_argument("--refresh", action="store_true", help="ignore cached model answers")
    r.add_argument("--only", nargs="*")
    r.add_argument("--run-id")
    r.set_defaults(fn=cmd_run)
    h = sub.add_parser("harbor", help="official nop/oracle validation in Docker")
    h.add_argument("--tasks", default="tasks")
    h.add_argument("--repeats", type=int, default=1)
    h.set_defaults(fn=cmd_harbor)
    rp = sub.add_parser("report", help="rebuild evidence report")
    rp.add_argument("--run")
    rp.set_defaults(fn=cmd_report)
    sub.add_parser("pending").set_defaults(fn=cmd_pending)
    d = sub.add_parser("dashboard")
    d.add_argument("--port", type=int, default=8501)
    d.set_defaults(fn=cmd_dashboard)
    a = ap.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
