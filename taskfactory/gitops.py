"""Thin git helpers. All task work happens in throwaway worktrees of one clone."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path


def git(*args: str, cwd: Path, check: bool = True, input: str | None = None) -> str:
    res = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                         input=input)
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res.stdout


def ensure_clone(url: str, dest: Path, commit: str) -> Path:
    if not (dest / ".git").exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", url, str(dest)], check=True)
    if git("cat-file", "-t", commit, cwd=dest, check=False).strip() != "commit":
        git("fetch", "-q", "origin", cwd=dest)
    git("checkout", "-q", "--detach", commit, cwd=dest)
    return dest


@contextmanager
def worktree(repo: Path, commit: str):
    """A clean, disposable checkout of `commit`."""
    tmp = Path(tempfile.mkdtemp(prefix="tf-wt-"))
    wt = tmp / "wt"
    git("worktree", "add", "-q", "--detach", str(wt), commit, cwd=repo)
    try:
        yield wt
    finally:
        git("worktree", "remove", "--force", str(wt), cwd=repo, check=False)
        shutil.rmtree(tmp, ignore_errors=True)
        git("worktree", "prune", cwd=repo, check=False)


def apply_patch(wt: Path, patch: str) -> None:
    if not patch.strip():
        return
    git("apply", "--whitespace=nowarn", "-", cwd=wt, input=patch)


def diff(wt: Path, paths: list[str] | None = None) -> str:
    git("add", "-A", cwd=wt)
    out = git("diff", "--cached", "--binary", *(["--", *paths] if paths else []), cwd=wt)
    git("reset", "-q", cwd=wt)
    return out


def file_at(repo: Path, ref: str, path: str) -> str | None:
    res = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=repo,
                         capture_output=True, text=True)
    return res.stdout if res.returncode == 0 else None


def grep_ref(repo: Path, ref: str, pattern: str, paths: list[str]) -> list[str]:
    res = subprocess.run(["git", "grep", "-n", "-F", pattern, ref, "--", *paths],
                         cwd=repo, capture_output=True, text=True)
    return [l for l in res.stdout.splitlines() if l]


def log_grep(repo: Path, rng: str, pattern: str) -> list[str]:
    res = subprocess.run(["git", "log", "--oneline", "-i", f"--grep={pattern}", rng],
                         cwd=repo, capture_output=True, text=True)
    return [l for l in res.stdout.splitlines() if l]
