"""Python / pytest adapter (pallets/click)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import textwrap
import venv
from pathlib import Path

from .. import mutation
from ..config import RepoConfig
from .base import ASSETS, LanguageAdapter


class PythonAdapter(LanguageAdapter):
    """pytest runner in a dedicated venv; code under test imported from the worktree.
    Behaviour on pallets/click is unchanged from the original PythonPytestAdapter."""
    name = "python"
    language = "python"
    code_fence = "python"
    framework = "pytest"
    test_ext = ".py"
    source_extensions = (".py",)
    result_format = "pytest-json"

    def __init__(self, cfg: RepoConfig, work: Path, repo: Path | None = None, **_):
        super().__init__(cfg, work, repo)
        self.venv = (Path(work) / "runner-venv").resolve()

    @classmethod
    def detect_repo(cls, path: Path) -> bool:
        path = Path(path)
        return any((path / f).exists() for f in
                   ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "tox.ini"))

    # ---------- environment ----------
    def install_dependencies(self, repo: Path | None = None) -> None:
        py = self.venv / "bin" / "python"
        if not py.exists():
            venv.create(self.venv, with_pip=True)
        ver = self.cfg.python["pytest_version"]
        chk = subprocess.run([str(py), "-c", "import pytest;print(pytest.__version__)"],
                             capture_output=True, text=True)
        if chk.stdout.strip() != ver:
            subprocess.run([str(py), "-m", "pip", "install", "-q", f"pytest=={ver}"],
                           check=True)
        # Package metadata (some test suites read importlib.metadata). Code under
        # test is always imported from the worktree via PYTHONPATH.
        pkg = Path(self.cfg.source_dirs[0]).name
        has = subprocess.run([str(py), "-c", f"import importlib.metadata as m;m.version('{pkg}')"],
                             capture_output=True)
        if has.returncode and repo is not None:
            subprocess.run([str(py), "-m", "pip", "install", "-q", "--no-deps", str(repo)],
                           check=True)

    @property
    def python(self) -> str:
        return str(self.venv / "bin" / "python")

    # ---------- test execution ----------
    def run_tests(self, wt: Path, targets: list[str] | None = None,
                  timeout: int = 600) -> dict:
        """Run pytest in worktree `wt`; return {"results": {nodeid: outcome}, ...}."""
        report = Path(tempfile.mkstemp(suffix=".json")[1])
        env = dict(os.environ)
        env.update({
            "PYTHONPATH": os.pathsep.join([str(ASSETS), str(wt / self.cfg.python["pythonpath"])]),
            "TF_REPORT": str(report),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONHASHSEED": "0",
        })
        env.pop("PYTEST_ADDOPTS", None)
        cmd = [self.python, "-m", "pytest", "-p", "no:cacheprovider", "-p",
               "tf_report_plugin", "-q", *(targets or [self.cfg.test_dir])]
        try:
            proc = subprocess.run(cmd, cwd=wt, env=env, capture_output=True, text=True,
                                  timeout=timeout)
            out, code = proc.stdout[-6000:] + proc.stderr[-3000:], proc.returncode
        except subprocess.TimeoutExpired:
            out, code = "TIMEOUT", -1
        results = self.parse_test_results(report.read_text() if report.exists() else "")
        report.unlink(missing_ok=True)
        return {"results": results, "output": out, "exit_code": code}

    def compile_check(self, wt: Path, files: list[str]) -> str | None:
        py_files = [f for f in files if f.endswith(".py") and (wt / f).exists()]
        if not py_files:
            return None
        proc = subprocess.run([self.python, "-m", "py_compile", *py_files], cwd=wt,
                              capture_output=True, text=True)
        if proc.returncode:
            return proc.stderr[-3000:]
        env = dict(os.environ, PYTHONPATH=str(wt / self.cfg.python["pythonpath"]))
        pkg = Path(self.cfg.source_dirs[0]).name
        proc = subprocess.run([self.python, "-c", f"import {pkg}"], cwd=wt, env=env,
                              capture_output=True, text=True)
        return proc.stderr[-3000:] if proc.returncode else None

    def new_test_relpath(self, slug: str) -> str:
        return f"{self.cfg.test_dir}/test_tf_{slug.replace('-', '_')}.py"


    # ---------- contract: results + mutation ----------
    def parse_test_results(self, output: str, wt: Path | None = None) -> dict:
        """`output` is the JSON written by assets/tf_report_plugin.py."""
        try:
            return json.loads(output or "{}")
        except json.JSONDecodeError:
            return {}

    def generate_mutants(self, patch: str, max_mutants: int, files: dict | None = None):
        return mutation.generate(patch, max_mutants, files)       # docstring-aware

    def apply_mutation(self, wt: Path, mutant, data: dict) -> dict:
        return mutation.apply_mutant(wt, mutant, data)

    def is_equivalent(self, path: str, original: str, mutated: str) -> bool:
        if not path.endswith(".py"):
            return super().is_equivalent(path, original, mutated)
        a, b = mutation.runtime_signature(mutated), mutation.runtime_signature(original)
        return a is not None and a == b

    def count_tests(self, code: str) -> int:
        return len(re.findall(r"^def test_", code, re.M))

    def prompt_hints(self) -> dict:
        return {}            # default prompt text: keeps the recorded click cache valid

    # ---------- Harbor templates ----------
    def generate_dockerfile(self) -> str:
        d = self.cfg.docker
        return textwrap.dedent(f"""\
            # Builds {self.cfg.name} at the recorded base commit. Generated by Coding Task Factory.
            FROM {d['base_image']}
            RUN apt-get update \\
             && apt-get install -y --no-install-recommends git ca-certificates less \\
             && rm -rf /var/lib/apt/lists/*
            WORKDIR {d['workdir']}
            RUN git clone {self.cfg.repo_url} {d['workdir']} \\
             && git checkout -q {self.cfg.base_commit} \\
             && git config --global --add safe.directory {d['workdir']}
            RUN {d['install']}
            ENV PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10
            """)

    def solve_sh(self) -> str:
        wd = self.cfg.docker["workdir"]
        return textwrap.dedent(f"""\
            #!/bin/bash
            # Oracle: apply the reference implementation.
            set -euo pipefail
            cd {wd}
            git apply --whitespace=nowarn /solution/solution.patch
            """)

    def test_sh(self, new_test_files: list[str]) -> str:
        wd = self.cfg.docker["workdir"]
        copies = "\n".join(f"cp /tests/feature/{Path(f).name} {wd}/{f}" for f in new_test_files)
        return textwrap.dedent(f"""\
            #!/bin/bash
            # Verifier: restore original tests, add hidden feature tests, run, grade.
            set -u
            mkdir -p /logs/verifier
            cd {wd}
            # Anti-tamper: any edits the agent made to existing tests are discarded.
            git checkout -q {self.cfg.base_commit} -- {self.cfg.test_dir}
            git clean -fdq -- {self.cfg.test_dir}
            """) + copies + textwrap.dedent(f"""
            export PYTHONPATH=/tests${{PYTHONPATH:+:$PYTHONPATH}}
            export TF_REPORT=/logs/verifier/test_results.json
            python -m pytest -p no:cacheprovider -p tf_report_plugin -q {self.cfg.test_dir} \\
              > /logs/verifier/pytest_output.txt 2>&1
            python /tests/grade.py --report "$TF_REPORT" \\
              --f2p /tests/fail_to_pass.json --p2p /tests/pass_to_pass.json \\
              --out /logs/verifier/reward.txt --details /logs/verifier/grade.json
            """)

    def test_assets(self) -> dict[str, Path]:
        return {"grade.py": ASSETS / "grade.py",
                "tf_report_plugin.py": ASSETS / "tf_report_plugin.py"}


PythonPytestAdapter = PythonAdapter    # backward-compatible name
