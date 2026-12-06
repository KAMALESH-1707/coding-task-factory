"""Multi-model role isolation and the blind-tester guard (no network)."""
import glob
import inspect
import json
import sys
import types
from pathlib import Path

import pytest

from taskfactory import prompts
from taskfactory.llm import (LLM, IsolationError, model_family, solution_fingerprints)

ROOT = Path(__file__).resolve().parent.parent
MODEL_VARS = ("TF_MODEL", "PROPOSER_MODEL", "CODER_MODEL", "TESTER_MODEL", "CHEATER_MODEL",
              "SUPERVISOR_MODEL", "JUDGE_MODEL", "TF_STRICT_ISOLATION",
              *(f"TF_MODEL_{r.upper()}" for r in ("proposer", "specwriter", "linter", "planner",
                                                  "solver", "tester", "cheater", "judge",
                                                  "supervisor", "profiler")))

SOLUTION = """\
diff --git a/src/pkg/core.py b/src/pkg/core.py
--- a/src/pkg/core.py
+++ b/src/pkg/core.py
@@ -1,2 +1,5 @@
 def parse(value):
-    return value
+    if value.endswith("ms"):
+        return int(value[:-2]) / 1000  # reference-solution detail
+    return float(value.rstrip("s"))
"""
BASE = "def parse(value):\n    return value\n"
TICKET = "Make parse() accept durations such as '250ms' and '2s', returning seconds."


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for v in MODEL_VARS:
        monkeypatch.delenv(v, raising=False)


@pytest.fixture
def fake_litellm(monkeypatch):
    calls = []

    def completion(model, messages, **kw):
        calls.append({"model": model, "messages": messages})
        msg = types.SimpleNamespace(content="```python\ndef test_ms():\n    assert True\n```")
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)],
                                     usage=types.SimpleNamespace(prompt_tokens=1,
                                                                 completion_tokens=1))

    mod = types.SimpleNamespace(completion=completion, completion_cost=lambda **k: 0.0)
    monkeypatch.setitem(sys.modules, "litellm", mod)
    return calls


def test_role_groups_resolve_models(monkeypatch):
    monkeypatch.setenv("PROPOSER_MODEL", "openai/gpt-5")
    monkeypatch.setenv("CODER_MODEL", "anthropic/claude-opus-5-5")
    monkeypatch.setenv("TESTER_MODEL", "gemini/gemini-3-pro")
    monkeypatch.setenv("CHEATER_MODEL", "deepseek/deepseek-r2")
    m = LLM.model_for
    assert m("proposer") == m("specwriter") == "openai/gpt-5"
    assert m("planner") == m("solver") == "anthropic/claude-opus-5-5"
    assert m("tester") == "gemini/gemini-3-pro"
    assert m("cheater") == "deepseek/deepseek-r2"
    monkeypatch.setenv("TF_MODEL_TESTER", "mistral/codestral")       # per-role override wins
    assert m("tester") == "mistral/codestral"


def test_model_family_detection():
    assert model_family("anthropic/claude-opus-5-5") == "anthropic"
    assert model_family("claude-sonnet-5-5") == "anthropic"
    assert model_family("gpt-5") == "openai"
    assert model_family("gemini/gemini-3-pro") == "google"


def test_strict_isolation_rejects_shared_family(tmp_path, monkeypatch):
    llm = LLM(tmp_path, tmp_path / "p", provider="litellm")
    monkeypatch.setenv("CODER_MODEL", "anthropic/claude-opus-5-5")
    monkeypatch.setenv("TESTER_MODEL", "anthropic/claude-haiku-5-5")
    monkeypatch.setenv("CHEATER_MODEL", "openai/gpt-5")
    with pytest.raises(IsolationError, match="tester"):
        llm.check_isolation(strict=True)
    monkeypatch.setenv("TESTER_MODEL", "gemini/gemini-3-pro")
    assert llm.check_isolation(strict=True) == []


