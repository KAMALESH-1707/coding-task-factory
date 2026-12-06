"""Model access with record/replay.

Every call is keyed by sha256(role, model, system, prompt) and stored in
cache/llm/. Records made before model-aware keys (sha256(role, system, prompt))
are still found as a fallback, so older recordings keep replaying.
- provider "litellm": live call to any model LiteLLM supports (Claude, GPT,
  Gemini, Ollama, ...). Model per role, see ROLE_GROUPS / model_for().
- provider "replay": cache only, no network. Makes a run fully repeatable.
- provider "session": on a cache miss, writes the prompt to cache/pending/ and
  stops; a human or external agent writes the answer. Used for offline runs.
Cached responses are always reused unless --refresh is given, so a recorded
run replays byte-for-byte.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

DEFAULT_MODEL = "anthropic/claude-sonnet-5-5"

ROLES = ("proposer", "specwriter", "linter", "planner", "supervisor", "solver",
         "tester", "cheater", "judge", "profiler")


# Role -> model-group env var. Resolution order for a role:
#   TF_MODEL_<ROLE>  >  <GROUP>_MODEL  >  TF_MODEL  >  DEFAULT_MODEL
ROLE_GROUPS = {
    "proposer": "PROPOSER", "specwriter": "PROPOSER", "linter": "PROPOSER",
    "profiler": "PROPOSER",
    "planner": "CODER", "solver": "CODER",
    "tester": "TESTER",
    "cheater": "CHEATER",
    "supervisor": "SUPERVISOR",
    "judge": "JUDGE",
}
# Roles that must not share a model family when isolation is enforced.
ISOLATED_PAIRS = [("tester", "solver"), ("cheater", "solver")]
FAMILIES = {"anthropic": "anthropic", "claude": "anthropic", "openai": "openai",
            "gpt": "openai", "o1": "openai", "o3": "openai", "o4": "openai",
            "azure": "openai", "gemini": "google", "vertex_ai": "google",
            "google": "google", "mistral": "mistral", "codestral": "mistral",
            "deepseek": "deepseek", "groq": "groq", "ollama": "local",
            "qwen": "qwen", "llama": "meta", "meta": "meta", "xai": "xai",
            "grok": "xai", "bedrock": "bedrock", "cohere": "cohere"}


def model_family(model: str) -> str:
    """'anthropic/claude-x' -> anthropic, 'gpt-5' -> openai, 'gemini/..' -> google."""
    m = model.lower()
    head = m.split("/", 1)[0] if "/" in m else m.split("-", 1)[0]
    if head in FAMILIES:
        return FAMILIES[head]
    for k, v in FAMILIES.items():
        if k in m:
            return v
    return head


class IsolationError(RuntimeError):
    """Raised when role isolation is violated (shared model family or leaked context)."""


class PendingLLM(Exception):
    """Raised when the session provider needs an answer that is not cached yet."""

    def __init__(self, key: str, role: str):
        super().__init__(f"awaiting {role} response {key[:12]}")
        self.key, self.role = key, role


class LLM:
    def __init__(self, cache_dir: Path, pending_dir: Path, provider: str = "litellm",
                 refresh: bool = False, temperature: float = 0.0, events=None):
        self.cache_dir, self.pending_dir = cache_dir, pending_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.provider, self.refresh, self.temperature = provider, refresh, temperature
        self.events = events
        self.stats = {"calls": 0, "cache_hits": 0, "legacy_hits": 0, "prompt_tokens": 0,
                      "completion_tokens": 0, "cost_usd": 0.0}
        self.forbidden: dict[str, list[str]] = {}   # role -> text that must not reach it
        self.calls: list[dict] = []                   # (role, model, key) audit trail

    # -------------------------------------------------------- model per role
    @staticmethod
    def model_for(role: str, env=None) -> str:
        env = os.environ if env is None else env
        group = ROLE_GROUPS.get(role, role.upper())
        return (env.get(f"TF_MODEL_{role.upper()}") or env.get(f"{group}_MODEL")
                or env.get("TF_MODEL") or DEFAULT_MODEL)

    def role_models(self) -> dict[str, str]:
        return {r: self.model_for(r) for r in ROLES}

    def check_isolation(self, strict: bool | None = None) -> list[str]:
        """Return isolation problems; raise if strict (TF_STRICT_ISOLATION=1)."""
        if strict is None:
            strict = os.environ.get("TF_STRICT_ISOLATION", "") not in ("", "0", "false")
        problems = []
        for a, b in ISOLATED_PAIRS:
            ma, mb = self.model_for(a), self.model_for(b)
            if model_family(ma) == model_family(mb):
                problems.append(f"{a} ({ma}) and {b} ({mb}) share model family "
                                f"'{model_family(ma)}'")
        if strict and problems:
            raise IsolationError("; ".join(problems))
        return problems

    # -------------------------------------------------------- blind guard
    def forbid(self, role: str, fragments) -> None:
        """Register text fragments (e.g. reference-solution lines) that must never
        appear in a prompt sent to `role`. Checked on every call, cached or live."""
        self.forbidden.setdefault(role, []).extend(f for f in fragments if f)

    def clear_forbidden(self, role: str | None = None) -> None:
        if role is None:
            self.forbidden.clear()
        else:
            self.forbidden.pop(role, None)

    def _guard(self, role: str, system: str, prompt: str) -> None:
        payload = system + "\n" + prompt
        leaked = [f for f in self.forbidden.get(role, []) if f in payload]
        if leaked:
            raise IsolationError(f"{role} prompt contains {len(leaked)} forbidden "
                                 f"reference-solution fragment(s), e.g. {leaked[0][:60]!r}")

    # -------------------------------------------------------- cache keys
    @staticmethod
    def key(role: str, system: str, prompt: str, model: str | None = None) -> str:
        """Model-aware key when `model` is given; legacy key otherwise."""
        h = hashlib.sha256()
        parts = (role, system, prompt) if model is None else ("v2", role, model, system, prompt)
        for part in parts:
            h.update(part.encode())
            h.update(b"\x00")
        return h.hexdigest()

    def _lookup(self, role, model, system, prompt):
        """Return (key, path, record|None). Model-aware first, then legacy fallback."""
        k = self.key(role, system, prompt, model)
        path = self.cache_dir / f"{k}.json"
        if path.exists():
            return k, path, json.loads(path.read_text())
        legacy = self.cache_dir / f"{self.key(role, system, prompt)}.json"
        if legacy.exists():
            rec = json.loads(legacy.read_text())
            # Offline replay accepts any recorded model; live mode only reuses a
            # legacy record made by the model now configured for this role.
            if self.provider == "replay" or rec.get("model") in (model, model.split("/")[-1]) \
                    or not self._model_configured(role):
                self.stats["legacy_hits"] += 1
                return k, path, rec
        return k, path, None

    @staticmethod
    def _model_configured(role: str) -> bool:
        group = ROLE_GROUPS.get(role, role.upper())
        return any(os.environ.get(v) for v in (f"TF_MODEL_{role.upper()}", f"{group}_MODEL",
                                               "TF_MODEL"))

    def ask(self, role: str, system: str, prompt: str, task: str = "-") -> str:
        self._guard(role, system, prompt)
        model = self.model_for(role)
        k, path, rec = self._lookup(role, model, system, prompt)
        self.stats["calls"] += 1
        self.calls.append({"role": role, "model": model, "key": k[:12], "task": task})
        if rec is not None and not self.refresh:
            self.stats["cache_hits"] += 1
            return rec["response"]
        if self.provider == "replay":
            raise RuntimeError(f"replay mode: no cached response for {role} ({k[:12]})")
        if self.provider == "session":
            return self._session(k, role, system, prompt, task)
        return self._live(k, path, role, system, prompt, task)

    # -- providers --------------------------------------------------------
    def _live(self, k, path, role, system, prompt, task) -> str:
        import litellm  # imported lazily: replay runs need no API client

        model = self.model_for(role)
        self.check_isolation()
        t0 = time.time()
        for attempt in range(4):
            try:
                resp = litellm.completion(
                    model=model, temperature=self.temperature, max_tokens=16000,
                    messages=[{"role": "system", "content": system},
                              {"role": "user", "content": prompt}])
                break
            except Exception:  # rate limits / transient errors
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt * 5)
        text = resp.choices[0].message.content or ""
        usage = getattr(resp, "usage", None)
        pt = getattr(usage, "prompt_tokens", 0) or 0
        ct = getattr(usage, "completion_tokens", 0) or 0
        try:
            cost = litellm.completion_cost(completion_response=resp)
        except Exception:
            cost = 0.0
        self.stats["prompt_tokens"] += pt
        self.stats["completion_tokens"] += ct
        self.stats["cost_usd"] += cost or 0.0
        self._store(path, role, model, system, prompt, text,
                    {"prompt_tokens": pt, "completion_tokens": ct,
                     "seconds": round(time.time() - t0, 1)})
        return text

    def _session(self, k, role, system, prompt, task) -> str:
        self.pending_dir.mkdir(parents=True, exist_ok=True)
        answer = self.pending_dir / f"{k}.answer.md"
        if answer.exists():
            text = answer.read_text()
            self._store(self.cache_dir / f"{k}.json", role,
                        os.environ.get("TF_SESSION_MODEL", self.model_for(role)), system,
                        prompt, text, {})
            answer.unlink()
            (self.pending_dir / f"{k}.prompt.md").unlink(missing_ok=True)
            return text
        (self.pending_dir / f"{k}.prompt.md").write_text(
            f"<!-- role: {role} | task: {task} -->\n# SYSTEM\n{system}\n\n# PROMPT\n{prompt}\n")
        raise PendingLLM(k, role)

    def _store(self, path, role, model, system, prompt, text, usage):
        path.write_text(json.dumps({
            "role": role, "model": model, "system": system, "prompt": prompt,
            "response": text, "usage": usage, "recorded_at": time.strftime(
                "%Y-%m-%dT%H:%M:%S%z")}, indent=1))


# ---------------------------------------------------------------- parsing
def extract_json(text: str):
    """Decode the JSON value after the first ```json fence (or the first {/[).

    Uses raw_decode so code fences *inside* JSON strings (e.g. a markdown
    instruction) do not truncate the value.
    """
    dec = json.JSONDecoder()
    m = re.search(r"```json\s*", text)
    starts = [m.end()] if m else []
    starts += [i for i in (text.find("{"), text.find("[")) if i != -1]
    for st in starts:
        try:
            return dec.raw_decode(text[st:].lstrip())[0]
        except json.JSONDecodeError:
            continue
    raise ValueError("model reply contained no parseable JSON")


def extract_block(text: str, lang: str) -> str:
    m = re.search(rf"```{lang}\s*\n(.*?)```", text, re.S)
    if not m:
        raise ValueError(f"model reply contained no ```{lang} block")
    return m.group(1)


def solution_fingerprints(patch: str, base_text: str, min_len: int = 20) -> list[str]:
    """Distinctive lines the reference solution adds: lines of at least `min_len`
    characters that do not already exist anywhere in the base source. Used to
    prove the blind tester never receives the solution."""
    out = []
    for line in patch.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            t = line[1:].strip()
            if len(t) >= min_len and t not in base_text and t not in out:
                out.append(t)
    return out
