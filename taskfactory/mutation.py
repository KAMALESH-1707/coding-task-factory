"""Mechanical mutation testing of the hidden tests.

Mutants are derived from the reference solution only, deterministically:
- hunk reversal : undo one hunk of the solution (a feature piece goes missing)
- operator flips: comparison/boolean/constant changes on lines the solution added
A mutant is KILLED if at least one fail_to_pass test stops passing.
"""
from __future__ import annotations

import ast
import io
import re
import subprocess
import tokenize
from dataclasses import dataclass
from pathlib import Path

OPERATORS = [
    (r"(?<![=!<>])==(?!=)", "!=", "== -> !="),
    (r"!=", "==", "!= -> =="),
    (r"<=", "<", "<= -> <"),
    (r">=", ">", ">= -> >"),
    (r"(?<![<-])<(?![=<])", "<=", "< -> <="),
    (r"(?<![>-])>(?![=>])", ">=", "> -> >="),
    (r"\bTrue\b", "False", "True -> False"),
    (r"\bFalse\b", "True", "False -> True"),
    (r"\band\b", "or", "and -> or"),
    (r"\bor\b", "and", "or -> and"),
    (r"\bnot\s+", "", "drop not"),
    (r"(?<![\w.])(\d+)(?![\w.])", lambda m: str(int(m.group(1)) + 1), "int + 1"),
]
SKIP = re.compile(r"^\s*(#|\"\"\"|'''|import |from |def |class |@|\)|\]|\}|$)")


@dataclass
class Mutant:
    id: str
    kind: str
    path: str
    line: int
    description: str


def parse_hunks(patch: str) -> list[dict]:
    """Split a unified diff into per-hunk mini patches (with file headers)."""
    hunks, header, cur, path = [], [], None, None
    for line in patch.splitlines(keepends=True):
        if line.startswith("diff --git"):
            if cur:
                hunks.append(cur)
            cur, header, path = None, [line], None
        elif line.startswith("@@"):
            if cur:
                hunks.append(cur)
            cur = {"path": path, "text": "".join(header) + line, "header": line.strip()}
        elif cur is not None:
            cur["text"] += line
        else:
            header.append(line)
            if line.startswith("+++ "):
                path = line[4:].strip().removeprefix("b/")
    if cur:
        hunks.append(cur)
    return hunks


def added_lines(patch: str) -> list[tuple[str, int, str]]:
    out, path, new_no = [], None, 0
    for line in patch.splitlines():
        if line.startswith("+++ "):
            path = line[4:].strip().removeprefix("b/")
        elif line.startswith("@@"):
            new_no = int(re.search(r"\+(\d+)", line).group(1))
        elif line.startswith("+") and not line.startswith("+++"):
            out.append((path, new_no, line[1:]))
            new_no += 1
        elif line.startswith(" "):
            new_no += 1
    return out


def non_code_lines(src: str) -> set[int]:
    """Lines covered by string literals (docstrings) or comments: never mutated."""
    out: set[int] = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in (tokenize.STRING, tokenize.COMMENT):
                if tok.type == tokenize.STRING and tok.start[0] == tok.end[0]:
                    continue                      # one-line strings: handled by quote split
                out.update(range(tok.start[0], tok.end[0] + 1))
    except (tokenize.TokenError, SyntaxError):
        pass
    return out


def _is_overload(dec: ast.expr) -> bool:
    return (isinstance(dec, ast.Attribute) and dec.attr == "overload") or (
        isinstance(dec, ast.Name) and dec.id == "overload")


