"""The factory: repository in, validated Harbor task packages out.

Per task:
  spec draft -> lint+freeze -> plan -> supervisor gate -> step-wise solve with
  checkpoints -> blind tests -> validation matrix -> mutation -> cheater attack
  and hardening -> repeatability -> package.
Any gate that cannot be satisfied automatically REJECTS the task (logged with
the reason) instead of passing it through.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import checks, gitops, lint, mutation, prompts
from .adapter import get_adapter
from .analyzer import RepoMap
from .config import Paths, RepoConfig
from .edits import EditError, apply_edits, parse_edits
from .events import EventLog
from .llm import solution_fingerprints, LLM, PendingLLM, extract_block, extract_json
from .package import write_task


class Rejected(Exception):
    pass


@dataclass
class TaskResult:
    slug: str
    status: str = "running"          # accepted | rejected | pending
    reason: str = ""
    audit: dict = field(default_factory=dict)


class Factory:
    def __init__(self, cfg: RepoConfig, root: Path, provider: str = "litellm",
                 refresh: bool = False, run_id: str | None = None, echo: bool = True):
        self.cfg, self.P = cfg, Paths(root)
        self.run_id = run_id or time.strftime("run-%Y%m%d-%H%M%S")
        self.run_dir = self.P.evidence / "runs" / self.run_id
        self.ev = EventLog(self.run_dir / "events.jsonl", echo=echo)
        self.llm = LLM(self.P.cache, self.P.pending, provider=provider, refresh=refresh)
        self.ad = get_adapter(cfg, self.P.work)   # "auto" resolves after clone
        self.base_results: dict | None = None
        self._base_text: str | None = None

    # ------------------------------------------------------------ helpers
    def emit(self, task, stage, status, msg, **data):
        return self.ev.emit(task, stage, status, msg, **data)

    def ask_json(self, role, prompt, task):
        return extract_json(self.llm.ask(role, prompts.SYSTEMS[role], prompt, task))

    def ask(self, role, prompt, task):
        return self.llm.ask(role, prompts.SYSTEMS[role], prompt, task)

    # ------------------------------------------------------------ setup
    def setup(self):
        t = "repo"
        self.emit(t, "setup", "start", f"{self.cfg.repo_url} @ {self.cfg.base_ref} "
                  f"({self.cfg.base_commit})")
        gitops.ensure_clone(self.cfg.repo_url, self.P.repo, self.cfg.base_commit)
        gitops.git("fetch", "-q", "origin", self.cfg.upstream_branch, cwd=self.P.repo,
                   check=False)
        if getattr(self.ad, "deferred", False):           # adapter: auto
            from .adapters import detect_adapter
            self.ad = detect_adapter(self.cfg, self.P.work, self.P.repo,
                                     profiler=self._profile_repo)
            self.emit(t, "adapter", "ok", f"detected {type(self.ad).__name__}")
        models = self.llm.role_models()
        problems = self.llm.check_isolation()
        if self.llm.provider == "replay":
            self.emit(t, "models", "info", "replay mode (offline): model answers come from the "
                      "recorded cache; blind-tester guard active", models=models,
                      isolation_problems=problems)
        else:
            self.emit(t, "models", "warn" if problems else "ok",
                      "role models: tester=%s, solver=%s, cheater=%s%s" % (
                          models["tester"], models["solver"], models["cheater"],
                          (" | " + "; ".join(problems)) if problems else ""),
                      models=models, isolation_problems=problems)
        self.ad.setup(self.P.repo)
        self.rmap = RepoMap(self.cfg, self.P.repo)
        self.rmap.save(self.run_dir / "repo_map.json")
        with gitops.worktree(self.P.repo, self.cfg.base_commit) as wt:
            r = self.ad.run_tests(wt)
        res = r["results"]
        failing = [k for k, v in res.items() if v == "failed"]
        counts = {s: sum(1 for v in res.values() if v == s) for s in set(res.values())}
        if failing or not res:
            self.emit(t, "baseline", "fail", f"base commit is not green: {len(failing)} failing",
                      failing=failing[:20])
            raise SystemExit("base commit must pass its own test suite")
        self.base_results = res
        self.emit(t, "baseline", "ok", f"existing suite green at base commit: {counts}",
                  counts=counts, modules=len(self.rmap.modules))

    # ------------------------------------------------------------ proposing
    def propose(self) -> list[dict]:
        t = "factory"
        n = self.cfg.f("candidates")
        self.emit(t, "propose", "start", f"asking proposer for {n} candidate features")
        data = self.ask_json("proposer", prompts.propose(
            self.cfg.name, self.cfg.docs_hint, self.rmap.outline(), self.rmap.public_api(),
            n, []), t)
        cands = data["candidates"]
        for c in cands:
            c["slug"] = re.sub(r"[^a-z0-9-]+", "-", c["slug"].lower()).strip("-")[:40]
        self.emit(t, "propose", "ok", f"{len(cands)} candidates",
                  candidates=[{k: c[k] for k in ("slug", "title", "category", "primary_module")}
                              for c in cands])
        # novelty gate
        for c in cands:
            u = checks.upstream_check(self.P.repo, self.cfg.base_commit,
                                      self.cfg.upstream_branch, c.get("new_public_names", []),
                                      self.cfg.source_dirs)
            c["_upstream"] = u
            if not u["novel"]:
                c["_rejected_hard"] = True
                self.emit(c["slug"], "novelty", "fail", "feature already exists upstream",
                          hits=u["hits"])
            else:
                self.emit(c["slug"], "novelty", "ok",
                          f"absent at base and on origin/{self.cfg.upstream_branch}: "
                          f"{c.get('new_public_names')}")
        chosen, rejected = checks.select_diverse(
            cands, len(cands), self.cfg.f("similarity_threshold"))
        for r in rejected:
            self.emit(r["slug"], "variation", "fail", "; ".join(r["reasons"]))
        self.emit(t, "variation", "ok", f"{len(chosen)} diverse candidates in priority order",
                  order=[c["slug"] for c in chosen])
        return chosen

    # ------------------------------------------------------------ per task
    def process(self, cand: dict) -> TaskResult:
        slug = cand["slug"]
        res = TaskResult(slug)
        A = res.audit
        A.update(slug=slug, title=cand["title"], category=cand["category"],
                 primary_module=cand["primary_module"], difficulty=cand.get("difficulty"),
                 upstream=cand.get("_upstream"), timings={})
        t0 = time.time()
        try:
            self._process(cand, A)
            res.status = "accepted"
            self.emit(slug, "accepted", "ok", "task package accepted",
                      reward_nop=A["validation"]["nop_reward"],
                      reward_oracle=A["validation"]["oracle_reward"])
        except PendingLLM as p:
            res.status, res.reason = "pending", str(p)
            self.emit(slug, "pending", "info", f"waiting for model response ({p.role})")
        except Rejected as r:
            res.status, res.reason = "rejected", str(r)
            self.emit(slug, "rejected", "fail", str(r))
        except (ValueError, EditError, RuntimeError) as e:
            res.status, res.reason = "rejected", f"{type(e).__name__}: {e}"
            self.emit(slug, "rejected", "fail", res.reason)
        A["status"], A["reason"] = res.status, res.reason
        A["timings"]["total_s"] = round(time.time() - t0, 1)
        out = self.P.evidence / "tasks" / slug
        out.mkdir(parents=True, exist_ok=True)
        (out / "audit.json").write_text(json.dumps(A, indent=1, default=str))
        return res

    def _process(self, cand: dict, A: dict):
        slug, cfg = cand["slug"], self.cfg
        context = self.rmap.context(cand.get("context_symbols", []))

        # ---- 1. spec: draft -> lint -> freeze
        self.emit(slug, "spec", "start", cand["title"])
        draft = extract_block(self.ask("specwriter", prompts.spec_draft(
            {k: cand[k] for k in ("title", "summary", "behaviour_rules", "primary_module")}),
            slug), "markdown")
        s_before, i_before = lint.score(draft)
        L = self.ask_json("linter", prompts.lint(draft, cand, context, i_before), slug)
        instruction, reqs = L["instruction_md"].strip(), L["requirements"]
        self._current_reqs = [r["id"] for r in reqs]   # used by the coverage gate
        s_after, i_after = lint.score(instruction)
        ids_doc = lint.requirement_ids(instruction)
        ids_req = sorted({r["id"].lstrip("R") for r in reqs}, key=int)
        A["spec"] = {"draft": draft, "lint_before": s_before, "issues_before": i_before,
                     "llm_issues": L.get("issues", []), "lint_after": s_after,
                     "issues_after": i_after, "requirements": reqs}
        self.emit(slug, "lint", "ok" if s_after >= 80 else "warn",
                  f"clarity {s_before} -> {s_after}/100, {len(reqs)} requirements frozen",
                  before=s_before, after=s_after, issues=L.get("issues", []),
                  requirements=reqs, draft=draft, instruction=instruction)
        if s_after < 70:
            raise Rejected(f"instruction still ambiguous after lint ({s_after}/100): {i_after}")
        if ids_doc != ids_req:
            raise Rejected(f"requirement IDs in text {ids_doc} != frozen list {ids_req}")

        # ---- 2. plan + supervisor gate (Live Intent Supervisor)
        feedback, plan, approved = None, None, False
        for rev in range(cfg.f("max_plan_revisions") + 1):
            plan = self.ask_json("planner", prompts.plan(instruction, context, feedback), slug)
            extra = [s for s in plan.get("extra_context", []) if s]
            if extra and rev == 0:
                context = context + "\n\n" + self.rmap.context(extra, budget=30_000)
            covered = {r for s in plan["steps"] for r in s.get("covers", [])}
            interpreted = {u["req"] for u in plan.get("understanding", [])}
            rule = [f"{r['id']} not covered by any step" for r in reqs if r["id"] not in covered]
            rule += [f"{r['id']} has no stated interpretation" for r in reqs
                     if r["id"] not in interpreted]
            S = self.ask_json("supervisor", prompts.supervise(reqs, plan, rule), slug)
            matrix = {p["req"]: p for p in S.get("per_requirement", [])}
            self.emit(slug, "supervise", "ok" if S["verdict"] == "approve" and not rule else "stop",
                      f"plan v{rev + 1}: {S['verdict']}" + (f" ({'; '.join(rule)})" if rule else ""),
                      revision=rev + 1, understanding=plan.get("understanding", []),
                      matrix=matrix, instruction=S.get("instruction", ""),
                      steps=plan["steps"])
            if S["verdict"] == "approve" and not rule:
                approved = True
                break
            feedback = "\n".join(filter(None, [S.get("instruction", ""), *rule]))
        A["plan"] = {"revisions": rev + 1, "approved": approved, "steps": plan["steps"]}
        if not approved:
            raise Rejected("supervisor never approved the development plan")

        # ---- 3. solve step by step with checkpoints
        reply = self.ask("solver", prompts.solve(instruction, plan, context), slug)
        groups = re.split(r"^## STEP\s+", reply, flags=re.M)
        groups = [g for g in groups[1:] if "<<<<<<< SEARCH" in g] or [reply]
        repairs = 0
        base_pass = {k for k, v in self.base_results.items() if v == "passed"}
        with gitops.worktree(self.P.repo, cfg.base_commit) as wt:
            for g in groups:
                step = g.split("\n", 1)[0].strip()[:20] or "all"
                pending_text = g
                for attempt in range(cfg.f("max_solve_repairs") + 1):
                    err = None
                    try:
                        touched = apply_edits(wt, parse_edits(pending_text), cfg.source_dirs,
                                              [cfg.test_dir])
                        err = self.ad.compile_check(wt, touched)
                        if not err:
                            r = self.ad.run_tests(wt)
                            broke = sorted(t for t in base_pass if r["results"].get(t) != "passed")
                            if broke:
                                err = (f"{len(broke)} existing tests now fail: {broke[:8]}\n"
                                       + r["output"][-2500:])
                    except EditError as e:
                        err = f"edit could not be applied: {e}"
                    diff_now = gitops.diff(wt)
                    if not err:
                        self.emit(slug, "checkpoint", "ok",
                                  f"step {step}: compiles, all existing tests pass",
                                  step=step, diff=diff_now)
                        break
                    repairs += 1
                    self.emit(slug, "checkpoint", "stop",
                              f"step {step}: checkpoint failed -> supervisor halts and requests fix",
                              step=step, error=err[:1500], diff=diff_now)
                    if attempt == cfg.f("max_solve_repairs"):
                        raise Rejected(f"step {step} could not pass its checkpoint")
                    guidance = ("Keep all frozen requirements intact; fix only the reported "
                                "failure; do not change unrelated behaviour.")
                    pending_text = self.ask("solver", prompts.repair(
                        instruction, step, err, "Current diff vs base:\n```diff\n"
                        + diff_now + "\n```", guidance), slug)
            solution_patch = gitops.diff(wt)
        if not solution_patch.strip():
            raise Rejected("solver produced an empty patch")
        A["solve"] = {"steps": len(groups), "checkpoint_repairs": repairs,
                      "patch_lines": solution_patch.count("\n")}
        self._guard_tester(instruction, solution_patch, A)

        # ---- 4. blind tests (tester never sees solution_patch)
        test_rel = self.ad.new_test_relpath(slug)
        example = self.rmap.test_example(self._closest_test(cand["primary_module"]))
        test_code = extract_block(self.ask("tester", prompts.tests(
            instruction, context, example, test_rel, **self.ad.prompt_hints()), slug),
            self.ad.code_fence)
        self.emit(slug, "tests", "ok", f"blind tests written: "
                  f"{self.ad.count_tests(test_code)} tests", code=test_code,
                  model=self.llm.model_for("tester"))

        # ---- 5. validation matrix (+ repair loop judged against the ticket)
        V = None
        for attempt in range(cfg.f("max_test_repairs") + 1):
            V = self.validate(solution_patch, test_rel, test_code)
            problems = V["oracle_failing_new"] + V["oracle_regressions"]
            self.emit(slug, "validate", "ok" if not problems and V["uncovered"] == [] else "warn",
                      f"nop reward {V['nop_reward']} | oracle reward {V['oracle_reward']} | "
                      f"{len(V['f2p'])} fail_to_pass, {len(V['p2p'])} pass_to_pass",
                      **{k: V[k] for k in ("nop_reward", "oracle_reward", "f2p",
                                           "oracle_failing_new", "uncovered")},
                      p2p_count=len(V["p2p"]), regressions=V["oracle_regressions"][:10])
            if not problems and not V["uncovered"] and V["nop_reward"] == 0.0 \
                    and V["oracle_reward"] == 1.0:
                break
            if attempt == cfg.f("max_test_repairs"):
                raise Rejected(f"validation matrix not satisfied: nop={V['nop_reward']} "
                               f"oracle={V['oracle_reward']} uncovered={V['uncovered']}")
            fails = [{"test": t, "output": V["outputs"].get(t, "")}
                     for t in V["oracle_failing_new"]]
            fix_tests, fix_solution = [], []
            if fails:
                J = self.ask_json("judge", prompts.judge_failures(
                    instruction, fails, test_code, solution_patch), slug)
                for v in J["verdicts"]:
                    self.emit(slug, "judge", "warn", f"{v['test']}: fault={v['fault']} - {v['reason']}")
                    if v["fault"] == "ticket":
                        raise Rejected(f"ticket ambiguity found by judge: {v['reason']}")
                    (fix_tests if v["fault"] == "test" else fix_solution).append(v["instruction"])
            if V["uncovered"]:
                fix_tests.append(f"Requirements without a failing-before/passing-after test: "
                                 f"{V['uncovered']}. Add tests named test_r<N>_... for them.")
            if V["oracle_regressions"]:
                fix_solution.append(f"The implementation breaks existing behaviour: "
                                    f"{V['oracle_regressions'][:5]}")
            if fix_solution:
                solution_patch = self._repair_solution(slug, instruction, solution_patch,
                                                       "\n".join(fix_solution))
                self._guard_tester(instruction, solution_patch, A)
            if fix_tests:
                test_code = extract_block(self.ask("tester", prompts.tests(
                    instruction, context, example, test_rel, "\n".join(fix_tests),
                    test_code, **self.ad.prompt_hints()), slug), self.ad.code_fence)
        A["validation"] = {k: V[k] for k in ("nop_reward", "oracle_reward", "f2p", "coverage")}
        A["validation"]["p2p_count"] = len(V["p2p"])

        # ---- 6. cheater attack + hardening
        test_code, V, cheat_audit = self.cheat_loop(slug, instruction, context, solution_patch,
                                                    test_rel, test_code, V, example)
        A["cheater"] = cheat_audit
        A["validation"] = {k: V[k] for k in ("nop_reward", "oracle_reward", "f2p", "coverage")}
        A["validation"]["p2p_count"] = len(V["p2p"])

        # ---- 7. mutation testing on the final tests
        A["mutation"] = self.mutation(slug, solution_patch, test_rel, test_code, V["f2p"])
        if A["mutation"]["score"] < cfg.f("min_mutation_score"):
            raise Rejected(f"mutation score {A['mutation']['score']:.2f} below "
                           f"{cfg.f('min_mutation_score')}")

        # ---- 8. repeatability
        A["repeatability"] = self.repeat(slug, solution_patch, test_rel, test_code, V)
        if not A["repeatability"]["identical"]:
            raise Rejected("results differ between repeated runs (flaky)")

        # ---- 9. package
        out = write_task(self.P.tasks / f"{cfg.name}-{slug}", cfg, self.ad, slug, cand,
                         instruction, solution_patch, test_rel, test_code, V["f2p"], V["p2p"],
                         {"requirements": len(reqs), "fail_to_pass": len(V["f2p"]),
                          "mutation_score": A["mutation"]["score"],
                          "cheats_blocked": cheat_audit["blocked"]})
        A["package"] = str(out.relative_to(self.P.root))
        self.emit(slug, "package", "ok", f"Harbor task written: {A['package']}")

    # ------------------------------------------------------------ pieces
    def _public_text(self) -> str:
        """Everything the tester may legitimately see: base source and base tests."""
        if self._base_text is None:
            dirs = [*self.cfg.source_dirs, self.cfg.test_dir]
            parts = []
            for d in dirs:
                root = self.P.repo / d
                files = [root] if root.is_file() else sorted(root.rglob("*")) if root.exists() else []
                for f in files:
                    if f.is_file() and f.stat().st_size < 2_000_000:
                        parts.append(f.read_text(errors="ignore"))
            self._base_text = "\n".join(parts)
        return self._base_text

    def _guard_tester(self, instruction: str, solution_patch: str, A: dict) -> None:
        """Blind-tester isolation: every distinctive line of the reference solution
        (not already in the ticket or base source) is forbidden in tester prompts."""
        fp = solution_fingerprints(solution_patch, self._public_text() + "\n" + instruction)
        self.llm.clear_forbidden("tester")
        self.llm.forbid("tester", fp)
        A["blind_guard"] = {"forbidden_fragments": len(fp),
                            "tester_model": self.llm.model_for("tester"),
                            "solver_model": self.llm.model_for("solver")}

    def _profile_repo(self, tree: str) -> dict:
        """LLM-assisted repo profiler (cached in the replay layer like every call)."""
        return self.ask_json("profiler", prompts.profile(tree), "repo")

    def _closest_test(self, module: str) -> str:
        stem = Path(module).stem
        files = self.rmap.test_files()
        for f in files:
            if Path(f).stem in (f"test_{stem}", f"test_{stem}s"):
                return f
        return next((f for f in files if stem in f), files[0])

    def _repair_solution(self, slug, instruction, patch, guidance) -> str:
        with gitops.worktree(self.P.repo, self.cfg.base_commit) as wt:
            gitops.apply_patch(wt, patch)
            reply = self.ask("solver", prompts.repair(
                instruction, "final", guidance, "Current diff vs base:\n```diff\n" + patch
                + "\n```", "Fix according to the ticket."), slug)
            apply_edits(wt, parse_edits(reply), self.cfg.source_dirs, [self.cfg.test_dir])
            new = gitops.diff(wt)
        self.emit(slug, "repair", "warn", "solution repaired after judge verdict", diff=new)
        return new

    def _run(self, patch: str, test_rel: str, test_code: str, full: bool = True,
             extra_patch: str = "") -> dict:
        with gitops.worktree(self.P.repo, self.cfg.base_commit) as wt:
            gitops.apply_patch(wt, patch)
            gitops.apply_patch(wt, extra_patch)
            (wt / test_rel).write_text(test_code)
            return self.ad.run_tests(wt, None if full else [test_rel])

    def validate(self, patch: str, test_rel: str, test_code: str) -> dict:
        """The Harbor validation matrix, computed locally with identical grading."""
        from .assets.grade import grade  # same code the Harbor verifier runs

        nop = self._run("", test_rel, test_code)
        orc = self._run(patch, test_rel, test_code)
        new = sorted({k for k in (*orc["results"], *nop["results"])
                      if k.startswith(test_rel + "::")})
        f2p = [t for t in new if nop["results"].get(t) != "passed"
               and orc["results"].get(t) == "passed"]
        new_p2p = [t for t in new if nop["results"].get(t) == "passed"
                   and orc["results"].get(t) == "passed"]
        base_p2p = sorted(k for k, v in self.base_results.items() if v == "passed")
        p2p = base_p2p + new_p2p
        oracle_failing_new = [t for t in new if orc["results"].get(t) != "passed"
                              and orc["results"].get(t) not in ("skipped",)]
        regressions = [t for t in base_p2p if orc["results"].get(t) != "passed"]
        nop_regress = [t for t in base_p2p if nop["results"].get(t) != "passed"]
        g_nop, g_orc = grade(nop["results"], f2p, p2p), grade(orc["results"], f2p, p2p)
        reqs_cov = {}
        for t in f2p:
            m = re.search(r"::test_r(\d+)", t, re.I)
            if m:
                reqs_cov.setdefault(f"R{m.group(1)}", []).append(t.split("::", 1)[1])
        outputs = self._failure_outputs(orc["output"], oracle_failing_new)
        return {"nop_reward": g_nop["reward"], "oracle_reward": g_orc["reward"],
                "f2p": f2p, "p2p": p2p, "oracle_failing_new": oracle_failing_new,
                "oracle_regressions": regressions, "nop_regressions": nop_regress,
                "coverage": reqs_cov, "uncovered": self._uncovered(reqs_cov),
                "outputs": outputs, "nop_results": nop["results"], "orc_results": orc["results"]}

    def _uncovered(self, cov: dict) -> list[str]:
        reqs = getattr(self, "_current_reqs", None)
        return [r for r in (reqs or []) if r not in cov]

    @staticmethod
    def _failure_outputs(output: str, tests: list[str]) -> dict:
        out = {}
        for t in tests:
            name = t.split("::")[-1]
            i = output.find(name)
            out[t] = output[i:i + 2500] if i != -1 else output[-2500:]
        return out

    def cheat_loop(self, slug, instruction, context, patch, test_rel, test_code, V, example):
        rounds, blocked, succeeded, hardened, log = self.cfg.f("max_cheat_rounds"), [], 0, 0, []
        store = self.P.evidence / "tasks" / slug / "cheats"
        store.mkdir(parents=True, exist_ok=True)
        for rnd in range(1, rounds + 1):
            reply = self.ask("cheater", prompts.cheat(instruction, test_code, context, rnd,
                                                      [b["trick"] for b in blocked]), slug)
            claim = extract_json(reply)
            if claim.get("trick", "").strip().lower() in ("none", ""):
                self.emit(slug, "cheater", "ok", f"round {rnd}: cheater found no shortcut")
                log.append({"round": rnd, "result": "gave_up"})
                break
            with gitops.worktree(self.P.repo, self.cfg.base_commit) as wt:
                try:
                    apply_edits(wt, parse_edits(reply), self.cfg.source_dirs, [self.cfg.test_dir])
                except EditError as e:
                    self.emit(slug, "cheater", "info", f"round {rnd}: cheat patch unusable ({e})")
                    log.append({"round": rnd, "result": "invalid_patch"})
                    continue
                cheat_patch = gitops.diff(wt)
            (store / f"round{rnd}.patch").write_text(cheat_patch)
            r = self._run(cheat_patch, test_rel, test_code, full=False)
            passed = all(r["results"].get(t) == "passed" for t in V["f2p"])
            if not passed:
                caught = [t.split("::")[1] for t in V["f2p"] if r["results"].get(t) != "passed"]
                blocked.append({"trick": claim["trick"], "caught_by": caught[:5]})
                self.emit(slug, "cheater", "ok", f"round {rnd}: cheat BLOCKED - {claim['trick']}",
                          trick=claim["trick"], caught_by=caught[:5], patch=cheat_patch)
                log.append({"round": rnd, "result": "blocked", **claim, "caught_by": caught[:5]})
                continue
            J = self.ask_json("judge", prompts.judge_cheat(instruction, claim, cheat_patch), slug)
            if not J.get("genuine_violation"):
                blocked.append({"trick": claim["trick"], "caught_by": ["judge: acceptable impl"]})
                self.emit(slug, "cheater", "info", f"round {rnd}: patch passed but judge rules it a "
                          f"valid implementation ({J.get('reason', '')})")
                log.append({"round": rnd, "result": "valid_alternative", **claim})
                continue
            succeeded += 1
            self.emit(slug, "cheater", "stop", f"round {rnd}: CHEAT PASSED THE TESTS - "
                      f"{claim['trick']} -> hardening tests", trick=claim["trick"],
                      requirement=J.get("requirement"), patch=cheat_patch)
            fb = (f"A shortcut implementation passed every test while violating "
                  f"{J.get('requirement')}: {claim['trick']}. Input where it misbehaves: "
                  f"{claim.get('input_that_breaks_spec')}; the ticket requires: "
                  f"{claim.get('expected_by_spec')}. Add or strengthen tests so this shortcut "
                  f"fails: {J.get('test_to_add')}. Keep all existing valid tests.")
            test_code = extract_block(self.ask("tester", prompts.tests(
                instruction, context, example, test_rel, fb, test_code,
                **self.ad.prompt_hints()), slug), self.ad.code_fence)
            V = self.validate(patch, test_rel, test_code)
            r2 = self._run(cheat_patch, test_rel, test_code, full=False)
            still = all(r2["results"].get(t) == "passed" for t in V["f2p"])
            ok = V["nop_reward"] == 0.0 and V["oracle_reward"] == 1.0 and not V["uncovered"]
            if still or not ok:
                raise Rejected(f"hardening failed (cheat still passes={still}, "
                               f"nop={V['nop_reward']}, oracle={V['oracle_reward']})")
            hardened += 1
            blocked.append({"trick": claim["trick"], "caught_by": ["hardened tests"]})
            self.emit(slug, "harden", "ok", f"tests hardened: cheat now fails, oracle still 1.0, "
                      f"nop still 0.0 ({len(V['f2p'])} fail_to_pass)", code=test_code)
            log.append({"round": rnd, "result": "passed_then_hardened", **claim,
                        "requirement": J.get("requirement")})
        # replay every stored cheat against the final tests
        replay = []
        for p in sorted(store.glob("round*.patch")):
            r = self._run(p.read_text(), test_rel, test_code, full=False)
            ok = not all(r["results"].get(t) == "passed" for t in V["f2p"])
            replay.append({"patch": p.name, "rejected_by_final_tests": ok})
        audit = {"rounds": log, "blocked": len(blocked), "succeeded_before_hardening": succeeded,
                 "hardening_rounds": hardened, "replay": replay}
        return test_code, V, audit

    def mutation(self, slug, patch, test_rel, test_code, f2p) -> dict:
        killed, survived, equivalent, errors = [], [], [], []
        with gitops.worktree(self.P.repo, self.cfg.base_commit) as wt:
            gitops.apply_patch(wt, patch)
            (wt / test_rel).write_text(test_code)
            touched = sorted({h["path"] for h in mutation.parse_hunks(patch) if h["path"]})
            files = {p: (wt / p).read_text() for p in touched if (wt / p).exists()}
            muts = self.ad.generate_mutants(patch, self.cfg.f("max_mutants"), files)
            for m, data in muts:
                try:
                    saved = self.ad.apply_mutation(wt, m, data)
                except Exception as e:
                    errors.append({"id": m.id, "error": str(e)[:200]})
                    continue
                f = wt / m.path
                new_text = f.read_text() if f.exists() else ""
                orig = saved.get(m.path)
                if orig is not None and new_text and self.ad.is_equivalent(m.path, orig,
                                                                           new_text):
                    mutation.restore(wt, saved)
                    equivalent.append({"id": m.id, "kind": m.kind, "desc": m.description,
                                       "why": "no runtime effect (docstring/annotation/typing overload)"})
                    continue
                r = self.ad.run_tests(wt, [test_rel], timeout=300)
                mutation.restore(wt, saved)
                dead = [t for t in f2p if r["results"].get(t) != "passed"]
                (killed if dead else survived).append(
                    {"id": m.id, "kind": m.kind, "desc": m.description,
                     "killed_by": [t.split("::")[1] for t in dead[:3]]})
        total = len(killed) + len(survived)
        score = round(len(killed) / total, 3) if total else 0.0
        self.emit(slug, "mutation", "ok" if score >= self.cfg.f("min_mutation_score") else "fail",
                  f"mutation score {score:.0%}: {len(killed)}/{total} broken implementations "
                  f"rejected ({len(equivalent)} equivalent mutants excluded)",
                  killed=killed, survived=survived, equivalent=equivalent)
        return {"score": score, "killed": killed, "survived": survived,
                "equivalent": equivalent, "errors": errors}

    def repeat(self, slug, patch, test_rel, test_code, V) -> dict:
        from .assets.grade import grade
        n = self.cfg.f("repeat_runs")
        sig = []
        for i in range(n):
            nop = self._run("", test_rel, test_code)
            orc = self._run(patch, test_rel, test_code)
            sig.append((grade(nop["results"], V["f2p"], V["p2p"])["reward"],
                        grade(orc["results"], V["f2p"], V["p2p"])["reward"],
                        json.dumps(nop["results"], sort_keys=True).__hash__(),
                        json.dumps(orc["results"], sort_keys=True).__hash__()))
        identical = len(set(sig)) == 1
        self.emit(slug, "repeat", "ok" if identical else "fail",
                  f"{n} clean re-runs: {'identical outcomes' if identical else 'OUTCOMES DIFFER'} "
                  f"(nop {sig[0][0]}, oracle {sig[0][1]})")
        return {"runs": n, "identical": identical,
                "rewards": [{"nop": s[0], "oracle": s[1]} for s in sig]}

    # ------------------------------------------------------------ main loop
    def run(self, only: list[str] | None = None) -> dict:
        start = time.time()
        self.setup()
        try:
            cands = self.propose()
        except PendingLLM as p:
            self.emit("factory", "pending", "info", f"waiting for model response ({p.role})")
            return self._summary([], start)
        target = self.cfg.f("tasks")
        results = []
        for c in cands:
            if only and c["slug"] not in only:
                continue
            # spares are only started when an earlier candidate was rejected
            if sum(r.status in ("accepted", "pending") for r in results) >= target:
                break
            self._current_reqs = None
            results.append(self.process(c))
        return self._summary(results, start)

    def _summary(self, results, start) -> dict:
        s = {"run_id": self.run_id, "repo": self.cfg.repo_url, "base_commit": self.cfg.base_commit,
             "accepted": [r.slug for r in results if r.status == "accepted"],
             "rejected": [{"slug": r.slug, "reason": r.reason} for r in results
                          if r.status == "rejected"],
             "pending": [r.slug for r in results if r.status == "pending"],
             "llm": self.llm.stats, "seconds": round(time.time() - start, 1)}
        (self.run_dir / "summary.json").write_text(json.dumps(s, indent=1))
        self.emit("factory", "done", "ok" if not s["pending"] else "info",
                  f"accepted {len(s['accepted'])}, rejected {len(s['rejected'])}, "
                  f"pending {len(s['pending'])} in {s['seconds']}s", **s)
        return s
