# Coding Task Factory: Technical Explanation

Innodata AI Hackathon, Track 1. Repository: `pallets/click` at tag `8.5.1`
(`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`, released 2026-11-05).

## 1. Goal and design principle

The factory turns a repository into **Harbor 0.25 task packages** that are
realistic, unambiguous, solvable and hard to game. The core principle:

> **Every artifact a model produces is distrusted until a deterministic gate
> has checked it.** A task that cannot pass every gate automatically is
> rejected and logged, never hand-fixed.

## 2. Pipeline

```
repo @ base commit ──► baseline gate (existing suite must be green)
   │
   ▼
Proposer ──► novelty gate (identifiers absent at base AND on origin/main, commit log)
         ──► variation gate (category, module, public names, text similarity)
   │  per accepted candidate
   ▼
Spec writer (draft) ──► Linter (rewrite) ──► clarity gate (rule score >= 70, IDs consistent) ──► FROZEN instruction.md
   │
   ▼
Planner (states understanding of each R) ──► Supervisor gate (rule coverage + LLM review; revise <= 3)
   │
   ▼
Solver (edits grouped by plan step) ──► per-step checkpoint (compile + import + full existing suite)
   │                                    └─ failure: supervisor stops, solver repairs (<= 3)
   ▼
Blind tester (instruction + base source only) ──► validation matrix (nop 0.0 / oracle 1.0,
   │                                              every R has a fail_to_pass test, judge on disputes)
   ▼
Cheater agent (reads tests, writes a gaming patch) ──► if it passes: judge ──► tester hardens ──► re-validate (<= 3 rounds)
   │                                                   all stored cheats replayed against final tests
   ▼
Mutation gate (hunk reversal + operator mutants of the solution; equivalent mutants excluded)
   ▼
Repeatability gate (3 clean re-runs, identical per-test outcomes)
   ▼
Harbor packager ──► `harbor run -a nop` (expect 0.0) / `-a oracle` (expect 1.0)
```

## 3. Agent roles and isolation

| Role | Sees | Never sees |
|---|---|---|
| proposer | outline, public API | n/a |
| specwriter / linter | candidate, base source excerpts | solution, tests |
| planner / solver | frozen instruction, base source | hidden tests |
| supervisor | requirements, plan, checkpoint errors | hidden tests |
| tester | frozen instruction, base source, repo test style | reference solution |
| cheater | instruction, hidden tests, base source | reference solution |
| judge | instruction, failing test or cheat, solution diff | n/a (its instructions to the solver are phrased in ticket terms only) |

Isolation is enforced at two levels (details and tables in §12):
* **Context:** what each prompt contains (`taskfactory/prompts.py`), plus a
  runtime **blind-tester guard**: every distinctive line of the reference
  solution is registered as forbidden for the `tester` role and any tester
  prompt containing one is refused before it is sent.
* **Model:** each role group has its own model (`CODER_MODEL`, `TESTER_MODEL`,
  ...); `TF_STRICT_ISOLATION=1` refuses to run if tester or cheater share a
  model family with the coder.

**Disclosure for the recorded sample run:** the build environment had no model
API key, so the sample run used the `session` provider: the pipeline wrote each
prompt to disk and one Claude session (Claude Opus 5.5) answered every role.
Prompt-level isolation held (no prompt contained forbidden material), but one
model answered all roles in one context, so the tester was not independent of
the solver *at model level*. Running with `--provider litellm --refresh`
regenerates everything from independent API calls.

## 4. Validation (matches the official matrix)

* **Local validator**: git worktree + pinned pytest venv. It uses the *same*
  `grade.py` and pytest plugin that run inside the Harbor verifier, so local
  and Harbor rewards are computed by identical code.
  * nop: base + hidden tests → reward must be 0.0 (all feature tests fail, all
    regression tests pass).
  * oracle: base + `solution.patch` + hidden tests → reward must be 1.0.
  * `fail_to_pass` = new tests failing on base and passing on oracle;
    `pass_to_pass` = every existing test passing at base (2434) + new tests
    passing on both.
* **Reward rule** (guide): any regression failure → 0.0, else share of passing
  feature tests.