def runtime_signature(src: str) -> str | None:
    """AST with docstrings, annotations and typing overloads removed. Two sources
    with the same signature behave identically at runtime (equivalent mutant)."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list):
            if body and isinstance(body[0], ast.Expr) and isinstance(
                    getattr(body[0], "value", None), ast.Constant) and isinstance(
                    body[0].value.value, str):
                body = body[1:]
            body = [n for n in body if not (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                                            and any(_is_overload(d) for d in n.decorator_list))]
            node.body = body or [ast.Pass()]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.returns = None
        if isinstance(node, ast.arg):
            node.annotation = None
        if isinstance(node, ast.AnnAssign):
            node.annotation = ast.Constant(None)
    return ast.dump(tree, annotate_fields=False, include_attributes=False)


def generate(patch: str, max_mutants: int, files: dict[str, str] | None = None
             ) -> list[tuple[Mutant, dict]]:
    """files: path -> text of the patched (reference) file, used to skip lines
    inside docstrings/comments."""
    files = files or {}
    skip = {p: non_code_lines(t) for p, t in files.items()}
    muts: list[tuple[Mutant, dict]] = []
    for i, h in enumerate(parse_hunks(patch)):
        muts.append((Mutant(f"H{i + 1}", "hunk-reversal", h["path"], 0,
                            f"reverse hunk {h['header']}"), {"reverse": h["text"]}))
    ops = []
    for path, no, text in added_lines(patch):
        if SKIP.match(text) or not path.endswith(".py") or no in skip.get(path, set()):
            continue
        code = text.split("#")[0]
        if code.count('"') % 2 or code.count("'") % 2:
            continue
        for pat, rep, label in OPERATORS:
            if re.search(pat, code):
                # mutate only the code part, never string contents
                pieces = re.split(r"(\"[^\"]*\"|'[^']*')", code)
                for k in range(0, len(pieces), 2):
                    if re.search(pat, pieces[k]):
                        pieces[k] = re.sub(pat, rep, pieces[k], count=1)
                        break
                new = "".join(pieces) + text[len(code):]
                if new != text:
                    ops.append((Mutant("", "operator", path, no, f"{label} @ {path}:{no}"),
                                {"line": no, "old": text, "new": new}))
    # spread operator mutants evenly across the patch, deterministic
    budget = max(0, max_mutants - len(muts))
    if ops and budget:
        step = max(1, len(ops) / budget)
        picked = [ops[int(i * step)] for i in range(min(budget, len(ops)))]
        for j, (m, d) in enumerate(picked):
            m.id = f"O{j + 1}"
            muts.append((m, d))
    return muts


def apply_mutant(wt: Path, m: Mutant, data: dict) -> dict[str, str]:
    """Mutate files in place; return originals for restore."""
    f = wt / m.path
    saved = {m.path: f.read_text() if f.exists() else None}
    if m.kind == "hunk-reversal":
        res = subprocess.run(["git", "apply", "-R", "--whitespace=nowarn", "-"], cwd=wt,
                             input=data["reverse"], text=True, capture_output=True)
        if res.returncode:
            raise RuntimeError(res.stderr)
    else:
        lines = f.read_text().splitlines(keepends=True)
        idx = data["line"] - 1
        if lines[idx].rstrip("\n") != data["old"]:
            raise RuntimeError("line drifted")
        lines[idx] = data["new"] + "\n"
        f.write_text("".join(lines))
    return saved


def restore(wt: Path, saved: dict[str, str | None]) -> None:
    for path, text in saved.items():
        f = wt / path
        if text is None:
            f.unlink(missing_ok=True)
        else:
            f.write_text(text)


# ------------------------------------------------------------------ any language
COMMENT_PREFIX = re.compile(r"^\s*(//|#|/\*|\*|--|;|%|<!--|\{-)")
GENERIC_SKIP = re.compile(r"^\s*(import |package |using |#include|require\b|use |"
                          r"from \S+ import|export \{|\}|\)|\]|$)")
STRING = re.compile(r"(\"(?:[^\"\\\\]|\\\\.)*\"|'(?:[^'\\\\]|\\\\.)*'|`[^`]*`)")

GENERIC_OPERATORS = [
    (r"===", "!==", "=== -> !=="),
    (r"!==", "===", "!== -> ==="),
    (r"(?<![=!<>])==(?!=)", "!=", "== -> !="),
    (r"!=(?!=)", "==", "!= -> =="),
    (r"<=", "<", "<= -> <"),
    (r">=", ">", ">= -> >"),
    (r"(?<![<\-=])<(?![=<])", "<=", "< -> <="),
    (r"(?<![>\-=])>(?![=>])", ">=", "> -> >="),
    (r"&&", "||", "&& -> ||"),
    (r"\|\|", "&&", "|| -> &&"),
    (r"\b(true|True|TRUE)\b", lambda m: {"true": "false", "True": "False",
                                          "TRUE": "FALSE"}[m.group(1)], "true -> false"),
    (r"\b(false|False|FALSE)\b", lambda m: {"false": "true", "False": "True",
                                            "FALSE": "TRUE"}[m.group(1)], "false -> true"),
    (r"\b(if|while|elif|unless)\s*\((.+)\)\s*(\{|:)?\s*$",
     lambda m: f"{m.group(1)} (!({m.group(2)})){(' ' + m.group(3)) if m.group(3) else ''}",
     "negate condition"),
    (r"(?<![\w.])(\d+)(?![\w.])", lambda m: str(int(m.group(1)) + 1), "int + 1"),
]


class GenericTokenMutator:
    """Language-agnostic mutants for any source extension: hunk reversal plus
    operator / boolean / condition / constant flips on lines the solution added.
    String literals and comment lines are never mutated."""

    def __init__(self, extensions: tuple[str, ...] | None = None):
        self.extensions = extensions           # None = every file the patch touches

    def _wanted(self, path: str | None) -> bool:
        return bool(path) and (self.extensions is None or path.endswith(self.extensions))

    def mutate_line(self, text: str) -> list[tuple[str, str]]:
        """All single-operator mutants of one line: [(new_text, label)]."""
        if COMMENT_PREFIX.match(text) or GENERIC_SKIP.match(text):
            return []
        out = []
        pieces = STRING.split(text)
        for pat, rep, label in GENERIC_OPERATORS:
            for k in range(0, len(pieces), 2):           # even pieces: code, odd: strings
                if re.search(pat, pieces[k]):
                    new = list(pieces)
                    new[k] = re.sub(pat, rep, pieces[k], count=1)
                    cand = "".join(new)
                    if cand != text:
                        out.append((cand, label))
                    break
        return out

    def generate(self, patch: str, max_mutants: int) -> list[tuple[Mutant, dict]]:
        muts: list[tuple[Mutant, dict]] = []
        for i, h in enumerate(parse_hunks(patch)):
            if self._wanted(h["path"]):
                muts.append((Mutant(f"H{i + 1}", "hunk-reversal", h["path"], 0,
                                    f"reverse hunk {h['header']}"), {"reverse": h["text"]}))
        ops = []
        for path, no, text in added_lines(patch):
            if not self._wanted(path):
                continue
            for new, label in self.mutate_line(text):
                ops.append((Mutant("", "operator", path, no, f"{label} @ {path}:{no}"),
                            {"line": no, "old": text, "new": new}))
        budget = max(0, max_mutants - len(muts))
        if ops and budget:
            step = max(1, len(ops) / budget)
            for j, idx in enumerate(range(min(budget, len(ops)))):
                m, d = ops[int(idx * step)]
                m.id = f"O{j + 1}"
                muts.append((m, d))
        return muts


def normalised(text: str) -> str:
    """Whitespace-insensitive form used to spot trivially equivalent mutants."""
    return re.sub(r"\s+", "", text)
