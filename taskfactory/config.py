from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class RepoConfig:
    name: str
    repo_url: str
    base_ref: str
    base_commit: str
    upstream_branch: str
    license: str
    language: str
    adapter: str
    source_dirs: list[str]
    test_dir: str
    docs_hint: str
    docker: dict[str, Any]
    factory: dict[str, Any]
    python: dict[str, Any] = field(default_factory=dict)     # python adapter only
    commands: dict[str, Any] = field(default_factory=dict)   # install/test/base_image overrides
    path: Path = field(default=Path())

    @classmethod
    def load(cls, path: str | Path) -> "RepoConfig":
        path = Path(path)
        data = yaml.safe_load(path.read_text())
        cfg = cls(**data)
        cfg.path = path
        if len(cfg.base_commit) != 40:
            raise ValueError("base_commit must be the full 40-character hash")
        return cfg

    def f(self, key: str):
        return self.factory[key]


@dataclass
class Paths:
    root: Path

    def __post_init__(self):
        self.root = Path(self.root).resolve()

    @property
    def work(self) -> Path:          # clones, worktrees (gitignored)
        return self.root / "work"

    @property
    def repo(self) -> Path:          # pristine clone
        return self.work / "repo"

    @property
    def tasks(self) -> Path:         # final Harbor task packages
        return self.root / "tasks"

    @property
    def evidence(self) -> Path:      # run logs, metrics, reports
        return self.root / "evidence"

    @property
    def cache(self) -> Path:         # recorded LLM responses (replay)
        return self.root / "cache" / "llm"

    @property
    def pending(self) -> Path:       # prompts awaiting a response (session provider)
        return self.root / "cache" / "pending"
