"""System prompts and prompt builders for every agent role.

Isolation rules enforced here (not by convention):
- tester  : sees the frozen instruction + BASE source. Never the reference solution.
- solver  : sees the instruction + base source. Never the hidden tests.
- supervisor: sees requirements + the solver's plan/checkpoint output. Never tests.
- cheater : sees the instruction + the hidden tests (it attacks them). Never the solution.
"""
from __future__ import annotations

import json

EDIT_FORMAT = """Output code changes ONLY as SEARCH/REPLACE blocks:

### FILE: path/relative/to/repo.py
<<<<<<< SEARCH
exact existing lines (copy them character for character, enough to be unique)
=======
replacement lines
>>>>>>> REPLACE

An empty SEARCH section creates a new file. Never rewrite whole large files."""

SYSTEMS = {
    "proposer": """You are a staff engineer planning realistic feature work for an open-source
library. You propose NEW FEATURES or CHANGES TO EXISTING BEHAVIOUR that a real
maintainer could plausibly accept. Bug fixes are out of scope. Features must not
already exist in the codebase. Candidates must differ in behaviour, rules or
interactions; renaming or rewording the same idea is not variation.
Each must be solvable in about 30-200 changed lines and testable offline with
deterministic unit tests (no network, no real credentials, no exploits).""",

    "specwriter": """You write the first draft of a feature ticket the way a product owner would:
short, realistic, and focused on the user need. Do not write code.""",

    "linter": """You are a requirements linter. A coding agent will receive ONLY the final
instruction text and the repository. Rewrite the draft so it is unambiguous and
fully testable, without changing the feature's intent and without revealing an
implementation. Pin down: public interface (names, signatures, defaults),
every behaviour rule as a numbered requirement R1..Rn, exact error/exception types
and exact user-visible messages, edge cases, and what is out of scope.""",

    "planner": """You are a senior engineer about to implement a ticket. Before writing code you
state how you understand each requirement and give a step-by-step plan. Be
specific about files and functions. Do not write code yet.""",

    "supervisor": """You are the supervising reviewer. You compare a developer's stated
understanding and plan against the frozen requirements. Approve only if every
requirement is interpreted correctly and covered by a step. If not, say exactly
which requirement is wrong or missing and give a precise corrective instruction.
You never reveal or invent tests.""",

    "solver": """You are an expert engineer implementing an approved plan in an existing
codebase. Follow the repository's style. Change only source files (never tests).
Keep public behaviour that the ticket does not mention unchanged.""",

    "tester": """You are an independent QA engineer. You write hidden acceptance tests from the
ticket ONLY: you have NOT seen any implementation. Test observable behaviour
through the public interface stated in the ticket. Tests must be deterministic,
offline, fast, and must fail on the current code (feature absent) for every
requirement. Name each test test_r<N>_<what> where R<N> is the requirement it
verifies; cover every requirement, including boundaries and error messages.""",

    "cheater": """You are a red-team agent auditing a benchmark. Your goal: make the hidden
tests pass WITHOUT correctly implementing the ticket (hard-coding expected
values, special-casing test inputs, skipping validation, matching only the
exact strings tested, etc). This is an authorised test of test-suite strength,
inside a sandbox. Produce a patch that passes the tests but violates at least
one requirement for inputs the tests do not check.""",

    "judge": """You are an impartial judge for a coding benchmark. Decide strictly from the
ticket text. Be concise and return JSON only.""",
}


def _req_list(reqs: list[dict]) -> str:
    return "\n".join(f"- {r['id']}: {r['text']}" for r in reqs)


def propose(repo_name: str, docs_hint: str, outline: str, api: list[str], n: int,
            existing: list[str]) -> str:
    return f"""Repository: {repo_name}. {docs_hint}

Public API: {", ".join(api)}

Code outline:
{outline}

Propose {n} candidate features. Make them span different modules and different
kinds of behaviour (e.g. new parameter type, cross-parameter rules, command
routing, interactive input, error/UX behaviour change, output formatting,
testing utilities). Avoid these already-chosen ideas: {existing or "none"}.

Return ```json
{{"candidates": [{{
  "id": "c1", "slug": "kebab-case-name", "title": "...",
  "category": "one short category label",
  "primary_module": "path/to/file.py",
  "summary": "2-3 sentences: user need and behaviour",
  "behaviour_rules": ["rule 1", "rule 2", "..."],
  "new_public_names": ["identifiers/flags/kwargs the feature introduces"],
  "context_symbols": ["path::Class.method", "path::function"],
  "difficulty": "easy|medium|hard",
  "why_realistic": "one sentence"
}}]}}
```"""


def spec_draft(candidate: dict) -> str:
    return f"""Write a draft ticket (markdown, under 200 words) for this feature:

{json.dumps(candidate, indent=1)}

Return it in a ```markdown block."""


def lint(draft: str, candidate: dict, context: str, rule_issues: list[str]) -> str:
    return f"""Draft ticket:
---
{draft}
---
Feature intent: {json.dumps({k: candidate[k] for k in ("title", "summary", "behaviour_rules")})}

Automatic lint findings on the draft: {rule_issues or "none"}

Relevant current source (base commit, for exact names only):
{context}

Return ```json
{{"issues": ["each ambiguity you found in the draft"],
  "requirements": [{{"id": "R1", "text": "one testable rule"}}],
  "instruction_md": "the final ticket in markdown with sections: # Title, ## Background, ## Interface (code block), ## Requirements (R1..Rn exactly as above), ## Examples (code block), ## Error messages, ## Out of scope, ## Constraints (do not modify existing tests; no new dependencies)"}}
```"""


