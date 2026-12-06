# Walkthrough video script (about 4 minutes)

Record the screen at 1080p. Keep a terminal and the browser side by side.

| Time | Show | Say |
|---|---|---|
| 0:00 | README hero line | "This is a factory: it reads a real repository and produces validated coding tasks for evaluating AI coders. Its key idea: before accepting a task, it tries to cheat it." |
| 0:20 | Terminal: `python -m taskfactory run --provider replay --run-id demo` | "One command runs the whole pipeline on pallets/click at release 8.5.1. Replay mode re-executes everything with recorded model answers, so judges get identical results without an API key." |
| 0:40 | Log lines: baseline green, novelty ❌ deprecated-options, variation ❌ bytesize | "Gates first. The existing 2434 tests must be green. A proposed feature that already exists upstream is rejected, and so is one that's just another parameter type." |
| 1:00 | Dashboard → Results → pipeline chips | "Five tasks, five different behaviours: a parser, a cross-option rule, an interactive loop, command routing, an error message change." |
| 1:20 | Task `duration-param-type` → Spec tab | "The draft ticket scored 0 out of 100 for clarity. The linter froze it into eight numbered requirements with exact error messages: 100 out of 100." |
| 1:40 | Middle column: LLM understanding vs supervisor | "Before any code, the coder states how it understands every requirement; the supervisor checks each one. Code is written step by step, and every step must keep all existing tests passing." |
| 2:00 | Live code diff tab, step slider | "Here are the step checkpoints." |
| 2:15 | Right column: CHEAT PASSED THE TESTS ⛔ then harden ✅ | "Now the red team. The cheater read the hidden tests and found a gap: decimal weeks and milliseconds were never tested. Its broken patch passed. The judge confirmed the violation, the tester added tests, and the cheat now fails, while the reference solution still scores 1.0." |
| 2:45 | Validation matrix tab | "Every task: nop reward 0.0, oracle 1.0, all requirements covered, mutation score, three identical re-runs." |
| 3:05 | Terminal: `harbor run -p tasks/click-option-conflicts -a nop` then `-a oracle` | "And the official Harbor check: 0.0 without the solution, 1.0 with it." |
| 3:30 | `evidence/REPORT.md` | "All evidence (logs, cheat patches, mutants, failure cases) is in the report." |
| 3:45 | `configs/click.yaml` | "Repository specifics live in one config and one adapter, so the factory is reusable. Thank you." |

Tips: before recording, run `python -m taskfactory dashboard` and choose
**▶ Replay animation** for a moving pipeline view; set replay speed to about 8.
