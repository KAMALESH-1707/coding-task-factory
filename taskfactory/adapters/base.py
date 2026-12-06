"""LanguageAdapter: the only place that knows how a repository builds and tests.

The pipeline talks to this interface alone, so a new ecosystem is one subclass.
Abstract contract (required by every adapter):
    detect_repo, install_dependencies, run_tests, parse_test_results,
    apply_mutation, generate_dockerfile
Pipeline-facing helpers (setup, dockerfile, generate_mutants, solve_sh, test_sh,
...) have working defaults built on that contract.
"""
from __future__ import annotations

import abc
import os
import re
import shlex
import subprocess
import textwrap
from pathlib import Path

from .. import mutation
from ..config import RepoConfig

ASSETS = Path(__file__).resolve().parent.parent / "assets"


class LanguageAdapter(abc.ABC):
    name = "base"
    language = "unknown"
    code_fence = "text"          # fence the tester must answer in
    framework = "the repository's test framework"
    test_ext = ""
    source_extensions: tuple[str, ...] | None = None   # None: any extension
    result_format = "generic"    # key into assets/result_parsers.PARSERS
    junit_glob = ""              # JUnit XML reports produced by the test run

    def __init__(self, cfg: RepoConfig, work: Path, repo: Path | None = None, **_):
        self.cfg, self.work, self.repo = cfg, Path(work).resolve(), repo

    # ------------------------------------------------------------ contract
    @classmethod
    @abc.abstractmethod
    def detect_repo(cls, path: Path) -> bool:
        """True when this adapter can drive the repository at `path`."""

    @abc.abstractmethod
    def install_dependencies(self, repo: Path | None = None) -> None:
        """Prepare a local runner able to execute the repository's tests."""

    @abc.abstractmethod
    def run_tests(self, wt: Path, targets: list[str] | None = None,
                  timeout: int = 600) -> dict:
        """Run tests in worktree `wt` -> {"results": {id: outcome}, "output", "exit_code"}."""

    @abc.abstractmethod
    def parse_test_results(self, output: str, wt: Path | None = None) -> dict:
        """Turn raw runner output (and any report files in `wt`) into {id: outcome}."""

    @abc.abstractmethod
    def apply_mutation(self, wt: Path, mutant, data: dict) -> dict:
        """Apply one mutant in place; return originals for mutation.restore()."""

    @abc.abstractmethod
    def generate_dockerfile(self) -> str:
        """Dockerfile that builds the repository at the recorded base commit."""

    # ------------------------------------------------------------ defaults
    def setup(self, repo: Path | None = None) -> None:          # pipeline name
        return self.install_dependencies(repo)

    def dockerfile(self) -> str:                                # package.py name
        return self.generate_dockerfile()

    def generate_mutants(self, patch: str, max_mutants: int, files: dict | None = None):
        return mutation.GenericTokenMutator(self.source_extensions).generate(patch, max_mutants)

    def is_equivalent(self, path: str, original: str, mutated: str) -> bool:
        return mutation.normalised(original) == mutation.normalised(mutated)

    def compile_check(self, wt: Path, files: list[str]) -> str | None:
        return None              # the test run itself is the build check

    def count_tests(self, code: str) -> int:
        return len(re.findall(r"\b(def test_\w+|func Test\w+|#\[test\]|@Test\b|"
                              r"(?:it|test)\s*\()", code))

    def prompt_hints(self) -> dict:
        return {"framework": self.framework, "fence": self.code_fence}

    def new_test_relpath(self, slug: str) -> str:
        return f"{self.cfg.test_dir}/tf_{slug.replace('-', '_')}{self.test_ext}"

    @property
    def workdir(self) -> str:
        return (self.cfg.docker or {}).get("workdir", "/app")

    def solve_sh(self) -> str:
        return textwrap.dedent(f"""\
            #!/bin/bash
            # Oracle: apply the reference implementation.
            set -euo pipefail
            cd {self.workdir}
            git apply --whitespace=nowarn /solution/solution.patch
            """)

    def test_assets(self) -> dict[str, Path]:
        return {"grade.py": ASSETS / "grade.py",
                "result_parsers.py": ASSETS / "result_parsers.py"}


