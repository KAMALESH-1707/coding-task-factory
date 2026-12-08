# Validation Evidence Report

- Repository: `https://github.com/pallets/click.git` at `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`
- Pipeline run: `refactor-check`

## Summary

| Metric | Value |
|---|---|
| Tasks accepted | 5 |
| Candidates rejected by novelty/variation gates | 2 |
| Candidates rejected after generation | 0 |
| Distinct categories / modules | 5 / 3 |
| Max pairwise text similarity | 0.106 |
| Mean requirement clarity (draft -> frozen) | 12.0 -> 100.0 /100 |
| Supervisor plan revisions | 0 |
| Checkpoint stops repaired | 0 |
| Mean mutation score | 94% |
| Cheats that passed before hardening | 5 |
| Cheats blocked by final tests | 9 |
| Harbor checks as expected (official images) | 10/10 |
| Harbor checks as expected (local smoke image) | 10/10 |

## Validation matrix (local runner, identical grading to Harbor verifier)

| Task | Category | Reqs | fail_to_pass | pass_to_pass | nop | oracle | mutation | cheats blocked | repeat |
|---|---|---|---|---|---|---|---|---|---|
| choice-suggestions | error message UX | 5 | 16 | 2434 | 0.0 | 1.0 | 83% | 2 | 3x identical |
| command-aliases | command routing | 7 | 20 | 2434 | 0.0 | 1.0 | 100% | 2 | 3x identical |
| duration-param-type | new parameter type | 8 | 66 | 2434 | 0.0 | 1.0 | 100% | 1 | 3x identical |
| option-conflicts | cross-parameter validation | 6 | 17 | 2434 | 0.0 | 1.0 | 88% | 3 | 3x identical |
| prompt-max-attempts | interactive input | 6 | 16 | 2434 | 0.0 | 1.0 | 100% | 1 | 3x identical |

## Harbor runs (`harbor-20261208-112452`)

| Task | Agent | Reward | Expected | OK |
|---|---|---|---|---|
| click-choice-suggestions | nop | 0.0 | 0.0 | ✅ |
| click-choice-suggestions | oracle | 1.0 | 1.0 | ✅ |
| click-command-aliases | nop | 0.0 | 0.0 | ✅ |
| click-command-aliases | oracle | 1.0 | 1.0 | ✅ |
| click-duration-param-type | nop | 0.0 | 0.0 | ✅ |
| click-duration-param-type | oracle | 1.0 | 1.0 | ✅ |
| click-option-conflicts | nop | 0.0 | 0.0 | ✅ |
| click-option-conflicts | oracle | 1.0 | 1.0 | ✅ |
| click-prompt-max-attempts | nop | 0.0 | 0.0 | ✅ |
| click-prompt-max-attempts | oracle | 1.0 | 1.0 | ✅ |

## Harbor smoke test (real `harbor run`, local base image)

The build sandbox cannot pull from Docker Hub, so this run replaced only the `FROM`/clone lines of each Dockerfile with a locally built image of the same commit. `test.sh`, `solve.sh`, the hidden tests and grading are the packaged ones.

| Task | Agent | Reward | Expected | OK | Seconds |
|---|---|---|---|---|---|
| click-choice-suggestions | nop | 0.0 | 0.0 | ✅ | 26.6 |
| click-choice-suggestions | oracle | 1.0 | 1.0 | ✅ | 25.6 |
| click-command-aliases | nop | 0.0 | 0.0 | ✅ | 27.1 |
| click-command-aliases | oracle | 1.0 | 1.0 | ✅ | 26.8 |
| click-duration-param-type | nop | 0.0 | 0.0 | ✅ | 26.5 |
| click-duration-param-type | oracle | 1.0 | 1.0 | ✅ | 25.7 |
| click-option-conflicts | nop | 0.0 | 0.0 | ✅ | 26.3 |
| click-option-conflicts | oracle | 1.0 | 1.0 | ✅ | 26.6 |
| click-prompt-max-attempts | nop | 0.0 | 0.0 | ✅ | 27.4 |
| click-prompt-max-attempts | oracle | 1.0 | 1.0 | ✅ | 28.0 |

## Gate rejections (failure cases caught before generation)

- `deprecated-options` (novelty): feature already exists upstream
- `bytesize-param-type` (variation): same category as duration-param-type

## Task variation

| Pair | Similarity |
|---|---|
| choice-suggestions / command-aliases | 0.066 |
| choice-suggestions / duration-param-type | 0.087 |
| choice-suggestions / option-conflicts | 0.082 |
| choice-suggestions / prompt-max-attempts | 0.106 |
| command-aliases / duration-param-type | 0.069 |
| command-aliases / option-conflicts | 0.069 |
| command-aliases / prompt-max-attempts | 0.06 |
| duration-param-type / option-conflicts | 0.081 |
| duration-param-type / prompt-max-attempts | 0.098 |
| option-conflicts / prompt-max-attempts | 0.069 |

