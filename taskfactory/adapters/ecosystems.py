"""Node.js, Go, Rust and Java adapters (command-driven, parsed output)."""
from __future__ import annotations

import re
import shlex
from pathlib import Path

from .base import CommandAdapter, read_json


class NodeJSAdapter(CommandAdapter):
    name = "nodejs"
    language = "javascript"
    code_fence = "javascript"
    framework = "the repository's JavaScript test runner"
    test_ext = ".test.js"
    source_extensions = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
    result_format = "jest"
    base_image = "node:22-bookworm-slim"

    @classmethod
    def detect_repo(cls, path: Path) -> bool:
        return (Path(path) / "package.json").exists()

    def __init__(self, cfg, work, repo=None, **kw):
        super().__init__(cfg, work, repo, **kw)
        if repo is not None:
            self._inspect(Path(repo))

    def _inspect(self, repo: Path) -> None:
        pkg = read_json(repo / "package.json")
        script = (pkg.get("scripts") or {}).get("test", "")
        deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
        self.runner = ("vitest" if "vitest" in script or "vitest" in deps else
                       "jest" if "jest" in script or "jest" in deps else
                       "node-test" if "node --test" in script else "npm")
        self.result_format = "tap" if self.runner in ("node-test",) else "jest"
        if (repo / "tsconfig.json").exists():
            self.code_fence, self.test_ext, self.language = "typescript", ".test.ts", "typescript"
        self.framework = {"vitest": "vitest", "jest": "jest",
                          "node-test": "node:test"}.get(self.runner, "the npm test script")

    def default_install(self, repo: Path) -> str:
        if (repo / "pnpm-lock.yaml").exists():
            return "corepack enable && pnpm install --frozen-lockfile"
        if (repo / "yarn.lock").exists():
            return "corepack enable && yarn install --frozen-lockfile"
        if (repo / "package-lock.json").exists():
            return "npm ci"
        return "npm install"

    def default_test(self, repo: Path) -> str:
        self._inspect(repo)
        return {"vitest": "npx vitest run --reporter=verbose",
                "jest": "npx jest --verbose --colors=false",
                "node-test": "node --test --test-reporter=tap"}.get(self.runner, "npm test")

    def targeted_test(self, targets: list[str]) -> str:
        files = " ".join(shlex.quote(t) for t in targets)
        if getattr(self, "runner", "") in ("vitest", "jest", "node-test"):
            return f"{self.test_cmd} {files}"
        return f"{self.test_cmd} -- {files}"


class GoAdapter(CommandAdapter):
    name = "go"
    language = "go"
    code_fence = "go"
    framework = "go test (package testing)"
    test_ext = "_test.go"
    source_extensions = (".go",)
    result_format = "go"
    base_image = "golang:1.23-bookworm"

    @classmethod
    def detect_repo(cls, path: Path) -> bool:
        return (Path(path) / "go.mod").exists()

    def _resolve(self, repo):
        super()._resolve(repo)
        gomod = Path(repo or self.repo or ".") / "go.mod"
        m = re.search(r"^go (\d+\.\d+)", gomod.read_text(), re.M) if gomod.exists() else None
        if m and not (getattr(self.cfg, "commands", None) or {}).get("base_image") \
                and not (self.cfg.docker or {}).get("base_image"):
            self.image = f"golang:{m.group(1)}-bookworm"

    def default_install(self, repo: Path) -> str:
        return "go mod download"

    def default_test(self, repo: Path) -> str:
        return "go test -v -count=1 ./..."

    def targeted_test(self, targets: list[str]) -> str:
        pkgs = sorted({"./" + (str(Path(t).parent) if str(Path(t).parent) != "." else "")
                       for t in targets})
        return "go test -v -count=1 " + " ".join(p.rstrip("/") or "." for p in pkgs)

    def new_test_relpath(self, slug: str) -> str:
        return f"{self.cfg.test_dir}/tf_{slug.replace('-', '_')}_test.go"


class RustAdapter(CommandAdapter):
    name = "rust"
    language = "rust"
    code_fence = "rust"
    framework = "cargo test"
    test_ext = ".rs"
    source_extensions = (".rs",)
    result_format = "cargo"
    base_image = "rust:1-slim-bookworm"

    @classmethod
    def detect_repo(cls, path: Path) -> bool:
        return (Path(path) / "Cargo.toml").exists()

    def default_install(self, repo: Path) -> str:
        return "cargo fetch && cargo build --tests"

    def default_test(self, repo: Path) -> str:
        return "cargo test --no-fail-fast -- --test-threads=1"

    def targeted_test(self, targets: list[str]) -> str:
        names = [Path(t).stem for t in targets if Path(t).parts[:1] == ("tests",)]
        sel = " ".join(f"--test {shlex.quote(n)}" for n in names)
        return f"cargo test --no-fail-fast {sel} -- --test-threads=1"

    def new_test_relpath(self, slug: str) -> str:
        return f"tests/tf_{slug.replace('-', '_')}.rs"


class JavaAdapter(CommandAdapter):
    name = "java"
    language = "java"
    code_fence = "java"
    framework = "JUnit"
    test_ext = ".java"
    source_extensions = (".java", ".kt")
    result_format = "maven"

    @classmethod
    def detect_repo(cls, path: Path) -> bool:
        p = Path(path)
        return any((p / f).exists() for f in ("pom.xml", "build.gradle", "build.gradle.kts"))

    def __init__(self, cfg, work, repo=None, **kw):
        super().__init__(cfg, work, repo, **kw)
        self.tool = "maven"
        if repo is not None and not (Path(repo) / "pom.xml").exists():
            self.tool = "gradle"
        self._tool_settings()

    def _tool_settings(self):
        if self.tool == "maven":
            self.base_image = "maven:3.9-eclipse-temurin-21"
            self.junit_glob = "**/target/surefire-reports/TEST-*.xml"
        else:
            self.base_image = "gradle:8-jdk21"
            self.junit_glob = "**/build/test-results/test/*.xml"

    def _gradle(self, repo: Path) -> str:
        return "./gradlew" if (repo / "gradlew").exists() else "gradle"

    def default_install(self, repo: Path) -> str:
        if (repo / "pom.xml").exists():
            return "mvn -q -B -DskipTests dependency:go-offline test-compile"
        return f"{self._gradle(repo)} testClasses --console=plain"

    def default_test(self, repo: Path) -> str:
        self.tool = "maven" if (repo / "pom.xml").exists() else "gradle"
        self._tool_settings()
        if self.tool == "maven":
            return "mvn -B test -Dsurefire.useFile=false"
        return f"{self._gradle(repo)} test --console=plain --continue"

    def targeted_test(self, targets: list[str]) -> str:
        classes = ",".join(Path(t).stem for t in targets)
        if self.tool == "maven":
            return f"{self.test_cmd} -Dtest={classes} -Dsurefire.failIfNoSpecifiedTests=false"
        return f"{self.test_cmd} " + " ".join(f"--tests {Path(t).stem}" for t in targets)

    def new_test_relpath(self, slug: str) -> str:
        cls = "Tf" + "".join(w.capitalize() for w in re.split(r"[-_]", slug)) + "Test"
        return f"{self.cfg.test_dir}/{cls}.java"
