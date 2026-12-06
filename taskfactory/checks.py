"""Novelty and variation gates.

upstream_check : the feature must not already exist at the base commit or on
                 the upstream branch (identifiers + commit messages).
variation      : accepted tasks must differ in behaviour (category, module,
                 introduced names) and in text (token similarity).
"""
from __future__ import annotations

import re

from . import gitops

STOP = set("""a an the and or of to in on for with without by is are be it its this that
when if else then as at from into not no must should can will value values option
options command commands user users new add adds support supports""".split())


def tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z_][a-z0-9_]{2,}", text.lower()) if w not in STOP}


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / max(1, len(ta | tb))


def upstream_check(repo, base_commit: str, upstream: str, names: list[str],
                   paths: list[str]) -> dict:
    hits = {}
    for name in names:
        n = name.strip().lstrip("-")
        if len(n) < 4:
            continue
        for ref in (base_commit, f"origin/{upstream}"):
            found = gitops.grep_ref(repo, ref, n, paths)
            # whole-identifier matches only
            found = [l for l in found if re.search(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])", l)]
            if found:
                hits.setdefault(n, []).append({"ref": ref[:12], "matches": found[:3]})
        commits = gitops.log_grep(repo, f"{base_commit}..origin/{upstream}", n)
        if commits:
            hits.setdefault(n, []).append({"ref": "commit-log", "matches": commits[:3]})
    return {"novel": not hits, "hits": hits}


def cand_text(c: dict) -> str:
    return " ".join([c.get("title", ""), c.get("summary", ""),
                     " ".join(c.get("behaviour_rules", []))])


def select_diverse(cands: list[dict], k: int, threshold: float) -> tuple[list[dict], list[dict]]:
    """Greedy: keep a candidate only if it adds a new category AND a new primary
    module (relaxed to category-only if needed) and is textually dissimilar."""
    chosen, rejected = [], []
    for relax in (False, True):
        for c in cands:
            if c in chosen or len(chosen) >= k or c.get("_rejected_hard"):
                continue
            reasons = []
            for o in chosen:
                if o["category"].lower() == c["category"].lower():
                    reasons.append(f"same category as {o['slug']}")
                if not relax and o["primary_module"] == c["primary_module"]:
                    reasons.append(f"same module as {o['slug']}")
                sim = similarity(cand_text(o), cand_text(c))
                if sim > threshold:
                    reasons.append(f"text similarity {sim:.2f} with {o['slug']}")
                if set(map(str.lower, o.get("new_public_names", []))) & set(
                        map(str.lower, c.get("new_public_names", []))):
                    reasons.append(f"shares public names with {o['slug']}")
            if reasons:
                if relax:
                    rejected.append({"slug": c["slug"], "reasons": reasons})
            else:
                chosen.append(c)
    return chosen, rejected


def pairwise_matrix(items: list[tuple[str, str]]) -> list[dict]:
    out = []
    for i, (a, ta) in enumerate(items):
        for b, tb in items[i + 1:]:
            out.append({"a": a, "b": b, "similarity": round(similarity(ta, tb), 3)})
    return out
