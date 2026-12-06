"""Language adapters: detection, commands, result parsing, mutation, Docker
templates. Mocked file trees and mocked subprocess output; no network, no
toolchains needed."""
import dataclasses
import json
import subprocess
import types
from pathlib import Path

import pytest

from taskfactory import mutation
from taskfactory.adapters import (REGISTRY, GoAdapter, JavaAdapter, LanguageAdapter,
                                  NodeJSAdapter, PythonAdapter, RustAdapter,
                                  UniversalFallbackAdapter, detect_adapter_class, get_adapter)
from taskfactory.adapters.base import CommandAdapter
from taskfactory.adapters.universal import discover
from taskfactory.assets import result_parsers as rp
from taskfactory.config import RepoConfig

ROOT = Path(__file__).resolve().parent.parent
CLICK = RepoConfig.load(ROOT / "configs" / "click.yaml")


def cfg(adapter="auto", test_dir="test", **kw):
    return dataclasses.replace(CLICK, name="demo", adapter=adapter, test_dir=test_dir,
                               python={}, docker={"workdir": "/app"}, commands={}, **kw)


def tree(tmp_path, files: dict) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


def fake_run(monkeypatch, stdout, code=1):
    seen = []

    def run(cmd, **kw):
        seen.append(cmd)
        return types.SimpleNamespace(stdout=stdout, stderr="", returncode=code)
    monkeypatch.setattr(subprocess, "run", run)
    return seen


# ------------------------------------------------------------------ interface
def test_language_adapter_is_abstract():
    with pytest.raises(TypeError):
        LanguageAdapter(CLICK, Path("."))

    class Incomplete(LanguageAdapter):
        @classmethod
        def detect_repo(cls, path):
            return True
    with pytest.raises(TypeError):
        Incomplete(CLICK, Path("."))


def test_registry_priority_order():
    assert REGISTRY == [PythonAdapter, NodeJSAdapter, GoAdapter, RustAdapter, JavaAdapter,
                        UniversalFallbackAdapter]
    for cls in REGISTRY:
        assert not getattr(cls, "__abstractmethods__", None), cls


@pytest.mark.parametrize("files,expected", [
    ({"pyproject.toml": ""}, PythonAdapter),
    ({"package.json": "{}"}, NodeJSAdapter),
    ({"go.mod": "module x\n\ngo 1.22\n"}, GoAdapter),
    ({"Cargo.toml": "[package]"}, RustAdapter),
    ({"pom.xml": "<project/>"}, JavaAdapter),
    ({"build.gradle.kts": ""}, JavaAdapter),
    ({"CMakeLists.txt": "", "src/a.cpp": ""}, UniversalFallbackAdapter),
    ({"pyproject.toml": "", "package.json": "{}"}, PythonAdapter),     # priority wins
])
def test_detection(tmp_path, files, expected):
    assert detect_adapter_class(tree(tmp_path, files)) is expected


# ------------------------------------------------------------------ python (click)
def test_python_adapter_templates_unchanged_on_click():
    """The refactored adapter emits exactly what the accepted click tasks contain."""
    ad = get_adapter(CLICK, ROOT / "work")
    assert isinstance(ad, PythonAdapter) and ad.prompt_hints() == {}
    task = ROOT / "tasks" / "click-duration-param-type"
    assert ad.dockerfile() == (task / "environment" / "Dockerfile").read_text()
    assert ad.solve_sh() == (task / "solution" / "solve.sh").read_text()
    rel = ad.new_test_relpath("duration-param-type")
    assert ad.test_sh([rel]) == (task / "tests" / "test.sh").read_text()


def test_python_equivalence_and_mutants():
    ad = PythonAdapter(CLICK, Path("/tmp"))
    assert ad.is_equivalent("a.py", "def f(x: int):\n    return x\n", "def f(x):\n    return x\n")
    assert not ad.is_equivalent("a.py", "x = 1\n", "x = 2\n")
    patch = ("diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n@@ -1,1 +1,2 @@\n x = 1\n"
             "+y = x == 1\n")
    kinds = {m.kind for m, _ in ad.generate_mutants(patch, 5)}
    assert kinds == {"hunk-reversal", "operator"}