def test_blind_tester_uses_its_own_model_and_never_sees_the_solution(tmp_path, monkeypatch,
                                                                     fake_litellm):
    monkeypatch.setenv("CODER_MODEL", "anthropic/claude-opus-5-5")
    monkeypatch.setenv("TESTER_MODEL", "gemini/gemini-3-pro")
    monkeypatch.setenv("CHEATER_MODEL", "openai/gpt-5")
    monkeypatch.setenv("TF_STRICT_ISOLATION", "1")
    llm = LLM(tmp_path / "cache", tmp_path / "pending", provider="litellm")

    # The tester prompt builder has no parameter that could carry a solution.
    params = set(inspect.signature(prompts.tests).parameters)
    assert not params & {"solution", "patch", "solution_patch", "reference", "diff"}

    secrets = solution_fingerprints(SOLUTION, BASE + TICKET)
    assert secrets and all(s not in BASE for s in secrets)
    llm.forbid("tester", secrets)

    llm.ask("tester", prompts.SYSTEMS["tester"],
            prompts.tests(TICKET, BASE, "def test_x(): pass", "tests/test_tf.py"))
    assert len(fake_litellm) == 1
    sent = fake_litellm[0]
    assert sent["model"] == "gemini/gemini-3-pro"
    assert sent["model"] != llm.model_for("solver")
    payload = "\n".join(m["content"] for m in sent["messages"])
    assert not any(s in payload for s in secrets)
    assert "reference-solution detail" not in payload

    # A prompt that leaks the solution is refused before any model is called.
    with pytest.raises(IsolationError, match="forbidden"):
        llm.ask("tester", prompts.SYSTEMS["tester"], TICKET + "\n" + SOLUTION)
    assert len(fake_litellm) == 1
    # Other roles (e.g. the solver) may of course see the solution.
    llm.ask("solver", "sys", SOLUTION)
    assert fake_litellm[-1]["model"] == "anthropic/claude-opus-5-5"


def test_cache_key_includes_model_with_legacy_fallback(tmp_path, monkeypatch, fake_litellm):
    assert LLM.key("tester", "s", "p", "gpt-5") != LLM.key("tester", "s", "p", "gemini-3")
    legacy = tmp_path / f"{LLM.key('tester', 's', 'p')}.json"
    legacy.write_text(json.dumps({"role": "tester", "model": "claude-opus-5-5",
                                  "response": "recorded"}))
    # offline replay: legacy single-model records are still served
    replay = LLM(tmp_path, tmp_path / "p", provider="replay")
    assert replay.ask("tester", "s", "p") == "recorded"
    assert replay.stats["legacy_hits"] == 1
    # live mode with a *different* tester model must not reuse the old answer
    monkeypatch.setenv("TESTER_MODEL", "gemini/gemini-3-pro")
    live = LLM(tmp_path, tmp_path / "p", provider="litellm")
    assert live.ask("tester", "s", "p") != "recorded"
    assert fake_litellm[-1]["model"] == "gemini/gemini-3-pro"
    new = tmp_path / f"{LLM.key('tester', 's', 'p', 'gemini/gemini-3-pro')}.json"
    assert json.loads(new.read_text())["model"] == "gemini/gemini-3-pro"


def test_recorded_click_cache_replays_offline(tmp_path):
    llm = LLM(ROOT / "cache" / "llm", tmp_path, provider="replay")
    records = [json.loads(Path(f).read_text()) for f in glob.glob(str(ROOT / "cache/llm/*.json"))]
    assert len(records) >= 50
    for r in records:
        assert llm.ask(r["role"], r["system"], r["prompt"]) == r["response"]


def test_recorded_tester_prompts_never_contained_the_solution():
    ev = json.loads((ROOT / "evidence" / "blind_guard.json").read_text())
    fragments = [f for fs in ev["fragments"].values() for f in fs]
    assert len(fragments) > 50
    testers = [json.loads(Path(f).read_text()) for f in glob.glob(str(ROOT / "cache/llm/*.json"))]
    testers = [t for t in testers if t["role"] == "tester"]
    assert testers
    for t in testers:
        payload = t["system"] + "\n" + t["prompt"]
        assert not [f for f in fragments if f in payload]
