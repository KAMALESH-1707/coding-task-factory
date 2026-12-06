"""UniversalFallbackAdapter: any other repository (C/C++, Ruby, PHP, C#, Elixir,
monorepos...). Build and test commands are discovered, in priority order, from
  1. .github/workflows/*.yml   (test commands in CI steps)
  2. Makefile / justfile        (test / check targets)
  3. Dockerfile / docker-compose.yml
  4. an optional LLM profiler   (cached in the replay layer like every model call)
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from .base import CommandAdapter

TEST_RE = re.compile(r"\b(test|tests|check|spec|ctest|phpunit|rspec)\b", re.I)
NOT_TEST_RE = re.compile(r"\b(apt-get|apt|brew|choco|pip|pip3|gem install|npm (ci|install)|"
                         r"composer install|upload|codecov|coveralls)\b", re.I)
INSTALL_RE = re.compile(r"\b(install|cmake|configure|build|setup|restore|deps\.get|bundle|"
                        r"composer|autogen|meson|pip)\b", re.I)
NOISE_RE = re.compile(r"^\s*(echo|#|cd\s|export\s|set\s|if\s|fi\b|then\b|else\b|done\b)")

LANG_BY_EXT = {
    ".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp",
    ".rb": "ruby", ".php": "php", ".cs": "csharp", ".ex": "elixir", ".exs": "elixir",
    ".swift": "swift", ".scala": "scala", ".kt": "kotlin", ".lua": "lua", ".zig": "zig",
    ".hs": "haskell", ".ml": "ocaml", ".dart": "dart", ".r": "r", ".jl": "julia",
    ".pl": "perl", ".py": "python", ".js": "javascript", ".ts": "typescript", ".go": "go",
    ".rs": "rust", ".java": "java",
}
LANG_DEFAULTS = {   # base image, test file pattern, code fence
    "c": ("gcc:14", "test/test_*.c", "c"),
    "cpp": ("gcc:14", "test/*_test.cpp", "cpp"),
    "ruby": ("ruby:3.3-slim", "spec/**/*_spec.rb", "ruby"),
    "php": ("php:8.3-cli", "tests/**/*Test.php", "php"),
    "csharp": ("mcr.microsoft.com/dotnet/sdk:8.0", "**/*Tests.cs", "csharp"),
    "elixir": ("elixir:1.17-slim", "test/**/*_test.exs", "elixir"),
}


@dataclass
class RepoProfile:
    language: str = "unknown"
    install_cmd: str = ""
    test_cmd: str = ""
    test_file_pattern: str = ""
    base_image: str = ""
    source: str = "none"            # ci | makefile | justfile | dockerfile | compose | llm

    def to_dict(self) -> dict:
        return asdict(self)


def detect_language(repo: Path, limit: int = 5000) -> str:
    counts: Counter = Counter()
    for i, p in enumerate(repo.rglob("*")):
        if i > limit:
            break
        if p.is_file() and ".git" not in p.parts and "node_modules" not in p.parts:
            lang = LANG_BY_EXT.get(p.suffix.lower())
            if lang:
                counts[lang] += 1
    if counts.get("cpp") and counts.get("c"):          # headers count as C; merge
        counts["cpp"] += counts.pop("c")
    return counts.most_common(1)[0][0] if counts else "unknown"


def _run_lines(value) -> list[str]:
    if not isinstance(value, str):
        return []
    lines, buf = [], ""
    for raw in value.splitlines():
        line = raw.rstrip()
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        lines.append(re.sub(r"^sudo\s+(-E\s+)?", "", (buf + line).strip()))
        buf = ""
    return [l for l in lines if l and not NOISE_RE.match(l)]


def from_ci(repo: Path) -> RepoProfile | None:
    wf = repo / ".github" / "workflows"
    if not wf.is_dir():
        return None
    install, test = [], []
    for f in sorted([*wf.glob("*.yml"), *wf.glob("*.yaml")]):
        try:
            doc = yaml.safe_load(f.read_text()) or {}
        except yaml.YAMLError:
            continue
        for job in (doc.get("jobs") or {}).values():
            for step in (job or {}).get("steps") or []:
                for line in _run_lines((step or {}).get("run")):
                    if TEST_RE.search(line) and not NOT_TEST_RE.search(line) and not test:
                        test.append(line)
                    elif INSTALL_RE.search(line) and not test:
                        install.append(line)
        if test:
            break
    if not test:
        return None
    return RepoProfile(install_cmd=" && ".join(dict.fromkeys(install)), test_cmd=test[0],
                       source="ci")


def from_make(repo: Path) -> RepoProfile | None:
    for name in ("Makefile", "GNUmakefile", "makefile"):
        f = repo / name
        if f.exists():
            text = f.read_text(errors="ignore")
            t = re.search(r"^(test|check|tests)\s*:", text, re.M)
            if t:
                b = re.search(r"^(all|build|deps)\s*:", text, re.M)
                return RepoProfile(install_cmd=f"make {b.group(1)}" if b else "",
                                   test_cmd=f"make {t.group(1)}", source="makefile")
    for name in ("justfile", "Justfile", ".justfile"):
        f = repo / name
        if f.exists():
            text = f.read_text(errors="ignore")
            t = re.search(r"^(test|check)\b[^\n]*:", text, re.M)
            if t:
                b = re.search(r"^(build|setup|deps)\b[^\n]*:", text, re.M)
                return RepoProfile(install_cmd=f"just {b.group(1)}" if b else "",
                                   test_cmd=f"just {t.group(1)}", source="justfile")
    return None


def from_docker(repo: Path) -> RepoProfile | None:
    prof = None
    df = repo / "Dockerfile"
    if df.exists():
        text = df.read_text(errors="ignore")
        base = re.findall(r"^FROM\s+(\S+)", text, re.M | re.I)
        runs = [r.strip() for r in re.findall(r"^RUN\s+(.+)$", text, re.M | re.I)]
        tests = [r for r in runs if TEST_RE.search(r) and not NOT_TEST_RE.search(r)]
        prof = RepoProfile(base_image=base[-1] if base else "",
                           install_cmd=" && ".join(r for r in runs if r not in tests),
                           test_cmd=tests[0] if tests else "", source="dockerfile")
    for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
        f = repo / name
        if f.exists():
            try:
                doc = yaml.safe_load(f.read_text()) or {}
            except yaml.YAMLError:
                continue
            for svc in (doc.get("services") or {}).values():
                cmd = (svc or {}).get("command")
                cmd = " ".join(cmd) if isinstance(cmd, list) else cmd
                if isinstance(cmd, str) and TEST_RE.search(cmd) and not (prof and prof.test_cmd):
                    prof = prof or RepoProfile()
                    prof.test_cmd, prof.source = cmd, "compose"
                    prof.base_image = prof.base_image or (svc or {}).get("image", "")
    return prof if prof and prof.test_cmd else None


def file_tree(repo: Path, depth: int = 2, limit: int = 300) -> str:
    out = []
    for p in sorted(repo.rglob("*")):
        rel = p.relative_to(repo)
        if len(rel.parts) > depth or ".git" in rel.parts or "node_modules" in rel.parts:
            continue
        out.append(("  " * (len(rel.parts) - 1)) + rel.name + ("/" if p.is_dir() else ""))
        if len(out) >= limit:
            break
    return "\n".join(out)


def discover(repo: Path, profiler=None) -> RepoProfile:
    repo = Path(repo)
    lang = detect_language(repo)
    prof = from_ci(repo) or from_make(repo) or from_docker(repo)
    if (prof is None or not prof.test_cmd) and profiler is not None:
        data = profiler(file_tree(repo)) or {}
        prof = RepoProfile(**{k: str(v) for k, v in data.items()
                              if k in RepoProfile.__dataclass_fields__ and k != "source"},
                           source="llm")
    prof = prof or RepoProfile()
    if prof.language in ("", "unknown"):
        prof.language = lang
    image, pattern, _ = LANG_DEFAULTS.get(prof.language, ("debian:bookworm-slim", "", "text"))
    prof.base_image = prof.base_image or image
    prof.test_file_pattern = prof.test_file_pattern or pattern
    return prof


class UniversalFallbackAdapter(CommandAdapter):
    name = "universal"
    result_format = "generic"
    junit_glob = "**/*junit*.xml"

    @classmethod
    def detect_repo(cls, path: Path) -> bool:
        return True                       # last in the registry: accepts anything

    def __init__(self, cfg, work, repo=None, profiler=None, **kw):
        super().__init__(cfg, work, repo, **kw)
        self.profiler = profiler
        self.profile = discover(Path(repo), profiler) if repo is not None else RepoProfile()
        self._apply_profile()

    def _apply_profile(self):
        p = self.profile
        self.language = p.language
        self.base_image = p.base_image or self.base_image
        self.code_fence = LANG_DEFAULTS.get(p.language, ("", "", p.language or "text"))[2]
        self.framework = f"the repository's existing test setup (run with `{p.test_cmd}`)" \
            if p.test_cmd else "the repository's test framework"

    def default_install(self, repo: Path) -> str:
        return self.profile.install_cmd

    def default_test(self, repo: Path) -> str:
        return self.profile.test_cmd

    def new_test_relpath(self, slug: str) -> str:
        pat = self.profile.test_file_pattern
        stem = f"tf_{slug.replace('-', '_')}"
        if pat and "*" in pat:
            folder = pat.split("*")[0].rstrip("/") or self.cfg.test_dir
            suffix = pat.rsplit("*", 1)[1]
            return f"{folder}/{stem}{suffix}"
        return f"{self.cfg.test_dir}/{stem}"
