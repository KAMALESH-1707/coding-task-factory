# 🏭 Coding Task Factory

**A pipeline that turns a repository into validated, cheat-hardened Harbor coding tasks.**
Innodata AI Hackathon, Track 1 · repository `pallets/click` @ `8.5.1`
(`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`).

> Our factory doesn't just create coding challenges. It tries to cheat them first.

## What it does

```
repo ─► propose ─► novelty + variation gates ─► spec ─► clarity gate ─► plan ─► SUPERVISOR gate
     ─► code with per-step checkpoints ─► BLIND tests ─► nop 0.0 / oracle 1.0 matrix
     ─► CHEATER attacks tests ─► judge ─► tests hardened ─► mutation gate ─► 3x repeat ─► Harbor package
```

| Standout feature | What it proves |
|---|---|
| **Cheater agent + hardening loop** | Tests are attacked by a red-team model; any shortcut that passes is turned into a new test |
| **Mutation gate** | Deliberately broken implementations are rejected (equivalent mutants excluded) |
| **Live Intent Supervisor** | The coder's understanding of every requirement is checked before and during coding |
| **Requirement linter** | Vague tickets are rewritten into frozen, numbered, testable specs (clarity score before → after) |
| **Novelty + variation gates** | Features must not exist upstream; tasks must differ in behaviour, not wording |
| **Record/replay** | Every model answer is cached, so the whole pipeline re-executes identically without an API key |
| **Live dashboard** | Pipeline progress, requirement-by-requirement understanding, code diffs, cheat timeline, validation matrix |

## Results (sample run)

See `evidence/REPORT.md` (generated) for the full matrix. Summary:

| Task | Category | fail→pass tests | nop | oracle | mutants killed | cheats passed → hardened |
|---|---|---|---|---|---|---|
| `click-duration-param-type` | new parameter type | 66 | 0.0 | 1.0 | 12/12 | 1 |
| `click-option-conflicts` | cross-parameter validation | 17 | 0.0 | 1.0 | 7/8 | 2 |
| `click-prompt-max-attempts` | interactive input | 16 | 0.0 | 1.0 | 9/9 | 0 |
| `click-command-aliases` | command routing | 20 | 0.0 | 1.0 | 12/12 | 1 |
| `click-choice-suggestions` | error message UX | 16 | 0.0 | 1.0 | 5/6 | 1 |

Gates rejected 2 of 7 diverse candidates before any code was written (one
already existed upstream, one duplicated a category). Requirement clarity rose
from 12 to 100 on average. Max pairwise task similarity: 0.106. Both surviving
mutants are semantically equivalent (`TECHNICAL.md` §5).

All 2434 existing Click tests are `pass_to_pass` in every task. Real `harbor run`
nop/oracle: **10/10 as expected** (local base image, see *Known limits*).

## Quick start

Requirements: Python ≥ 3.12, git, Docker (for Harbor), `harbor==0.25.*`.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

# 1. Re-run the whole factory from recorded model answers (no API key needed):
python -m taskfactory run --provider replay --run-id judge-run

# 2. Official validation in Docker (nop must be 0.0, oracle must be 1.0):
python -m taskfactory harbor

# 3. Dashboard at http://localhost:8501
python -m taskfactory dashboard

# Unit tests of the factory's own gates
python -m pytest tests/
```

Fresh generation with any model through LiteLLM:

```bash
export ANTHROPIC_API_KEY=... OPENAI_API_KEY=... GEMINI_API_KEY=...
export PROPOSER_MODEL=openai/gpt-5               # proposer, specwriter, linter
export CODER_MODEL=anthropic/claude-sonnet-5-5   # planner + reference solver
export TESTER_MODEL=gemini/gemini-3-pro          # blind tester: different family
export CHEATER_MODEL=openai/gpt-5                # cheater
export TF_STRICT_ISOLATION=1                     # refuse to run if tester/cheater share the coder's family
python -m taskfactory run --provider litellm --refresh --run-id live-1
```

A single Harbor task can also be checked directly:

```bash
harbor run -p tasks/click-duration-param-type -a nop    -k 1 -o out/nop    --no-delete -y
harbor run -p tasks/click-duration-param-type -a oracle -k 1 -o out/oracle --no-delete -y
```

## Repository layout

```
taskfactory/          pipeline (analyzer, agents/prompts, gates, validator, mutation, packager, CLI)
  adapters/           LanguageAdapter ABC + Python, Node.js, Go, Rust, Java, universal fallback
  assets/grade.py     reward rule, identical code locally and inside the Harbor verifier
configs/click.yaml    repo adapter config (swap to target another repository)
dashboard/            product dashboard: Home, Tutorial, New project (input form), Live run,
                      Results, Replay, Task packages (download)
tasks/                5 Harbor 0.25 task packages (the deliverable)
evidence/             REPORT.md, metrics.json, per-task audit.json, run event logs, cheat patches,
                      Harbor results
cache/llm/            recorded model answers (replay)
tests/                unit tests: gates, role isolation / blind-tester guard, language adapters
tools/                helpers for the offline `session` provider (list/answer pending prompts)
TECHNICAL.md          design decisions, assumptions, models/tools, variation strategy, limits
```

## Each task package

```
tasks/click-<slug>/
  instruction.md          only file the evaluated AI sees (frozen, R1..Rn)
  task.toml               metadata incl. base_commit (40 chars), license, category
  environment/Dockerfile  python:3.13-slim + git clone @ base commit + pip install -e .
  solution/solve.sh       git apply solution.patch
  tests/test.sh           restore original tests, add hidden tests, run, grade
  tests/feature/*.py      hidden feature tests
  tests/fail_to_pass.json / pass_to_pass.json
```

## Known limits (stated honestly)

* **Sample run model:** the build environment had no API key, so every prompt
  was answered by one Claude Opus 5.5 session through the `session` provider
  and recorded. Prompt isolation held, but run `--provider litellm --refresh`
  for independent calls per role. Details: `TECHNICAL.md` §3.
* **Harbor:** the build sandbox could not pull `python:3.13-slim` from Docker
  Hub. Real `harbor run` nop/oracle checks passed 10/10 with a locally built
  image of the same commit (`evidence/harbor_smoke/`). Run
  `python -m taskfactory harbor` once on your machine for the official images.
* **Languages:** end-to-end generation is proven on Python (click). Node.js,
  Go, Rust, Java and a universal fallback (CI / Makefile / Dockerfile / LLM
  profiler discovery + language-agnostic mutation) are implemented and
  unit-tested with mocked repos; see `TECHNICAL.md` §12.

## Models and tools

Claude Opus 5.5 (sample-run answers; Claude also assisted in building this
code), LiteLLM, Harbor 0.25, pytest 9.2.0, Streamlit. See `TECHNICAL.md` §8–9.
