"""Unit tests for the factory's own deterministic gates (no model, no network).

Each test feeds a deliberately bad input and checks that the gate refuses it,
which is the evidence that the gates are not decorative.
"""
import json
from pathlib import Path

import pytest

from taskfactory import checks, lint, mutation
from taskfactory.assets.grade import grade
from taskfactory.edits import EditError, apply_edits, parse_edits
from taskfactory.llm import extract_json

ROOT = Path(__file__).resolve().parent.parent


# ---------- reward rule (identical code runs inside the Harbor verifier)
def test_grade_regression_failure_forces_zero():
    r = {"t::new": "passed", "t::old": "failed"}
    assert grade(r, ["t::new"], ["t::old"])["reward"] == 0.0


def test_grade_partial_feature_share():
    r = {"a": "passed", "b": "failed", "c": "passed", "old": "passed"}
    assert grade(r, ["a", "b", "c"], ["old"])["reward"] == round(2 / 3, 4)


def test_grade_missing_result_counts_as_not_passed():
    assert grade({}, ["a"], [])["reward"] == 0.0


# ---------- requirement linter
def test_lint_vague_ticket_scores_low():
    score, issues = lint.score("Add discount codes. Handle errors appropriately, etc.")
    assert score < 30
    assert any("vague" in i for i in issues)


def test_lint_complete_ticket_scores_high():
    text = (ROOT / "tasks" / "click-duration-param-type" / "instruction.md").read_text()
    assert lint.score(text)[0] == 100


# ---------- edit engine refuses ambiguous / forbidden edits
def test_edit_ambiguous_anchor_rejected(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "m.py").write_text("x = 1\nx = 1\n")
    edits = parse_edits("### FILE: src/m.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE")
    with pytest.raises(EditError, match="matched 2 times"):
        apply_edits(tmp_path, edits, ["src/"])


def test_edit_to_tests_forbidden(tmp_path):
    edits = parse_edits("### FILE: tests/test_x.py\n<<<<<<< SEARCH\n=======\nassert True\n>>>>>>> REPLACE")
    with pytest.raises(EditError):
        apply_edits(tmp_path, edits, ["src/"], ["tests/"])


def test_edit_path_escape_rejected(tmp_path):
    edits = parse_edits("### FILE: src/../../etc/x\n<<<<<<< SEARCH\n=======\nx\n>>>>>>> REPLACE")
    with pytest.raises(EditError, match="illegal path"):
        apply_edits(tmp_path, edits, ["src/"])


# ---------- variation gate
def _cand(slug, cat, mod, names, text):
    return {"slug": slug, "category": cat, "primary_module": mod, "new_public_names": names,
            "title": text, "summary": text, "behaviour_rules": []}


def test_variation_rejects_same_category_and_rewording():
    a = _cand("sale-banner", "ui banner", "app/ui.py", ["Banner"], "Show a Black Friday sale banner")
    b = _cand("xmas-banner", "ui banner", "app/ui.py", ["XmasBanner"], "Show a Christmas sale banner")
    c = _cand("vouchers", "pricing rules", "app/cart.py", ["Voucher"], "Apply voucher discounts to the cart")
    chosen, rejected = checks.select_diverse([a, b, c], 3, 0.55)
    assert [x["slug"] for x in chosen] == ["sale-banner", "vouchers"]
    assert rejected and rejected[0]["slug"] == "xmas-banner"


# ---------- model reply parsing
def test_extract_json_with_code_fences_inside_strings():
    reply = 'Here:\n```json\n{"instruction_md": "## Interface\\n```python\\nx\\n```"}\n```'
    assert extract_json(reply)["instruction_md"].startswith("## Interface")


# ---------- mutation engine
PATCH = """diff --git a/src/m.py b/src/m.py
--- a/src/m.py
+++ b/src/m.py
@@ -1,2 +1,6 @@
 def f(x):
-    return x
+    \"\"\"Return x or a default.\"\"\"
+    if x >= 10 and x != 99:
+        return True
+    return x
"""


def test_mutants_skip_docstrings_and_cover_operators():
    files = {"src/m.py": 'def f(x):\n    """Return x or a default."""\n    if x >= 10 and x != 99:\n'
                         '        return True\n    return x\n'}
    muts = mutation.generate(PATCH, 12, files)
    descs = [m.description for m, _ in muts]
    assert any(m.kind == "hunk-reversal" for m, _ in muts)
    assert all("@ src/m.py:2" not in d for d in descs)          # docstring line untouched
    assert any(">= -> >" in d for d in descs)


def test_runtime_signature_ignores_docstrings_and_overloads():
    base = 'def g(x):\n    """doc"""\n    return x\n'
    doc_changed = 'def g(x):\n    """other doc"""\n    return x\n'
    with_overload = 'import typing as t\n@t.overload\ndef g(x: int) -> int: ...\n' + base
    behaviour_changed = 'def g(x):\n    """doc"""\n    return x + 1\n'
    sig = mutation.runtime_signature
    assert sig(base) == sig(doc_changed)
    assert sig("import typing as t\n" + base) == sig(with_overload)
    assert sig(base) != sig(behaviour_changed)


# ---------- generated packages are complete Harbor tasks
@pytest.mark.parametrize("task", sorted(p.name for p in (ROOT / "tasks").iterdir() if p.is_dir()))
def test_task_package_layout(task):
    import tomllib
    t = ROOT / "tasks" / task
    for rel in ("instruction.md", "task.toml", "environment/Dockerfile", "solution/solve.sh",
                "solution/solution.patch", "tests/test.sh", "tests/fail_to_pass.json",
                "tests/pass_to_pass.json", "tests/grade.py", "tests/tf_report_plugin.py"):
        assert (t / rel).exists(), rel
    meta = tomllib.loads((t / "task.toml").read_text())
    assert len(meta["base_commit"]) == 40 and meta["metadata"]["base_commit"] == meta["base_commit"]
    assert meta["base_commit"] in (t / "environment" / "Dockerfile").read_text()
    f2p = json.loads((t / "tests" / "fail_to_pass.json").read_text())
    p2p = json.loads((t / "tests" / "pass_to_pass.json").read_text())
    assert f2p and len(p2p) >= 2434 and not set(f2p) & set(p2p)
    patch = (t / "solution" / "solution.patch").read_text()
    touched = [l[6:] for l in patch.splitlines() if l.startswith("+++ b/")]
    assert touched and all(p.startswith("src/") for p in touched)   # solution never edits tests
