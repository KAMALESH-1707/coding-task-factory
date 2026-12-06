"""SEARCH/REPLACE edit blocks: how agents change code without rewriting files.

    ### FILE: src/pkg/module.py
    <<<<<<< SEARCH
    exact existing lines
    =======
    replacement lines
    >>>>>>> REPLACE

An empty SEARCH creates a new file (or appends if it exists). Every SEARCH must
match exactly once, otherwise the edit is rejected with a precise error that is
fed back to the agent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

BLOCK = re.compile(
    r"### FILE: *(?P<path>\S+)\s*\n<<<<<<< SEARCH\n(?P<search>.*?)=======\n"
    r"(?P<replace>.*?)>>>>>>> REPLACE", re.S)


@dataclass
class Edit:
    path: str
    search: str
    replace: str


class EditError(Exception):
    pass


def parse_edits(text: str) -> list[Edit]:
    edits = [Edit(m["path"], m["search"], m["replace"]) for m in BLOCK.finditer(text)]
    if not edits:
        raise EditError("no SEARCH/REPLACE blocks found")
    return edits


def apply_edits(root: Path, edits: list[Edit], allowed_prefixes: list[str],
                forbidden_prefixes: list[str] = ()) -> list[str]:
    touched = []
    for e in edits:
        if e.path.startswith("/") or ".." in Path(e.path).parts:
            raise EditError(f"illegal path {e.path}")
        if not any(e.path.startswith(p) for p in allowed_prefixes):
            raise EditError(f"{e.path}: edits allowed only under {allowed_prefixes}")
        if any(e.path.startswith(p) for p in forbidden_prefixes):
            raise EditError(f"{e.path}: editing this path is not allowed")
        f = root / e.path
        if not e.search.strip():
            f.parent.mkdir(parents=True, exist_ok=True)
            prev = f.read_text() if f.exists() else ""
            f.write_text(prev + e.replace)
        else:
            if not f.exists():
                raise EditError(f"{e.path}: file does not exist")
            src = f.read_text()
            n = src.count(e.search)
            if n != 1:
                snippet = e.search.strip().splitlines()[0][:80]
                raise EditError(f"{e.path}: SEARCH block matched {n} times "
                                f"(must be exactly 1): starts with {snippet!r}")
            f.write_text(src.replace(e.search, e.replace, 1))
        touched.append(e.path)
    return sorted(set(touched))
