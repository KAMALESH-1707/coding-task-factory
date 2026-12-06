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
        import os
        d = os.environ.get("TF_WORK_DIR")    # per-project workspace (dashboard runs)
        return Path(d).resolve() if d else self.root / "work"

    @property
    def repo(self) -> Path:          # pristine clone
        return self.work / "repo"

    @property
    def sandbox(self) -> Path | None:
        """Dashboard-launched runs write packages/audits here instead of the
        submitted tasks/ and evidence/tasks/ (TF_SANDBOX_DIR)."""
        import os
        d = os.environ.get("TF_SANDBOX_DIR")
        return Path(d).resolve() if d else None

    @property
    def tasks(self) -> Path:         # final Harbor task packages
        return (self.sandbox or self.root) / "tasks"

    @property
    def task_evidence(self) -> Path:  # per-task audit.json + cheat patches
        return (self.sandbox / "audits") if self.sandbox else self.root / "evidence" / "tasks"

    @property
    def evidence(self) -> Path:      # run logs, metrics, reports
        return self.root / "evidence"

    @property
    def cache(self) -> Path:         # recorded LLM responses (replay)
        return self.root / "cache" / "llm"

    @property
    def pending(self) -> Path:       # prompts awaiting a response (session provider)
        return self.root / "cache" / "pending"