# ------------------------------------------------------------------ node.js
JEST_OUT = """\
PASS src/__tests__/duration.test.ts
  duration
    ✓ parses ms (3 ms)
    ✕ rejects negative values (2 ms)
    ○ skipped handles weeks
"""


def test_nodejs_vitest_repo(tmp_path, monkeypatch):
    repo = tree(tmp_path, {"package.json": json.dumps({"scripts": {"test": "vitest"},
                                                       "devDependencies": {"vitest": "2"}}),
                           "pnpm-lock.yaml": "", "tsconfig.json": "{}"})
    ad = NodeJSAdapter(cfg("nodejs"), tmp_path / "w", repo=repo)
    assert ad.default_install(repo) == "corepack enable && pnpm install --frozen-lockfile"
    assert ad.default_test(repo) == "npx vitest run --reporter=verbose"
    assert (ad.code_fence, ad.framework) == ("typescript", "vitest")
    assert ad.new_test_relpath("duration") == "test/tf_duration.test.ts"
    ad._resolve(repo)
    seen = fake_run(monkeypatch, JEST_OUT)
    r = ad.run_tests(repo, ["test/tf_duration.test.ts"])
    assert seen[0][-1].endswith("vitest run --reporter=verbose test/tf_duration.test.ts")
    assert r["results"] == {
        "src/__tests__/duration.test.ts::parses ms": "passed",
        "src/__tests__/duration.test.ts::rejects negative values": "failed",
        "src/__tests__/duration.test.ts::skipped handles weeks": "skipped"}


def test_nodejs_plain_npm_and_tap():
    assert rp.parse_tap("ok 1 - adds\nnot ok 2 - subtracts\nok 3 - later # SKIP no") == {
        "adds": "passed", "subtracts": "failed", "later": "skipped"}


# ------------------------------------------------------------------ go
GO_OUT = """\
=== RUN   TestParse
--- PASS: TestParse (0.00s)
=== RUN   TestParse/negative
    --- FAIL: TestParse/negative (0.00s)
--- SKIP: TestSlow (0.00s)
FAIL\texample.com/dur\t0.01s
"""


def test_go_adapter(tmp_path, monkeypatch):
    repo = tree(tmp_path, {"go.mod": "module example.com/dur\n\ngo 1.22\n"})
    ad = GoAdapter(cfg("go", test_dir="dur"), tmp_path / "w", repo=repo)
    ad._resolve(repo)
    assert ad.test_cmd == "go test -v -count=1 ./..."
    assert ad.image == "golang:1.22-bookworm"
    assert ad.targeted_test(["dur/tf_x_test.go"]) == "go test -v -count=1 ./dur"
    assert ad.new_test_relpath("x") == "dur/tf_x_test.go"
    fake_run(monkeypatch, GO_OUT)
    assert ad.run_tests(repo)["results"] == {"TestParse": "passed",
                                             "TestParse/negative": "failed",
                                             "TestSlow": "skipped"}


# ------------------------------------------------------------------ rust
CARGO_OUT = """\
running 3 tests
test duration::parses_ms ... ok
test duration::rejects_negative ... FAILED
test duration::weeks ... ignored
"""


def test_rust_adapter(tmp_path, monkeypatch):
    repo = tree(tmp_path, {"Cargo.toml": "[package]\nname='d'"})
    ad = RustAdapter(cfg("rust"), tmp_path / "w", repo=repo)
    ad._resolve(repo)
    assert ad.targeted_test(["tests/tf_x.rs"]).startswith("cargo test --no-fail-fast --test tf_x")
    fake_run(monkeypatch, CARGO_OUT)
    assert ad.run_tests(repo)["results"] == {"duration::parses_ms": "passed",
                                             "duration::rejects_negative": "failed",
                                             "duration::weeks": "skipped"}