class CommandAdapter(LanguageAdapter):
    """Adapter driven by shell commands (install / test) plus an output parser."""

    base_image = "debian:bookworm-slim"

    # subclasses fill these from the repository
    def default_install(self, repo: Path) -> str:
        return ""

    def default_test(self, repo: Path) -> str:
        return ""

    def targeted_test(self, targets: list[str]) -> str:
        return self.test_cmd

    # ------------------------------------------------------------ commands
    def _resolve(self, repo: Path | None) -> None:
        cmds = getattr(self.cfg, "commands", None) or {}
        repo = Path(repo or self.repo or ".")
        self.install_cmd = cmds.get("install") or (self.cfg.docker or {}).get("install") \
            or self.default_install(repo)
        self.test_cmd = cmds.get("test") or self.default_test(repo)
        self.image = cmds.get("base_image") or (self.cfg.docker or {}).get("base_image") \
            or self.base_image

    def install_dependencies(self, repo: Path | None = None) -> None:
        self._resolve(repo)
        if repo is not None and self.install_cmd and os.environ.get("TF_LOCAL_INSTALL", "1") != "0":
            subprocess.run(["bash", "-lc", self.install_cmd], cwd=repo, check=False,
                           capture_output=True, text=True, timeout=1800)

    def run_tests(self, wt: Path, targets: list[str] | None = None,
                  timeout: int = 600) -> dict:
        if not hasattr(self, "test_cmd"):
            self._resolve(wt)
        if not self.test_cmd:
            raise RuntimeError(f"{type(self).__name__}: no test command found; set "
                               "commands.test in the repo config")
        cmd = self.targeted_test(targets) if targets else self.test_cmd
        try:
            proc = subprocess.run(["bash", "-lc", cmd], cwd=wt, capture_output=True,
                                  text=True, timeout=timeout)
            out, code = proc.stdout + "\n" + proc.stderr, proc.returncode
        except subprocess.TimeoutExpired:
            out, code = "TIMEOUT", -1
        results = self.parse_test_results(out, wt)
        if not results and code in (0, 1):            # runner gave no per-test detail
            results = {"suite::all": "passed" if code == 0 else "failed"}
        return {"results": results, "output": out[-9000:], "exit_code": code}

    def parse_test_results(self, output: str, wt: Path | None = None) -> dict:
        from ..assets import result_parsers
        xmls = sorted(Path(wt).glob(self.junit_glob)) if (wt and self.junit_glob) else []
        return result_parsers.parse(self.result_format, output, xmls)

    def apply_mutation(self, wt: Path, mutant, data: dict) -> dict:
        return mutation.apply_mutant(wt, mutant, data)

    def generate_dockerfile(self) -> str:
        if not hasattr(self, "image"):
            self._resolve(self.repo)
        wd = self.workdir
        install = f"RUN {self.install_cmd}\n" if self.install_cmd else ""
        return textwrap.dedent(f"""\
            # Builds {self.cfg.name} at the recorded base commit ({self.language}).
            # Generated by Coding Task Factory - {type(self).__name__}.
            FROM {self.image}
            RUN (apt-get update && apt-get install -y --no-install-recommends git ca-certificates python3 \\
                 && rm -rf /var/lib/apt/lists/*) || true
            WORKDIR {wd}
            RUN git clone {self.cfg.repo_url} {wd} \\
             && git checkout -q {self.cfg.base_commit} \\
             && git config --global --add safe.directory {wd}
            """) + install

    def test_sh(self, new_test_files: list[str]) -> str:
        if not hasattr(self, "test_cmd"):
            self._resolve(self.repo)
        wd = self.workdir
        copies = "\n".join(f"mkdir -p {wd}/{Path(f).parent} && "
                           f"cp /tests/feature/{Path(f).name} {wd}/{f}" for f in new_test_files)
        xml = f"--xml-glob {shlex.quote(self.junit_glob)} " if self.junit_glob else ""
        return textwrap.dedent(f"""\
            #!/bin/bash
            # Verifier: restore original tests, add hidden feature tests, run, grade.
            set -u
            mkdir -p /logs/verifier
            cd {wd}
            git checkout -q {self.cfg.base_commit} -- {self.cfg.test_dir} 2>/dev/null || true
            git clean -fdq -- {self.cfg.test_dir}
            """) + copies + textwrap.dedent(f"""
            ( {self.test_cmd} ) > /logs/verifier/test_output.txt 2>&1
            python3 /tests/result_parsers.py --format {self.result_format} {xml}\\
              --root {wd} --input /logs/verifier/test_output.txt \\
              --out /logs/verifier/test_results.json
            python3 /tests/grade.py --report /logs/verifier/test_results.json \\
              --f2p /tests/fail_to_pass.json --p2p /tests/pass_to_pass.json \\
              --out /logs/verifier/reward.txt --details /logs/verifier/grade.json
            """)


def read_json(path: Path) -> dict:
    import json
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
