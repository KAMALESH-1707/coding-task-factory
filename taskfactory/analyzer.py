"""Repository analyzer: outline, public API, symbol-level source excerpts.

Agents never get whole large files. They get a compact outline, then exact
source of the symbols they ask for ("path::Class.method"), so prompts stay
small and edits stay precise.
"""
from __future__ import annotations

import ast
import json
from dataclasses import dataclass, asdict
from pathlib import Path

from .config import RepoConfig


@dataclass
class Symbol:
    qualname: str
    kind: str
    start: int
    end: int
    signature: str
    doc: str


def _sig(node) -> str:
    try:
        if isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            return f"class {node.name}({bases})" if bases else f"class {node.name}"
        args = ast.unparse(node.args)
        ret = f" -> {ast.unparse(node.returns)}" if node.returns else ""
        return f"def {node.name}({args}){ret}"
    except Exception:
        return node.name


def _doc(node) -> str:
    d = ast.get_docstring(node) or ""
    return d.strip().splitlines()[0][:120] if d.strip() else ""


class RepoMap:
    def __init__(self, cfg: RepoConfig, root: Path):
        self.cfg, self.root = cfg, root
        self.modules: dict[str, list[Symbol]] = {}
        self.sizes: dict[str, int] = {}
        for sd in cfg.source_dirs:
            for f in sorted((root / sd).rglob("*.py")):
                rel = f.relative_to(root).as_posix()
                src = f.read_text()
                self.sizes[rel] = len(src)
                try:
                    tree = ast.parse(src)
                except SyntaxError:
                    continue
                syms = []
                for node in tree.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        kind = "class" if isinstance(node, ast.ClassDef) else "function"
                        start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                        syms.append(Symbol(node.name, kind, start, node.end_lineno,
                                           _sig(node), _doc(node)))
                        if isinstance(node, ast.ClassDef):
                            for sub in node.body:
                                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                    s0 = min([sub.lineno] + [d.lineno for d in sub.decorator_list])
                                    syms.append(Symbol(f"{node.name}.{sub.name}", "method",
                                                       s0, sub.end_lineno, _sig(sub), _doc(sub)))
                self.modules[rel] = syms

    # ------------------------------------------------------------------
    def outline(self, max_methods: int = 12) -> str:
        lines = []
        for mod, syms in self.modules.items():
            if Path(mod).name.startswith("_") and Path(mod).name != "__init__.py":
                continue
            lines.append(f"\n{mod} ({self.sizes[mod] // 1024} KB)")
            for s in syms:
                if s.kind == "class":
                    meths = [x.qualname.split(".")[1] for x in syms
                             if x.kind == "method" and x.qualname.startswith(s.qualname + ".")]
                    shown = ", ".join(meths[:max_methods]) + (" ..." if len(meths) > max_methods else "")
                    lines.append(f"  {s.signature}: {s.doc}  [methods: {shown}]")
                elif s.kind == "function" and not s.qualname.startswith("_"):
                    lines.append(f"  {s.signature}: {s.doc}")
        return "\n".join(lines).strip()

    def public_api(self) -> list[str]:
        init = self.root / self.cfg.source_dirs[0] / "__init__.py"
        names = []
        for node in ast.parse(init.read_text()).body:
            if isinstance(node, ast.ImportFrom):
                names += [a.asname or a.name for a in node.names]
        return [n for n in names if not n.startswith("_")]

    def excerpt(self, spec: str) -> str | None:
        """spec: 'path::Qual.name' or 'path' (whole file if small) or 'path:10-40'."""
        if "::" in spec:
            path, qual = spec.split("::", 1)
            # overloads: the implementation is the last definition
            for s in reversed(self.modules.get(path, [])):
                if s.qualname == qual:
                    lines = (self.root / path).read_text().splitlines()
                    body = "\n".join(lines[s.start - 1:s.end])
                    return f"# {path} (lines {s.start}-{s.end}) :: {qual}\n{body}"
            return None
        if ":" in spec and spec.rsplit(":", 1)[1].replace("-", "").isdigit():
            path, rng = spec.rsplit(":", 1)
            a, b = (int(x) for x in rng.split("-"))
            lines = (self.root / path).read_text().splitlines()
            return f"# {path} (lines {a}-{b})\n" + "\n".join(lines[a - 1:b])
        f = self.root / spec
        if f.exists() and f.stat().st_size < 25_000:
            return f"# {spec} (full file)\n{f.read_text()}"
        return None

    def context(self, specs: list[str], budget: int = 60_000) -> str:
        parts, used, seen = [], 0, set()
        for spec in specs:
            if spec in seen:
                continue
            seen.add(spec)
            text = self.excerpt(spec)
            if text is None:
                parts.append(f"# {spec}: (not found)")
                continue
            if used + len(text) > budget:
                parts.append(f"# {spec}: (omitted, context budget reached)")
                continue
            parts.append(text)
            used += len(text)
        return "\n\n".join(parts)

    def test_example(self, path: str, max_lines: int = 70) -> str:
        f = self.root / path
        if not f.exists():
            return ""
        lines = f.read_text().splitlines()[:max_lines]
        return f"# {path} (first {len(lines)} lines)\n" + "\n".join(lines)

    def test_files(self) -> list[str]:
        td = self.root / self.cfg.test_dir
        return sorted(p.relative_to(self.root).as_posix() for p in td.rglob("test_*.py"))

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({
            "modules": {m: [asdict(s) for s in syms] for m, syms in self.modules.items()},
            "sizes": self.sizes, "public_api": self.public_api(),
            "test_files": self.test_files()}, indent=1))