# ------------------------------------------------------------------ java
SUREFIRE_XML = """<testsuite name="DurTest">
  <testcase classname="com.x.DurTest" name="parsesMs"/>
  <testcase classname="com.x.DurTest" name="rejectsNegative"><failure message="x"/></testcase>
  <testcase classname="com.x.DurTest" name="weeks"><skipped/></testcase>
</testsuite>"""


def test_java_maven_reads_junit_xml(tmp_path, monkeypatch):
    repo = tree(tmp_path, {"pom.xml": "<project/>",
                           "target/surefire-reports/TEST-com.x.DurTest.xml": SUREFIRE_XML})
    ad = JavaAdapter(cfg("java", test_dir="src/test/java"), tmp_path / "w", repo=repo)
    ad._resolve(repo)
    assert ad.test_cmd.startswith("mvn -B test") and ad.image.startswith("maven:")
    assert ad.new_test_relpath("option-conflicts") == "src/test/java/TfOptionConflictsTest.java"
    assert "-Dtest=TfXTest" in ad.targeted_test(["src/test/java/TfXTest.java"])
    fake_run(monkeypatch, "[INFO] BUILD FAILURE")
    assert ad.run_tests(repo)["results"] == {"com.x.DurTest::parsesMs": "passed",
                                             "com.x.DurTest::rejectsNegative": "failed",
                                             "com.x.DurTest::weeks": "skipped"}


def test_java_gradle(tmp_path):
    repo = tree(tmp_path, {"build.gradle": "", "gradlew": ""})
    ad = JavaAdapter(cfg("java"), tmp_path / "w", repo=repo)
    ad._resolve(repo)
    assert ad.test_cmd == "./gradlew test --console=plain --continue"
    assert ad.junit_glob.endswith("build/test-results/test/*.xml")


# ------------------------------------------------------------------ universal fallback
WORKFLOW = """\
name: ci
on: [push]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: sudo apt-get install -y cmake
      - run: |
          cmake -S . -B build
          cmake --build build
      - run: ctest --test-dir build --output-on-failure
"""
CTEST_OUT = """\
1/2 Test #1: value_test .......................   Passed    0.01 sec
2/2 Test #2: reader_test ......................***Failed    0.02 sec
"""


def test_universal_from_github_workflow(tmp_path, monkeypatch):
    repo = tree(tmp_path, {".github/workflows/ci.yml": WORKFLOW, "CMakeLists.txt": "",
                           "src/json.cpp": "", "include/json.h": "", "Makefile": "test:\n"})
    prof = discover(repo)
    assert prof.source == "ci" and prof.language == "cpp"
    assert prof.test_cmd == "ctest --test-dir build --output-on-failure"
    assert prof.install_cmd == ("apt-get install -y cmake && cmake -S . -B build && "
                                "cmake --build build")             # sudo stripped for Docker
    assert prof.base_image == "gcc:14"
    ad = UniversalFallbackAdapter(cfg("universal"), tmp_path / "w", repo=repo)
    ad._resolve(repo)
    assert ad.code_fence == "cpp"
    fake_run(monkeypatch, CTEST_OUT)
    assert ad.run_tests(repo)["results"] == {"value_test": "passed", "reader_test": "failed"}


