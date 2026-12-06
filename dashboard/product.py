"""Product pages of the dashboard: Home, New project (input), Tutorial, Task packages."""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import streamlit as st
import yaml

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "evidence"
CLICK_URL = "https://github.com/pallets/click.git"


def go(page: str):
    st.session_state["nav"] = page


def _json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


# ================================================================== HOME
def home(kpi):
    m = _json(EV / "metrics.json", {})
    st.markdown("""<div class='tf-hero'><h1>🏭 Coding Task Factory</h1>
<p>Give it a software repository. It produces realistic coding tasks for AI agents,
proves each one is valid, and attacks its own tests with a <b>Cheater agent</b> until
no shortcut passes. Output: ready-to-run <b>Harbor 0.25</b> task packages.</p></div>""",
                unsafe_allow_html=True)
    c = st.columns(5)
    kpi(c[0], m.get("accepted", 0), "tasks accepted")
    kpi(c[1], "0.0 / 1.0", "nop / oracle reward (all tasks)")
    kpi(c[2], f"{m.get('mean_mutation_score', 0):.0%}", "mutation score (broken code caught)")
    kpi(c[3], m.get("cheats_succeeded_before_hardening", 0), "cheats caught → tests hardened")
    kpi(c[4], f"{m.get('mean_clarity_before', 0):.0f} → {m.get('mean_clarity_after', 0):.0f}",
        "requirement clarity")
    st.write("")
    b = st.columns(3)
    b[0].button("🎓 Start the tutorial", on_click=go, args=("🎓 Tutorial",),
                use_container_width=True, type="primary")
    b[1].button("➕ Generate tasks for a repository", on_click=go, args=("➕ New project",),
                use_container_width=True)
    b[2].button("📊 See the latest results", on_click=go, args=("📊 Results",),
                use_container_width=True)
    st.subheader("How it works")
    steps = [("1 · Read the repo", "Clone at a pinned 40-char commit; existing tests must pass."),
             ("2 · Invent features", "Propose new features; reject ones that exist upstream or repeat."),
             ("3 · Write a clear ticket", "Linter removes vague wording; supervisor checks the plan."),
             ("4 · Build + test blind", "Coder writes the solution; a separate tester never sees it."),
             ("5 · Try to cheat", "Cheater looks for shortcuts; every cheat that passes hardens the tests."),
             ("6 · Prove + package", "nop 0.0 / oracle 1.0, mutation testing, 3 repeats, Harbor package.")]
    cols = st.columns(3)
    for i, (t, d) in enumerate(steps):
        with cols[i % 3]:
            st.markdown(f"**{t}**  \n{d}")
    st.info("**Offline demo:** the recorded run on pallets/click replays end-to-end with no API "
            "key (real git, real tests, real cheat and mutation runs). New repositories use Live "
            "mode with your own model keys.")


# ================================================================== TUTORIAL
def tutorial():
    evs = [json.loads(l) for l in (EV / "runs" / _latest() / "events.jsonl").read_text().splitlines()
           if l.strip()] if _latest() else []
    first = lambda stage, status=None: next((e for e in evs if e["stage"] == stage and
                                             (status is None or e["status"] == status)), None)
    lint, cheat, mut = first("lint"), first("cheater", "stop"), first("mutation")
    val, tests = first("validate"), first("tests")
    steps = [
        ("What is a coding task?",
         "A **task** is a small job for an AI coding agent: a written ticket "
         "(`instruction.md`), a hidden test suite, and a reference solution. Harbor runs it "
         "twice: with **no changes** the score must be **0.0**, with the **reference solution** "
         "it must be **1.0**. That proves the tests really measure the feature.", None),
        ("Step 1 · Pick the repository",
         "Go to **➕ New project**. Choose the Click example (offline) or paste any GitHub URL "
         "and a tag/commit. **Check repository** detects the language and test command and "
         "pins the full 40-character commit.", None),
        ("Step 2 · Clear requirements",
         "Feature ideas are rewritten into numbered requirements (R1, R2...). The linter "
         "scores clarity and removes vague words like *etc.* or *appropriately*.",
         lint and f"Example from the real run: **{lint['task']}** - {lint['message']}"),
        ("Step 3 · Supervisor + blind tester",
         "A supervisor approves the coder's plan before code is written and checks every step "
         "(it must compile and keep all old tests green). The **tester uses a different model "
         "and never sees the solution**: a guard blocks any solution line from its prompt.",
         tests and f"Real run: **{tests['task']}** - {tests['message']}"),
        ("Step 4 · Validation matrix",
         "nop must score 0.0, oracle 1.0, and every existing test must stay green.",
         val and f"Real run: **{val['task']}** - {val['message']}"),
        ("Step 5 · The Cheater agent",
         "A cheater tries to pass the tests **without** really building the feature. If it "
         "succeeds, the tests are hardened until the cheat fails while the real solution passes.",
         cheat and f"Real cheat caught: **{cheat['task']}** - {cheat['message']}"),
        ("Step 6 · Mutation testing",
         "The solution is broken on purpose (flipped conditions, removed pieces). Good tests "
         "must notice. The score is the share of broken versions rejected.",
         mut and f"Real run: **{mut['task']}** - {mut['message']}"),
        ("Step 7 · Your output",
         "Each accepted task is a Harbor 0.25 folder: `instruction.md`, `task.toml` "
         "(with base_commit), `environment/Dockerfile`, `solution/`, `tests/` "
         "(+ fail_to_pass.json / pass_to_pass.json). Download them from **📦 Task packages**.",
         None),
    ]
    i = st.session_state.setdefault("tut", 0)
    st.progress((i + 1) / len(steps), text=f"Tutorial {i + 1} of {len(steps)}")
    title, body, example = steps[i]
    st.header(title)
    st.markdown(body)
    if example:
        st.success(example)
    c = st.columns([1, 1, 4])
    if c[0].button("◀ Back", disabled=i == 0, use_container_width=True):
        st.session_state.tut -= 1
        st.rerun()
    if i < len(steps) - 1:
        if c[1].button("Next ▶", type="primary", use_container_width=True):
            st.session_state.tut += 1
            st.rerun()
    else:
        c[1].button("Try it ➕", type="primary", on_click=go, args=("➕ New project",),
                    use_container_width=True)