* **Anti-tamper**: `test.sh` restores the original `tests/` directory from the
  base commit before adding hidden tests, so an agent cannot edit existing tests
  to pass.
* **Coverage**: tests are named `test_r<N>_...`; every requirement needs at
  least one fail_to_pass test or the task is sent back.

## 5. Anti-cheat: mutation + Cheater agent

* **Mutation testing** (recommended by the guide): mutants are derived
  deterministically from the reference patch: each hunk reversed, plus
  comparison/boolean/constant flips on added code lines. A mutant is killed if
  any fail_to_pass test stops passing. Mutants with **no runtime effect**
  (docstring, annotation or `typing.overload` changes, detected by comparing a
  normalised AST) are excluded and listed, not counted as survivors.
* **Cheater agent**: reads the hidden tests and writes a patch that passes them
  while violating the ticket. If it passes, a judge confirms the violation is
  real, the tester strengthens the tests, the whole validation matrix re-runs,
  and the cheat must now fail. Every stored cheat is replayed against the final
  tests.

In the sample run the cheater fooled the first test suite **5 times**
(decimal `w`/`ms` units, env-sourced conflicting option, argument error hint,
renamed-command alias labels, similarity cutoff); each was turned into a new
test. 4 further attempts were blocked outright by the existing tests, and the
cheater gave up in the remaining rounds. After hardening, the final tests
reject all 9 stored cheat patches.

### Mutation results (final run)

| Task | Killed / non-equivalent | Equivalent excluded |
|---|---|---|
| duration-param-type | 12/12 | 0 |
| option-conflicts | 7/8 | 0 |
| prompt-max-attempts | 9/9 | 3 (typing overload stubs, docstring) |
| command-aliases | 12/12 | 0 |
| choice-suggestions | 5/6 | 1 (docstring) |

The two survivors were reviewed by hand; both are semantically equivalent:

* `option-conflicts`, `or -> and` in
  `if not names or param.name is None or not provided(...)`: when `names` is
  empty the following loop does nothing either way, so behaviour is identical.
* `choice-suggestions`, `n=1 -> n=2` in `get_close_matches`: only `matches[0]`
  (the best match) is used, which is the same for `n=1` and `n=2`.

## 6. Task variation strategy

Variation is enforced before any code is written:

1. Proposer is asked for candidates spanning different kinds of behaviour.
2. **Variation gate**: two tasks may not share a category or introduced public
   names, may not be textually similar (Jaccard > 0.55), and preferably not the
   same primary module.
3. **Novelty gate**: introduced identifiers must not exist at the base commit or
   on upstream `main`, nor appear in upstream commit messages.

Sample run: `bytesize-param-type` was rejected (same category as `Duration`)
and `deprecated-options` was rejected (Click already has `deprecated`).
Accepted tasks span 5 categories and 3 modules; maximum pairwise similarity is
reported in `evidence/REPORT.md`.

| Task | Kind of behaviour | Module |
|---|---|---|
| duration-param-type | parsing grammar + bounds (new type) | types.py |
| option-conflicts | cross-parameter rule using value *sources* | core.py (Command) |
| prompt-max-attempts | interactive input loop / abort semantics | termui.py |
| command-aliases | command routing + help output + registration errors | core.py (Group) |
| choice-suggestions | error-message behaviour change with fuzzy matching | types.py |

## 7. Repeatability

* Pinned: repo commit (40 chars), pytest 9.2.0, Python 3.13 image, Harbor 0.25.
* `PYTHONHASHSEED=0`, no network in tests, no time-dependent assertions.
* Every model answer is cached by `sha256(role, model, system, prompt)` (older
  records keyed without the model are still found, see §12); the `replay`
  provider re-executes the full pipeline (real git, real test runs, real
  mutants and cheat runs) without any model access.
* Each task is re-run 3 times; per-test outcomes must be identical.

## 8. Components reused (declared)