def test_universal_makefile_then_justfile_then_dockerfile(tmp_path):
    a = tree(tmp_path / "a", {"Makefile": "all:\n\tcc x.c\n\ncheck:\n\t./run\n", "x.c": ""})
    p = discover(a)
    assert (p.source, p.test_cmd, p.install_cmd, p.language) == ("makefile", "make check",
                                                                 "make all", "c")
    b = tree(tmp_path / "b", {"justfile": "setup:\n  bundle\n\ntest:\n  rspec\n", "a.rb": ""})
    p = discover(b)
    assert (p.source, p.test_cmd, p.install_cmd, p.base_image) == ("justfile", "just test",
                                                                   "just setup", "ruby:3.3-slim")
    c = tree(tmp_path / "c", {"Dockerfile": "FROM php:8.3-cli\nRUN composer install\n"
                                            "RUN vendor/bin/phpunit\n", "a.php": ""})
    p = discover(c)
    assert (p.source, p.base_image, p.test_cmd) == ("dockerfile", "php:8.3-cli",
                                                    "vendor/bin/phpunit")


def test_universal_llm_profiler_hook(tmp_path):
    repo = tree(tmp_path, {"mix.exs": "", "lib/app.ex": "", "test/app_test.exs": ""})
    asked = []

    def profiler(file_tree):
        asked.append(file_tree)
        return {"language": "elixir", "install_cmd": "mix deps.get", "test_cmd": "mix test",
                "test_file_pattern": "test/**/*_test.exs", "base_image": "elixir:1.17-slim"}
    p = discover(repo, profiler)
    assert asked and "mix.exs" in asked[0]
    assert (p.source, p.test_cmd, p.language) == ("llm", "mix test", "elixir")
    ad = UniversalFallbackAdapter(cfg("universal"), tmp_path / "w", repo=repo, profiler=profiler)
    assert ad.new_test_relpath("x") == "test/tf_x_test.exs"


def test_unknown_repo_without_hints_asks_for_config(tmp_path):
    repo = tree(tmp_path, {"README": "hi"})
    ad = UniversalFallbackAdapter(cfg("universal"), tmp_path / "w", repo=repo)
    with pytest.raises(RuntimeError, match="commands.test"):
        ad.run_tests(repo)


# ------------------------------------------------------------------ generic mutation
C_PATCH = """\
diff --git a/src/clamp.c b/src/clamp.c
--- a/src/clamp.c
+++ b/src/clamp.c
@@ -1,3 +1,6 @@
 int clamp(int v, int lo, int hi) {
+    // limits are inclusive: lo <= v <= hi
+    if (v < lo && lo != 0) return lo;
+    if (v >= hi) return hi;
     return v;
 }
"""
C_FILE = """int clamp(int v, int lo, int hi) {
    // limits are inclusive: lo <= v <= hi
    if (v < lo && lo != 0) return lo;
    if (v >= hi) return hi;
    return v;
}
"""


def test_generic_token_mutator_on_c_source(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "clamp.c").write_text(C_FILE)
    muts = mutation.GenericTokenMutator().generate(C_PATCH, 8)
    assert muts[0][0].kind == "hunk-reversal"
    ops = [(m, d) for m, d in muts if m.kind == "operator"]
    labels = {m.description.split(" @")[0] for m, _ in ops}
    assert {"< -> <=", "&& -> ||", ">= -> >"} <= labels
    assert all(m.line != 2 for m, _ in ops)                     # comment never mutated
    m, d = ops[0]
    saved = mutation.apply_mutant(tmp_path, m, d)
    assert (tmp_path / "src/clamp.c").read_text() != C_FILE
    mutation.restore(tmp_path, saved)
    assert (tmp_path / "src/clamp.c").read_text() == C_FILE


def test_command_adapter_harbor_templates(tmp_path):
    repo = tree(tmp_path, {"go.mod": "module m\n\ngo 1.23\n"})
    ad = GoAdapter(cfg("go"), tmp_path / "w", repo=repo)
    ad._resolve(repo)
    df, ts = ad.dockerfile(), ad.test_sh(["test/tf_x_test.go"])
    assert CLICK.base_commit in df and "python3" in df and "go mod download" in df
    assert "result_parsers.py --format go" in ts and "grade.py" in ts
    assert set(ad.test_assets()) == {"grade.py", "result_parsers.py"}
    assert isinstance(ad, CommandAdapter)