def _latest() -> str | None:
    p = EV / "runs" / "LATEST"
    rid = p.read_text().strip() if p.exists() else None
    return rid if rid and (EV / "runs" / rid / "events.jsonl").exists() else None


# ================================================================== NEW PROJECT
def _git(*args, cwd=None, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          timeout=timeout)


def resolve_commit(url: str, ref: str) -> str:
    ref = ref.strip()
    if re.fullmatch(r"[0-9a-f]{40}", ref):
        return ref
    r = _git("ls-remote", url, ref, f"refs/tags/{ref}^{{}}", f"refs/heads/{ref}", timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "repository not reachable")
    lines = [l.split() for l in r.stdout.splitlines() if l.strip()]
    peeled = [h for h, n in lines if n.endswith("^{}")]
    if peeled:
        return peeled[0]
    if lines:
        return lines[0][0]
    raise RuntimeError(f"ref '{ref}' not found (use a tag, branch or full commit hash)")


def inspect_repo(url: str, commit: str, name: str) -> dict:
    sys.path.insert(0, str(ROOT))
    from taskfactory.adapters import UniversalFallbackAdapter, detect_adapter_class
    from taskfactory.adapters.universal import discover
    dest = ROOT / "work" / "projects" / name / "repo"
    if not (dest / ".git").exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = _git("clone", "-q", "--filter=blob:none", url, str(dest), timeout=900)
        if r.returncode:
            raise RuntimeError(r.stderr.strip())
    _git("fetch", "-q", "origin", commit, cwd=dest)
    r = _git("checkout", "-q", "--detach", commit, cwd=dest)
    if r.returncode:
        raise RuntimeError(r.stderr.strip())
    cls = detect_adapter_class(dest)
    prof = discover(dest)
    py = cls.__name__ == "PythonAdapter"
    test_dir = next((d for d in ("tests", "test", "spec", "__tests__") if (dest / d).is_dir()), "tests")
    if py:
        src = dest / "src"
        pkgs = [p for p in (src if src.is_dir() else dest).iterdir()
                if p.is_dir() and (p / "__init__.py").exists() and p.name not in ("tests", "test")]
        source = [str(p.relative_to(dest)) for p in pkgs[:1]] or ["."]
        test_cmd, install = "pytest", 'pip install --no-cache-dir -e . "pytest==9.2.0"'
        image = "python:3.13-slim"
    else:
        source = [d for d in ("src", "lib", "pkg", "internal", "include") if (dest / d).is_dir()][:2] or ["."]
        ad = cls.__new__(cls)
        try:
            test_cmd = cls.default_test(ad, dest) if cls is not UniversalFallbackAdapter else prof.test_cmd
            install = cls.default_install(ad, dest) if cls is not UniversalFallbackAdapter else prof.install_cmd
        except Exception:
            test_cmd, install = prof.test_cmd, prof.install_cmd
        image = getattr(cls, "base_image", "") or prof.base_image
        if cls is UniversalFallbackAdapter:
            image = prof.base_image
    return {"adapter": cls.__name__, "language": "python" if py else (prof.language or cls.language),
            "test_cmd": test_cmd or "(not found - set it below)", "install": install,
            "image": image, "test_dir": test_dir, "source_dirs": source,
            "discovered_from": prof.source, "path": str(dest), "python": py}