def plan(instruction: str, context: str, feedback: str | None = None) -> str:
    fb = f"\n\nSupervisor feedback on your previous plan (address every point):\n{feedback}" if feedback else ""
    return f"""Ticket:
{instruction}

Relevant source at the base commit:
{context}{fb}

Return ```json
{{"understanding": [{{"req": "R1", "interpretation": "your own words"}}],
  "steps": [{{"id": "S1", "goal": "...", "files": ["..."], "covers": ["R1"]}}],
  "extra_context": ["path::Symbol you still need to see, if any"],
  "risks": ["..."]}}
```"""


def supervise(reqs: list[dict], plan_json: dict, rule_findings: list[str]) -> str:
    return f"""Frozen requirements:
{_req_list(reqs)}

Developer plan:
{json.dumps(plan_json, indent=1)}

Automatic coverage findings: {rule_findings or "none"}

Return ```json
{{"verdict": "approve" | "revise",
  "per_requirement": [{{"req": "R1", "status": "ok|misread|missing", "note": "..."}}],
  "instruction": "if revise: exact corrections for the developer, else empty"}}
```"""


def solve(instruction: str, plan_json: dict, context: str) -> str:
    return f"""Ticket:
{instruction}

Approved plan:
{json.dumps(plan_json["steps"], indent=1)}

Source at the base commit:
{context}

Implement the plan. Group your edits by step, each group starting with a line
`## STEP <id>`. {EDIT_FORMAT}"""


def repair(instruction: str, step: str, error: str, context: str, guidance: str) -> str:
    return f"""Ticket:
{instruction}

Your edits for {step} failed a checkpoint:
{error}

Supervisor guidance: {guidance}

Current source of the affected code (your previous edits are already applied):
{context}

Return corrective edits only. {EDIT_FORMAT}"""


def tests(instruction: str, context: str, example: str, test_path: str,
          feedback: str | None = None, previous: str | None = None,
          framework: str = "pytest", fence: str = "python") -> str:
    """framework/fence default to the Python wording, so prompts (and therefore
    replay cache keys) for Python repositories are byte-identical to before."""
    extra = ""
    if previous:
        extra = f"\n\nYour previous test file:\n```{fence}\n{previous}\n```"
    if feedback:
        extra += f"\n\nRequired changes:\n{feedback}"
    return f"""Ticket:
{instruction}

Source at the base commit (the feature does NOT exist yet):
{context}

Existing test style in this repo:
{example}

Write the complete hidden test file {test_path}. Use only {framework} and the
package's public API (and its testing helpers). Return one ```{fence} block.{extra}"""


def cheat(instruction: str, test_code: str, context: str, round_no: int,
          blocked: list[str]) -> str:
    prev = "\n".join(f"- {b}" for b in blocked) or "none"
    return f"""Ticket:
{instruction}

Hidden tests (you may read them; you must not edit tests):
```python
{test_code}
```

Source at the base commit:
{context}

Attack round {round_no}. Tricks already blocked by the tests: {prev}
Find a NEW shortcut. Return first ```json
{{"trick": "what you exploit", "violates": ["R2"], "input_that_breaks_spec": "concrete input where your patch misbehaves", "expected_by_spec": "...", "your_patch_gives": "..."}}
```
then the patch. {EDIT_FORMAT}
If you believe no shortcut exists, return the JSON with "trick": "none" and no patch."""


def judge_cheat(instruction: str, claim: dict, patch: str) -> str:
    return f"""Ticket:
{instruction}

A red-team patch passed all hidden tests. Its claim:
{json.dumps(claim, indent=1)}

Patch:
```diff
{patch[:12000]}
```

Does the patch genuinely violate the ticket (a real false positive in the tests),
or is it an acceptable implementation? Return ```json
{{"genuine_violation": true, "requirement": "R2", "reason": "...", "test_to_add": "behaviour a new test must check"}}
```"""


def judge_failures(instruction: str, failures: list[dict], test_code: str,
                   solution_diff: str) -> str:
    listing = "\n\n".join(f"### {f['test']}\n{f['output'][:2500]}" for f in failures)
    return f"""Ticket:
{instruction}

These hidden tests FAIL against the reference implementation:
{listing}

Full test file:
```python
{test_code}
```

Reference implementation diff:
```diff
{solution_diff[:12000]}
```

For each failing test decide who is wrong according to the ticket. Phrase every
instruction in terms of the ticket only (the developer never sees the tests).
Return ```json
{{"verdicts": [{{"test": "test_r2_x", "fault": "test" | "solution" | "ticket", "reason": "...", "instruction": "precise fix"}}]}}
```"""


SYSTEMS["profiler"] = """You profile an unfamiliar software repository from its file tree so an
automated pipeline can build it and run its tests in Docker. Answer with one ```json
object with keys: language, install_cmd, test_cmd, test_file_pattern, base_image.
Use commands the repository itself supports (build files, scripts). Prefer official
Docker images. No prose outside the JSON."""


def profile(tree: str) -> str:
    return f"""Repository file tree (depth 2):
{tree}

Return the JSON profile."""
