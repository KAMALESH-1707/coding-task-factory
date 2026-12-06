"""Language adapter registry.

Detection runs in priority order; the first adapter whose detect_repo() accepts
the repository wins. UniversalFallbackAdapter accepts anything, so every
repository gets an adapter.
"""
from __future__ import annotations

from pathlib import Path

from ..config import RepoConfig
from .base import CommandAdapter, LanguageAdapter
from .ecosystems import GoAdapter, JavaAdapter, NodeJSAdapter, RustAdapter
from .python import PythonAdapter, PythonPytestAdapter
from .universal import RepoProfile, UniversalFallbackAdapter, discover

REGISTRY: list[type[LanguageAdapter]] = [
    PythonAdapter, NodeJSAdapter, GoAdapter, RustAdapter, JavaAdapter,
    UniversalFallbackAdapter,
]

# Names usable as `adapter:` in configs/<repo>.yaml
ADAPTERS: dict[str, type[LanguageAdapter]] = {
    "python_pytest": PythonAdapter, "python": PythonAdapter,
    "nodejs": NodeJSAdapter, "node": NodeJSAdapter, "node_vitest": NodeJSAdapter,
    "node_jest": NodeJSAdapter,
    "go": GoAdapter, "rust": RustAdapter, "java": JavaAdapter,
    "universal": UniversalFallbackAdapter, "cpp_ctest": UniversalFallbackAdapter,
}


class DeferredAdapter:
    """Placeholder for `adapter: auto`; resolved by the pipeline after cloning."""
    deferred = True

    def __init__(self, cfg, work):
        self.cfg, self.work = cfg, work


def detect_adapter_class(repo: Path) -> type[LanguageAdapter]:
    for cls in REGISTRY:
        if cls.detect_repo(Path(repo)):
            return cls
    return UniversalFallbackAdapter


def detect_adapter(cfg: RepoConfig, work: Path, repo: Path, profiler=None) -> LanguageAdapter:
    return detect_adapter_class(repo)(cfg, work, repo=repo, profiler=profiler)


def get_adapter(cfg: RepoConfig, work: Path, repo: Path | None = None, profiler=None):
    if cfg.adapter == "auto":
        if repo is not None and Path(repo).exists():
            return detect_adapter(cfg, work, repo, profiler)
        return DeferredAdapter(cfg, work)
    try:
        cls = ADAPTERS[cfg.adapter]
    except KeyError:
        raise SystemExit(f"unknown adapter {cfg.adapter!r}; known: {sorted(ADAPTERS)} or 'auto'")
    return cls(cfg, work, repo=repo, profiler=profiler)


__all__ = ["LanguageAdapter", "CommandAdapter", "PythonAdapter", "PythonPytestAdapter",
           "NodeJSAdapter", "GoAdapter", "RustAdapter", "JavaAdapter",
           "UniversalFallbackAdapter", "RepoProfile", "discover", "REGISTRY", "ADAPTERS",
           "detect_adapter", "detect_adapter_class", "get_adapter"]