## choice-suggestions: Suggest the closest valid value when a Choice is mistyped

- Category `error message UX`, module `src/click/types.py`, difficulty easy
- Novelty: identifiers absent at base and upstream: True
- Clarity 10 -> 100; linter issues fixed: 5
- Plan revisions 1; checkpoint repairs 0
- Requirement coverage: R1: 2, R2: 4, R3: 8, R4: 1, R5: 1
- Mutants killed 5, survived 1
  - survived: int + 1 @ src/click/types.py:507 (reviewed in TECHNICAL.md)
  - equivalent (excluded): reverse hunk @@ -352,6 +352,11 @@ class Choice(ParamType[_ValueT_co], t.Generic[_ValueT_co]):: no runtime effect (docstring/annotation/typing overload)
- Cheat round 1: blocked - Skip normalization: match the raw input against the raw choices
- Cheat round 2: passed_then_hardened - Use a stricter similarity cutoff (0.7) than the ticket's 0.6; every tested typo scores >= 0.75
- Cheat round 3: gave_up

## command-aliases: Support aliases for subcommands in groups

- Category `command routing`, module `src/click/core.py`, difficulty medium
- Novelty: identifiers absent at base and upstream: True
- Clarity 10 -> 100; linter issues fixed: 5
- Plan revisions 1; checkpoint repairs 0
- Requirement coverage: R1: 2, R2: 1, R3: 1, R4: 6, R5: 3, R6: 6, R7: 1
- Mutants killed 12, survived 0
- Cheat round 1: blocked - Sort aliases alphabetically in help instead of keeping registration order
- Cheat round 2: passed_then_hardened - Look up help aliases by the command object's own name instead of the name it was registered under
- Cheat round 3: gave_up

## duration-param-type: Add a Duration parameter type that parses human time spans

- Category `new parameter type`, module `src/click/types.py`, difficulty medium
- Novelty: identifiers absent at base and upstream: True
- Clarity 0 -> 100; linter issues fixed: 6
- Plan revisions 1; checkpoint repairs 0
- Requirement coverage: R1: 1, R2: 6, R3: 27, R4: 8, R5: 13, R6: 5, R7: 5, R8: 1
- Mutants killed 12, survived 0
- Cheat round 1: passed_then_hardened - Accept decimals only for d/h/m/s; weeks and milliseconds parse integers only (tests never use a decimal w or ms)
- Cheat round 2: gave_up

## option-conflicts: Declare mutually exclusive options with conflicts_with

- Category `cross-parameter validation`, module `src/click/core.py`, difficulty medium
- Novelty: identifiers absent at base and upstream: True
- Clarity 20 -> 100; linter issues fixed: 6
- Plan revisions 1; checkpoint repairs 0
- Requirement coverage: R1: 1, R2: 6, R3: 5, R4: 3, R5: 1, R6: 1
- Mutants killed 7, survived 1
  - survived: or -> and @ src/click/core.py:1393 (reviewed in TECHNICAL.md)
- Cheat round 1: passed_then_hardened - Only enforce conflicts when the declaring option was typed on the command line; environment values of the declaring option are ignored (tests only set the env var of the target option)
- Cheat round 2: blocked - Name the other parameter by its Python name instead of its error hint; only the argument test uses a loose substring check
- Cheat round 3: passed_then_hardened - Use the error hint only for options; for argument targets print the Python name (the argument test only checks a substring)

## prompt-max-attempts: Limit invalid answers in click.prompt with max_attempts

- Category `interactive input`, module `src/click/termui.py`, difficulty easy
- Novelty: identifiers absent at base and upstream: True
- Clarity 20 -> 100; linter issues fixed: 5
- Plan revisions 1; checkpoint repairs 0
- Requirement coverage: R1: 1, R2: 3, R3: 1, R4: 6, R5: 2, R6: 3
- Mutants killed 9, survived 0
  - equivalent (excluded): reverse hunk @@ -147,6 +147,7 @@ def prompt(: no runtime effect (docstring/annotation/typing overload)
  - equivalent (excluded): reverse hunk @@ -162,6 +163,7 @@ def prompt(: no runtime effect (docstring/annotation/typing overload)
  - equivalent (excluded): reverse hunk @@ -205,6 +208,12 @@ def prompt(: no runtime effect (docstring/annotation/typing overload)
- Cheat round 1: blocked - Count confirmation mismatches separately and allow one extra mismatch
- Cheat round 2: gave_up