| Component | Use |
|---|---|
| Harbor 0.25 | task format, nop/oracle validation in Docker |
| pytest 9.2.0 | test execution (Click's own runner) |
| LiteLLM | provider-agnostic model access (Claude, GPT, Gemini, local) |
| Streamlit | live dashboard |
| PyYAML, Python stdlib (`ast`, `tokenize`, `difflib`) | config, analysis, mutation |

## 9. Models and tools used (declared)

* **Pipeline model (sample run):** Claude Opus 5.5 (Anthropic), answering all
  roles through the `session` provider (see §3 disclosure). Default for live
  runs: `anthropic/claude-sonnet-5-5`, configurable per role.
* **Coding assistant used to build the factory:** Claude (Anthropic).

## 10. Failure cases and fixes (manual interventions)

No task output (instruction, solution, test) was hand-edited after the
pipeline produced it. Fixes were made to the **pipeline code**, then the run
was repeated:

| Issue found during the run | Fix |
|---|---|
| JSON extractor stopped at code fences inside JSON strings | use `json.JSONDecoder.raw_decode` |
| Excerpts of overloaded functions returned the typing stub | return the last definition |
| Some Click tests read installed package metadata | runner venv installs the package at base, code still imported from worktree |
| Solver anchor matched twice (`parse_args` in Command and Group) | edit engine rejected it as designed; anchor widened |
| Mutants were generated inside docstrings | skip string/comment tokens; AST-equivalence classification |
| Only the first operator per line was mutated | one mutant per operator type per line (caught by a gate unit test) |
| Spare candidates started in parallel | spares start only after a rejection |

## 11. Limitations

* End-to-end task generation is validated on pallets/click (Python) only. The
  Node.js, Go, Rust, Java and universal adapters are unit-tested on detection,
  commands, result parsing, mutation and Docker/verifier templates with mocked
  trees and runner output; they have not yet produced accepted tasks on a real
  repository. The context builder (`analyzer.py`) is Python-AST based; other
  languages currently get file excerpts only.
* The recorded sample run still comes from one model (see §3). Model-level
  isolation is enforced and tested, and is exercised on the next live run.
* Official `harbor run` with the published `python:3.13-slim` image could not be
  executed in the build sandbox (Docker Hub blocked). It was validated with a
  locally built image of the same commit (10/10 checks as expected); run
  `python -m taskfactory harbor` once on a normal machine.
* Mutation operators are syntactic; surviving mutants are listed for review.
* Clarity score is rule-based (structure and vagueness), not a semantic proof
  of unambiguity; semantic issues surface through the supervisor and judge.

## 12. Multi-model role isolation and universal language adapters

### Role isolation

| Role(s) | Model variable (`TF_MODEL_<ROLE>` overrides) | Sees | Guarded from |
|---|---|---|---|
| proposer, specwriter, linter, profiler | `PROPOSER_MODEL` | outline, candidate, file tree | - |
| planner, solver (reference coder) | `CODER_MODEL` | frozen ticket, base source | hidden tests |
| tester (blind) | `TESTER_MODEL` | frozen ticket, base source, test style | reference solution (runtime guard) |
| cheater | `CHEATER_MODEL` | ticket, hidden tests, base source | reference solution |
| supervisor | `SUPERVISOR_MODEL` | requirements, plan, checkpoint errors | hidden tests |
| judge | `JUDGE_MODEL` | ticket, failing test or cheat, diff | - |

Resolution: `TF_MODEL_<ROLE>` > group variable > `TF_MODEL` > default.
`TF_STRICT_ISOLATION=1` raises `IsolationError` when tester/solver or
cheater/solver share a model family (anthropic, openai, google, ...); without it
the run logs a warning event (`models` stage) shown on the dashboard.

| Mechanism | How | Evidence |
|---|---|---|
| Blind-tester guard | `solution_fingerprints()` = solution lines >= 20 chars not present in base source or ticket; `LLM.forbid("tester", ...)` checks every tester call, cached or live | `evidence/blind_guard.json`: 121 fragments, 10 recorded tester prompts, 0 leaks |
| Model-aware cache | key = `sha256("v2", role, model, system, prompt)` | `tests/test_isolation.py` |
| Backward compatibility | legacy key `sha256(role, system, prompt)` used as fallback: always in `replay`; in live mode only if recorded by the model now configured | all 54 recorded click answers replay (`test_recorded_click_cache_replays_offline`) |

### Language adapters

`LanguageAdapter` (abc) contract: `detect_repo`, `install_dependencies`,
`run_tests`, `parse_test_results`, `apply_mutation`, `generate_dockerfile`.
Detection order (first match wins), or force one with `adapter:` in the config
(`adapter: auto` detects after cloning):

| # | Adapter | Detects | Install | Test command | Results parsed from | Mutation |
|---|---|---|---|---|---|---|
| 1 | `PythonAdapter` | pyproject/setup.py/setup.cfg/requirements | venv + pytest | pytest + report plugin | JSON report | AST/docstring-aware + equivalence check |
| 2 | `NodeJSAdapter` | `package.json` | npm ci / pnpm / yarn | vitest, jest, node --test, npm test | jest/vitest verbose, TAP | `GenericTokenMutator` |
| 3 | `GoAdapter` | `go.mod` | go mod download | `go test -v ./...` | `--- PASS/FAIL/SKIP` | `GenericTokenMutator` |
| 4 | `RustAdapter` | `Cargo.toml` | cargo fetch/build | `cargo test` | `test x ... ok/FAILED` | `GenericTokenMutator` |
| 5 | `JavaAdapter` | `pom.xml`, `build.gradle(.kts)` | mvn / gradle(w) | `mvn test` / `gradlew test` | JUnit XML (surefire/gradle) | `GenericTokenMutator` |
| 6 | `UniversalFallbackAdapter` | anything else (C/C++, Ruby, PHP, C#, Elixir, monorepos) | discovered | discovered: CI workflow > Makefile/justfile > Dockerfile/compose > cached LLM profiler (`RepoProfile`) | JUnit XML or best text parser (ctest, TAP, ...) | `GenericTokenMutator` |

`GenericTokenMutator` works on any extension: hunk reversal plus `==/!=`,
`===/!==`, relational, `&&/||`, boolean, condition negation and constant
mutants on added lines; comments and string literals are never touched.
`assets/result_parsers.py` (stdlib only) is shared by local runs and the
Harbor verifier, so both read results identically. Non-Python Harbor tasks get
`python3` in their image to run the parser and `grade.py`.

Tests: `tests/test_adapters.py` (24 tests: detection and priority, each
ecosystem's commands and parsers with mocked subprocess output, CI/Makefile/
justfile/Dockerfile/LLM-profiler discovery, generic mutation on C, and a check
that the refactored Python adapter emits byte-identical Dockerfile, solve.sh
and test.sh for the accepted click tasks).

## 13. Official Harbor validation (Docker, 8 Dec 2026)

`python -m taskfactory harbor` on GitHub Codespaces with Docker and Harbor 0.25:
**10/10 checks as expected** (5 tasks x nop = 0.0, oracle = 1.0), results in
`evidence/harbor/<run>/results.json` (`LATEST` points to it). This supersedes
the local-image limitation in section 11.

Two environment fixes were needed (pipeline outputs such as instructions,
solutions and tests were not changed):
* `less` added to the image: Click's `echo_via_pager` regression tests are
  skipped without it, and a skipped pass_to_pass test counts as not passing.
* Python build/test dependencies (pytest 9.2.0 and its deps, flit_core) are
  bundled as wheels in `environment/wheels` and installed with `--no-index`,
  so the image builds offline and reproducibly (PyPI timed out inside Docker
  in our environment).

## 13. Official Harbor validation (Docker, 8 Dec 2026)

`python -m taskfactory harbor` on GitHub Codespaces with Docker and Harbor 0.25:
**10/10 checks as expected** (5 tasks x nop = 0.0, oracle = 1.0), results in
`evidence/harbor/<run>/results.json` (`LATEST` points to it). This supersedes
the local-image limitation in section 11.

Two environment fixes were needed (pipeline outputs such as instructions,
solutions and tests were not changed):
* `less` added to the image: Click's `echo_via_pager` regression tests are
  skipped without it, and a skipped pass_to_pass test counts as not passing.
* Python build/test dependencies (pytest 9.2.0 and its deps, flit_core) are
  bundled as wheels in `environment/wheels` and installed with `--no-index`,
  so the image builds offline and reproducibly (PyPI timed out inside Docker
  in our environment).