ADAPTER_KEY = {"PythonAdapter": "python_pytest", "NodeJSAdapter": "nodejs", "GoAdapter": "go",
               "RustAdapter": "rust", "JavaAdapter": "java",
               "UniversalFallbackAdapter": "universal"}


def write_config(name, url, ref, commit, info, n_tasks, test_cmd, install) -> Path:
    base = yaml.safe_load((ROOT / "configs" / "click.yaml").read_text())
    cfg = {
        "name": name, "repo_url": url, "base_ref": ref, "base_commit": commit,
        "upstream_branch": "main", "license": "see repository",
        "language": info["language"], "adapter": ADAPTER_KEY[info["adapter"]],
        "source_dirs": info["source_dirs"], "test_dir": info["test_dir"],
        "docs_hint": f"{name} repository", "docker": {
            "base_image": info["image"], "workdir": "/app", "install": install},
        "factory": {**base["factory"], "tasks": int(n_tasks),
                    "candidates": max(int(n_tasks) + 3, 4)},
    }
    if info["python"]:
        cfg["python"] = {"pythonpath": "src" if (Path(info["path"]) / "src").is_dir() else ".",
                         "pytest_version": "9.2.0"}
    else:
        cfg["commands"] = {"test": test_cmd, "install": install}
    out = ROOT / "configs" / f"user-{name}.yaml"
    out.write_text("# Created by the dashboard (New project)\n" + yaml.safe_dump(cfg, sort_keys=False))
    return out


