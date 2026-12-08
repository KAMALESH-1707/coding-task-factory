"""Onboarding a new repository from the dashboard (or a script).

    resolve_ref(url, ref)        -> (40-char commit, default branch)
    probe(url, commit, dest)     -> shallow checkout of exactly that commit
    inspect_repo(path)           -> detected adapter, language, test command, dirs
    build_config(...)            -> config dict, write_config() -> configs/<name>.yaml
    launch(...)                  -> starts the pipeline in the background
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

from .config import ROOT

SHA = re.compile(r"^[0-9a-f]{40}$")
KEY_ENV = {"gemini": "GEMINI_API_KEY", "openrouter": "OPENROUTER_API_KEY",
           "groq": "GROQ_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY",
           "mistral": "MISTRAL_API_KEY", "deepseek": "DEEPSEEK_API_KEY"}
DEMO_URLS = {"https://github.com/pallets/click", "https://github.com/pallets/click.git"}


class OnboardError(RuntimeError):
    pass


def _git(*args, cwd=None, timeout=180) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise OnboardError((p.stderr or p.stdout).strip()[-600:] or f"git {args[0]} failed")
    return p.stdout


def normalise_url(url: str) -> str:
    url = url.strip().rstrip("/")
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?$", url)
    if m:
        return f"https://github.com/{m.group(1)}/{m.group(2)}.git"
    m = re.match(r"^([\w.-]+)/([\w.-]+)$", url)           # owner/repo shorthand
    if m:
        return f"https://github.com/{m.group(1)}/{m.group(2)}.git"
    if url.startswith(("https://", "git@", "file://", "/")):
        return url
    raise OnboardError("Enter a GitHub URL like https://github.com/owner/repo or owner/repo")


def repo_name(url: str) -> str:
    stem = url.rstrip("/").split("/")[-1].removesuffix(".git")
    return re.sub(r"[^a-z0-9-]+", "-", stem.lower()).strip("-") or "repo"


def resolve_ref(url: str, ref: str = "") -> tuple[str, str]:
    """Return (full commit hash, default branch). `ref` may be a tag, branch,
    full commit hash or empty (= default branch head)."""
    out = _git("ls-remote", "--symref", url, "HEAD")
    m = re.search(r"ref: refs/heads/(\S+)\s+HEAD", out)
    default = m.group(1) if m else "main"
    ref = (ref or "").strip()
    if SHA.match(ref):
        return ref, default
    if not ref:
        sha = out.split()[-2] if out.strip() else ""
        line = [l for l in out.splitlines() if l.endswith("\tHEAD") and not l.startswith("ref:")]
        sha = line[0].split()[0] if line else sha
        if not SHA.match(sha):
            raise OnboardError("could not resolve the default branch head")
        return sha, default
    refs = {}
    for line in _git("ls-remote", url, ref, f"refs/tags/{ref}^{{}}").splitlines():
        h, name = line.split("\t")
        refs[name] = h
    for name in (f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}", f"refs/heads/{ref}"):
        if name in refs:
            return refs[name], default
    if len(ref) >= 7 and re.match(r"^[0-9a-f]+$", ref):
        raise OnboardError("short commit hashes cannot be resolved remotely; paste the full "
                           "40-character hash")
    raise OnboardError(f"'{ref}' is not a tag, branch or commit of {url}")


def probe(url: str, commit: str, dest: Path) -> Path:
    """Fetch exactly `commit` (depth 1) into `dest`."""
    dest = Path(dest)
    if (dest / ".git").exists():
        try:
            if _git("rev-parse", "HEAD", cwd=dest).strip() == commit:
                return dest
        except OnboardError:
            pass
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    _git("init", "-q", cwd=dest)
    _git("remote", "add", "origin", url, cwd=dest)
    _git("fetch", "-q", "--depth", "1", "origin", commit, cwd=dest, timeout=600)
    _git("checkout", "-q", "FETCH_HEAD", cwd=dest)
    return dest


def _python_layout(repo: Path) -> tuple[list[str], str]:
    src = repo / "src"
    if src.is_dir():
        pkgs = sorted(p.name for p in src.iterdir() if (p / "__init__.py").exists())
        if pkgs:
            return [f"src/{pkgs[0]}"], "src"
    skip = {"tests", "test", "testing", "docs", "doc", "examples", "scripts", "benchmarks"}
    pkgs = sorted(p.name for p in repo.iterdir()
                  if p.is_dir() and p.name not in skip and (p / "__init__.py").exists())
    if pkgs:
        return [pkgs[0]], "."
    return ["."], "."


def _test_dir(repo: Path, default: str) -> str:
    for d in ("tests", "test", "testing", "spec", "src/test/java", "__tests__"):
        if (repo / d).is_dir():
            return d
    return default


def inspect_repo(repo: Path) -> dict:
    """What the factory would do with this checkout (no model calls)."""
    from .adapters import detect_adapter_class
    from .adapters.universal import discover
    repo = Path(repo)
    cls = detect_adapter_class(repo)
    info = {"adapter_class": cls.__name__, "adapter": cls.name, "language": cls.language,
            "test_cmd": "", "install_cmd": "", "source_dirs": ["."], "test_dir": "tests",
            "pythonpath": ".", "detected_from": "build files", "supported_end_to_end":
            cls.name == "python"}
    if cls.name == "python":
        info["source_dirs"], info["pythonpath"] = _python_layout(repo)
        info["test_dir"] = _test_dir(repo, "tests")
        info["test_cmd"] = f"pytest {info['test_dir']}"
        info["install_cmd"] = 'pip install -e . "pytest==9.2.0"'
    elif cls.name == "universal":
        prof = discover(repo)
        info.update(language=prof.language, test_cmd=prof.test_cmd,
                    install_cmd=prof.install_cmd, detected_from=prof.source,
                    test_dir=_test_dir(repo, "tests"), base_image=prof.base_image)
    else:
        ad = cls(_dummy_cfg(), ROOT / "work", repo=repo)
        info.update(language=ad.language, test_cmd=ad.default_test(repo),
                    install_cmd=ad.default_install(repo),
                    test_dir=_test_dir(repo, "test"))
    if cls.name != "python":
        src = [d for d in ("src", "lib", "pkg", "internal", "include") if (repo / d).is_dir()]
        info["source_dirs"] = src or ["."]
    return info


def _dummy_cfg():
    from .config import RepoConfig
    return RepoConfig(name="probe", repo_url="", base_ref="", base_commit="0" * 40,
                      upstream_branch="main", license="", language="", adapter="auto",
                      source_dirs=["."], test_dir="tests", docs_hint="",
                      docker={"workdir": "/app"}, factory={})


def build_config(url: str, ref: str, commit: str, default_branch: str, info: dict,
                 tasks: int = 5) -> dict:
    base = yaml.safe_load((ROOT / "configs" / "click.yaml").read_text())
    factory = dict(base["factory"])
    factory["tasks"] = int(tasks)
    factory["candidates"] = max(int(tasks) + 3, factory["candidates"])
    cfg = {"name": repo_name(url), "repo_url": url, "base_ref": ref or default_branch,
           "base_commit": commit, "upstream_branch": default_branch,
           "license": "see repository", "language": info["language"],
           "adapter": "python_pytest" if info["adapter"] == "python" else info["adapter"],
           "source_dirs": info["source_dirs"], "test_dir": info["test_dir"],
           "docs_hint": f"{repo_name(url)} ({info['language']}) repository.",
           "docker": {"workdir": "/app"}, "factory": factory}
    if info["adapter"] == "python":
        cfg["python"] = {"pythonpath": info["pythonpath"], "pytest_version": "9.2.0"}
        cfg["docker"].update(base_image="python:3.13-slim",
                             install='pip install --no-cache-dir --retries 10 --timeout 120 -e . "pytest==9.2.0"')
    else:
        cfg["commands"] = {k: v for k, v in (("install", info.get("install_cmd")),
                                             ("test", info.get("test_cmd")),
                                             ("base_image", info.get("base_image"))) if v}
    return cfg


def write_config(cfg: dict) -> Path:
    path = ROOT / "configs" / f"{cfg['name']}-{cfg['base_commit'][:7]}.yaml"
    path.write_text("# Generated by the Coding Task Factory dashboard.\n"
                    + yaml.safe_dump(cfg, sort_keys=False))
    return path


def is_demo(url: str, commit: str) -> bool:
    demo = yaml.safe_load((ROOT / "configs" / "click.yaml").read_text())
    return url.rstrip("/").removesuffix(".git") + ".git" == demo["repo_url"] and \
        commit == demo["base_commit"]


def launch(config: Path, provider: str, run_id: str | None = None,
           env_extra: dict | None = None) -> str:
    """Start the pipeline in the background; console output -> runs/<id>/console.log.
    API keys are passed through the child environment only (never written to disk)."""
    run_id = run_id or time.strftime(f"{'demo' if provider == 'replay' else 'live'}-%H%M%S")
    run_dir = ROOT / "evidence" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update({k: v for k, v in (env_extra or {}).items() if v})
    env["TF_SANDBOX_DIR"] = str(run_dir / "output")      # keep submitted tasks untouched
    extra = ["--refresh"] if provider == "litellm" else []
    cmd = (f"{sys.executable} -m taskfactory run --config {config} --provider {provider} "
           f"--run-id {run_id} {' '.join(extra)} > {run_dir / 'console.log'} 2>&1; "
           f"echo TF_EXIT=$? >> {run_dir / 'console.log'}")
    subprocess.Popen(["bash", "-c", cmd], cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return run_id


def test_models(models: dict[str, str], keys: dict[str, str]) -> dict[str, str]:
    """One tiny call per distinct model -> {model: 'ok' | error}."""
    import litellm
    out = {}
    for model in dict.fromkeys(models.values()):
        prov = model.split("/", 1)[0]
        key = keys.get(KEY_ENV.get(prov, ""), "")
        try:
            r = litellm.completion(model=model, api_key=key or None, max_tokens=5,
                                   messages=[{"role": "user", "content": "Reply with OK"}],
                                   timeout=40)
            out[model] = "ok" if r.choices else "no answer"
        except Exception as e:                      # show the provider's message
            out[model] = str(e).splitlines()[0][:220]
    return out
