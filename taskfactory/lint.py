"""Deterministic requirement-clarity checks (0-100).

Runs on the draft ticket (before) and on the frozen instruction (after) so the
report shows a measurable before/after improvement. The LLM linter does the
rewriting; these rules decide whether the result is acceptable.
"""
from __future__ import annotations

import re

VAGUE = ["etc", "appropriate", "appropriately", "properly", "as needed", "and so on",
         "user-friendly", "reasonable", "if possible", "somehow", "various", "nice",
         "handle gracefully", "should work", "TBD", "some kind of"]

CHECKS = [
    ("interface section with code", 20,
     lambda t: bool(re.search(r"##\s*Interface.*?```", t, re.S | re.I))),
    ("numbered requirements (>=3)", 20,
     lambda t: len(set(re.findall(r"\bR(\d+)\b", t))) >= 3),
    ("exact error messages / exception types", 15,
     lambda t: bool(re.search(r"(Error|Exception|exit code)", t)) and bool(
         re.search(r"[\"'`][^\"'`]{6,}[\"'`]", t))),
    ("examples with code", 15,
     lambda t: bool(re.search(r"##\s*Examples?.*?```", t, re.S | re.I))),
    ("out-of-scope section", 10, lambda t: bool(re.search(r"out of scope", t, re.I))),
    ("defaults stated", 10, lambda t: "default" in t.lower()),
    ("no vague wording", 10,
     lambda t: not any(re.search(rf"\b{re.escape(w)}\b", t, re.I) for w in VAGUE)),
]


def score(text: str) -> tuple[int, list[str]]:
    total, issues = 0, []
    for name, pts, fn in CHECKS:
        if fn(text):
            total += pts
        else:
            issues.append(name)
    vague = [w for w in VAGUE if re.search(rf"\b{re.escape(w)}\b", text, re.I)]
    if vague:
        issues.append("vague words: " + ", ".join(vague))
    return total, issues


def requirement_ids(text: str) -> list[str]:
    return sorted(set(re.findall(r"\bR(\d+)\b", text)), key=int)