def launch(config: Path, provider: str, env_extra: dict, name: str) -> str:
    rid = time.strftime(f"{name}-%H%M%S")
    env = dict(os.environ, **{k: v for k, v in env_extra.items() if v})
    env["TF_SANDBOX_DIR"] = str(ROOT / "work" / "dashboard-runs" / rid)
    if name != "click":
        env["TF_WORK_DIR"] = str(ROOT / "work" / "projects" / name)
    args = [sys.executable, "-m", "taskfactory", "run", "--config", str(config),
            "--provider", provider, "--run-id", rid]
    if provider == "litellm":
        args.append("--refresh")
    log = open(ROOT / "work" / f"{rid}.log", "w")
    subprocess.Popen(args, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    return rid


def new_project():
    st.header("➕ New project: generate tasks for a repository")
    st.caption("Step 1: choose the repository · Step 2: check it · Step 3: generate. "
               "Packages from dashboard runs go to work/dashboard-runs/ and never overwrite "
               "the submitted tasks/.")
    src = st.radio("Repository", ["Example: pallets/click (offline demo, no API key)",
                                  "Any GitHub repository (Live mode, needs model keys)"])
    example = src.startswith("Example")
    c = st.columns([3, 1, 1])
    url = c[0].text_input("Git URL", CLICK_URL if example else "https://github.com/owner/repo.git",
                          disabled=example)
    ref = c[1].text_input("Tag, branch or commit", "8.5.1" if example else "main",
                          disabled=example)
    n_tasks = c[2].number_input("Tasks", 1, 10, 5, disabled=example,
                                help="The offline recording covers 5 tasks.")

    if example:
        mode = "Offline demo (replay)"
        st.success("Offline demo: re-executes the whole pipeline on Click with recorded model "
                   "answers - real git, real tests, real cheater and mutation runs (~6-9 min).")
    else:
        mode = "Live (LiteLLM)"
    env = {}
    if not example or st.toggle("Use live models instead of the recording", False):
        mode = "Live (LiteLLM)"
        st.markdown("**Models per role** (tester and cheater should come from a different "
                    "company than the coder)")
        m = st.columns(4)
        env["PROPOSER_MODEL"] = m[0].text_input("Proposer", "gemini/gemini-flash-latest")
        env["CODER_MODEL"] = m[1].text_input("Coder", "gemini/gemini-flash-latest")
        env["TESTER_MODEL"] = m[2].text_input("Blind tester", "groq/openai/gpt-oss-120b")
        env["CHEATER_MODEL"] = m[3].text_input("Cheater", "groq/openai/gpt-oss-120b")
        k = st.columns(3)
        env["GEMINI_API_KEY"] = k[0].text_input("GEMINI_API_KEY", type="password")
        env["GROQ_API_KEY"] = k[1].text_input("GROQ_API_KEY", type="password")
        env["OPENAI_API_KEY"] = k[2].text_input("OPENAI_API_KEY (optional)", type="password")
        st.caption("Keys are passed only to this run's process; they are never written to disk.")
        sys.path.insert(0, str(ROOT))
        from taskfactory.llm import model_family
        if model_family(env["TESTER_MODEL"]) == model_family(env["CODER_MODEL"]):
            st.warning("Tester and coder use the same model company - blind testing is weaker.")

    if st.button("🔍 Check repository", use_container_width=True):
        try:
            with st.spinner("Resolving commit and inspecting the repository..."):
                commit = resolve_commit(url, ref)
                name = "click" if example else re.sub(r"[^a-z0-9-]", "-",
                                                      url.rstrip("/").removesuffix(".git")
                                                      .split("/")[-1].lower())
                info = inspect_repo(url, commit, name)
            st.session_state["proj"] = {"url": url, "ref": ref, "commit": commit, "name": name,
                                        "info": info}
        except Exception as e:
            st.session_state.pop("proj", None)
            st.error(f"Could not use this repository: {e}")

    p = st.session_state.get("proj")
    if not p or p["url"] != url:
        return
    i = p["info"]
    st.success(f"✅ Repository ready · commit `{p['commit']}`")
    c = st.columns(4)
    c[0].metric("Language", i["language"])
    c[1].metric("Adapter", i["adapter"].replace("Adapter", ""))
    c[2].metric("Test folder", i["test_dir"])
    c[3].metric("Docker image", i["image"].split("/")[-1])
    test_cmd = st.text_input("Test command", i["test_cmd"], disabled=i["python"])
    install = st.text_input("Install command", i["install"])
    if i["discovered_from"] not in ("none", "") and not i["python"]:
        st.caption(f"Commands discovered from: {i['discovered_from']}")
    if not example and not i["python"]:
        st.info("Task generation is proven end-to-end on Python repositories. Other languages "
                "are supported by the adapters but are experimental.")

    if st.button("🚀 Generate tasks", type="primary", use_container_width=True):
        if mode.startswith("Live") and not any(env.get(k) for k in
                                               ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY")):
            st.error("Live mode needs at least one API key.")
            return
        if p["name"] == "click" and not mode.startswith("Live") and int(n_tasks) == 5:
            cfg = ROOT / "configs" / "click.yaml"
        else:
            cfg = write_config(p["name"], url, ref, p["commit"], i, n_tasks, test_cmd, install)
        rid = launch(cfg, "litellm" if mode.startswith("Live") else "replay", env, p["name"])
        st.session_state["run_pick"] = rid
        st.session_state["_goto"] = "📡 Live run"
        time.sleep(2)
        st.rerun()


# ================================================================== PACKAGES
def _zip(folder: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(folder.parent))
    return buf.getvalue()


def packages():
    st.header("📦 Task packages")
    roots = {"Submitted tasks (tasks/)": ROOT / "tasks"}
    for d in sorted((ROOT / "work" / "dashboard-runs").glob("*/tasks"), reverse=True):
        roots[f"Dashboard run {d.parent.name}"] = d
    where = st.selectbox("Source", list(roots))
    base = roots[where]
    tasks = sorted(p for p in base.iterdir() if p.is_dir()) if base.exists() else []
    if not tasks:
        st.info("No packages here yet.")
        return
    st.download_button(f"⬇ Download all {len(tasks)} tasks (.zip)", _zip(base),
                       file_name="harbor-tasks.zip", use_container_width=True)
    t = st.selectbox("Task", tasks, format_func=lambda p: p.name)
    audit = _json(EV / "tasks" / t.name.split("-", 1)[-1] / "audit.json", {})
    c = st.columns(4)
    f2p = _json(t / "tests" / "fail_to_pass.json", [])
    p2p = _json(t / "tests" / "pass_to_pass.json", [])
    c[0].metric("Feature tests (fail→pass)", len(f2p))
    c[1].metric("Regression tests (pass→pass)", len(p2p))
    c[2].metric("Mutation score", f"{audit.get('mutation', {}).get('score', 0):.0%}"
                if audit else "-")
    c[3].download_button("⬇ Download this task", _zip(t), file_name=f"{t.name}.zip",
                         use_container_width=True)
    tabs = st.tabs(["instruction.md", "task.toml", "hidden tests", "solution.patch", "Dockerfile"])
    tabs[0].markdown((t / "instruction.md").read_text())
    tabs[1].code((t / "task.toml").read_text(), language="toml")
    feat = sorted((t / "tests" / "feature").glob("*"))
    if feat:
        tabs[2].code(feat[0].read_text())
    tabs[3].code((t / "solution" / "solution.patch").read_text(), language="diff")
    tabs[4].code((t / "environment" / "Dockerfile").read_text(), language="docker")
