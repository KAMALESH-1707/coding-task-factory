"""Builds evidence/REPORT.md and evidence/metrics.json from audits and Harbor results."""
from __future__ import annotations

import json
from pathlib import Path

from .checks import pairwise_matrix
from .events import read_events


def _latest(path: Path) -> str | None:
    return path.read_text().strip() if path.exists() else None


def build_report(root: Path, run_id: str | None) -> str:
    ev = root / "evidence"
    run_id = run_id or _latest(ev / "runs" / "LATEST")
    summary = {}
    if run_id and (ev / "runs" / run_id / "summary.json").exists():
        summary = json.loads((ev / "runs" / run_id / "summary.json").read_text())
    audits = {}
    for a in sorted((ev / "tasks").glob("*/audit.json")):
        audits[a.parent.name] = json.loads(a.read_text())
    acc = {k: v for k, v in audits.items() if v.get("status") == "accepted"}
    harbor_id = _latest(ev / "harbor" / "LATEST")
    harbor = []
    if harbor_id and (ev / "harbor" / harbor_id / "results.json").exists():
        harbor = json.loads((ev / "harbor" / harbor_id / "results.json").read_text())

    smoke = []
    if (ev / "harbor_smoke" / "results.json").exists():
        smoke = json.loads((ev / "harbor_smoke" / "results.json").read_text())
    gate = []
    if run_id:
        evs = read_events(ev / "runs" / run_id / "events.jsonl")
        starts = [i for i, e in enumerate(evs) if e["task"] == "repo" and e["stage"] == "setup"]
        evs = evs[starts[-1]:] if starts else evs
        gate = [e for e in evs if e["stage"] in ("novelty", "variation") and e["status"] == "fail"]
        cheat_events = [e for e in evs if e["stage"] in ("cheater", "harden")]
    else:
        cheat_events = []

    texts = []
    for slug, a in acc.items():
        reqs = " ".join(r["text"] for r in a["spec"]["requirements"])
        texts.append((slug, a["title"] + " " + reqs))
    sim = pairwise_matrix(texts)

    m = {
        "run_id": run_id, "base_commit": summary.get("base_commit"),
        "accepted": len(acc), "rejected": sum(1 for a in audits.values() if a.get("status") == "rejected"),
        "gate_rejections": len(gate),
        "categories": sorted({a["category"] for a in acc.values()}),
        "modules": sorted({a["primary_module"] for a in acc.values()}),
        "max_pairwise_similarity": max((s["similarity"] for s in sim), default=0),
        "mean_mutation_score": round(sum(a["mutation"]["score"] for a in acc.values())
                                     / max(1, len(acc)), 3),
        "cheats_succeeded_before_hardening": sum(a["cheater"]["succeeded_before_hardening"]
                                                 for a in acc.values()),
        "cheats_blocked": sum(a["cheater"]["blocked"] for a in acc.values()),
        "plan_revisions": sum(a["plan"]["revisions"] - 1 for a in acc.values()),
        "checkpoint_repairs": sum(a["solve"]["checkpoint_repairs"] for a in acc.values()),
        "mean_clarity_before": round(sum(a["spec"]["lint_before"] for a in acc.values()) / max(1, len(acc)), 1),
        "mean_clarity_after": round(sum(a["spec"]["lint_after"] for a in acc.values()) / max(1, len(acc)), 1),
        "equivalent_mutants_excluded": sum(len(a["mutation"].get("equivalent", [])) for a in acc.values()),
        "harbor_checks": len(harbor), "harbor_pass": sum(1 for h in harbor if h["pass"]),
        "harbor_smoke_checks": len(smoke), "harbor_smoke_pass": sum(1 for h in smoke if h["pass"]),
        "llm": summary.get("llm"),
    }
    (ev / "metrics.json").write_text(json.dumps(m, indent=1))

    L = ["# Validation Evidence Report", "",
         f"- Repository: `{summary.get('repo')}` at `{summary.get('base_commit')}`",
         f"- Pipeline run: `{run_id}`", "",
         "## Summary", "",
         "| Metric | Value |", "|---|---|",
         f"| Tasks accepted | {m['accepted']} |",
         f"| Candidates rejected by novelty/variation gates | {m['gate_rejections']} |",
         f"| Candidates rejected after generation | {m['rejected']} |",
         f"| Distinct categories / modules | {len(m['categories'])} / {len(m['modules'])} |",
         f"| Max pairwise text similarity | {m['max_pairwise_similarity']} |",
         f"| Mean requirement clarity (draft -> frozen) | {m['mean_clarity_before']} -> {m['mean_clarity_after']} /100 |",
         f"| Supervisor plan revisions | {m['plan_revisions']} |",
         f"| Checkpoint stops repaired | {m['checkpoint_repairs']} |",
         f"| Mean mutation score | {m['mean_mutation_score']:.0%} |",
         f"| Cheats that passed before hardening | {m['cheats_succeeded_before_hardening']} |",
         f"| Cheats blocked by final tests | {m['cheats_blocked']} |",
         f"| Harbor checks as expected (official images) | {m['harbor_pass']}/{m['harbor_checks']} |",
         f"| Harbor checks as expected (local smoke image) | {m['harbor_smoke_pass']}/{m['harbor_smoke_checks']} |", "",
         "## Validation matrix (local runner, identical grading to Harbor verifier)", "",
         "| Task | Category | Reqs | fail_to_pass | pass_to_pass | nop | oracle | mutation | cheats blocked | repeat |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for slug, a in acc.items():
        v = a["validation"]
        L.append(f"| {slug} | {a['category']} | {len(a['spec']['requirements'])} | "
                 f"{len(v['f2p'])} | {v['p2p_count']} | {v['nop_reward']} | {v['oracle_reward']} | "
                 f"{a['mutation']['score']:.0%} | {a['cheater']['blocked']} | "
                 f"{a['repeatability']['runs']}x {'identical' if a['repeatability']['identical'] else 'DIFF'} |")
    if harbor:
        L += ["", f"## Harbor runs (`{harbor_id}`)", "",
              "| Task | Agent | Reward | Expected | OK |", "|---|---|---|---|---|"]
        for h in harbor:
            L.append(f"| {h['task']} | {h['agent']} | {h['reward']} | {h['expected']} | "
                     f"{'✅' if h['pass'] else '❌'} |")
    else:
        L += ["", "## Harbor runs (official images)", "",
              "Not run yet in this environment: `python -m taskfactory harbor` (needs Docker Hub access)."]
    if smoke:
        L += ["", "## Harbor smoke test (real `harbor run`, local base image)", "",
              "The build sandbox cannot pull from Docker Hub, so this run replaced only the "
              "`FROM`/clone lines of each Dockerfile with a locally built image of the same "
              "commit. `test.sh`, `solve.sh`, the hidden tests and grading are the packaged ones.", "",
              "| Task | Agent | Reward | Expected | OK | Seconds |", "|---|---|---|---|---|---|"]
        for h in smoke:
            L.append(f"| {h['task']} | {h['agent']} | {h['reward']} | {h['expected']} | "
                     f"{'✅' if h['pass'] else '❌'} | {h['seconds']} |")
    if gate:
        L += ["", "## Gate rejections (failure cases caught before generation)", ""]
        L += [f"- `{e['task']}` ({e['stage']}): {e['message']}" for e in gate]
    L += ["", "## Task variation", "", "| Pair | Similarity |", "|---|---|"]
    L += [f"| {s['a']} / {s['b']} | {s['similarity']} |" for s in sim]
    for slug, a in acc.items():
        L += ["", f"## {slug}: {a['title']}", "",
              f"- Category `{a['category']}`, module `{a['primary_module']}`, difficulty {a.get('difficulty')}",
              f"- Novelty: identifiers absent at base and upstream: {a.get('upstream', {}).get('novel')}",
              f"- Clarity {a['spec']['lint_before']} -> {a['spec']['lint_after']}; "
              f"linter issues fixed: {len(a['spec']['llm_issues'])}",
              f"- Plan revisions {a['plan']['revisions']}; checkpoint repairs {a['solve']['checkpoint_repairs']}",
              f"- Requirement coverage: " + ", ".join(f"{r}: {len(t)}" for r, t in
                                                     sorted(a['validation']['coverage'].items())),
              f"- Mutants killed {len(a['mutation']['killed'])}, survived {len(a['mutation']['survived'])}"]
        for s in a["mutation"]["survived"]:
            L.append(f"  - survived: {s['desc']} (reviewed in TECHNICAL.md)")
        for s in a["mutation"].get("equivalent", []):
            L.append(f"  - equivalent (excluded): {s['desc']}: {s['why']}")
        for r in a["cheater"]["rounds"]:
            L.append(f"- Cheat round {r['round']}: {r['result']}"
                     + (f" - {r.get('trick')}" if r.get("trick") else ""))
    rej = {k: v for k, v in audits.items() if v.get("status") == "rejected"}
    if rej:
        L += ["", "## Rejected candidates (failure cases)", ""]
        L += [f"- `{k}`: {v.get('reason')}" for k, v in rej.items()]
    text = "\n".join(L) + "\n"
    (ev / "REPORT.md").write_text(text)
    return text
