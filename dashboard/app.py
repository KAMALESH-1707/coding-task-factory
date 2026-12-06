"""Coding Task Factory: live dashboard.

    python -m taskfactory dashboard        (or: streamlit run dashboard/app.py)

Reads only pipeline artifacts (events.jsonl, audit.json, metrics.json, Harbor
results), so everything on screen is the same evidence as in the report.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "evidence"
sys.path.insert(0, str(ROOT))
from taskfactory.events import read_events  # noqa: E402

st.set_page_config(page_title="Coding Task Factory", page_icon="🏭", layout="wide")

CSS = """
<style>
.block-container {padding-top: 1.2rem; max-width: 1500px;}
.tf-hero {background: linear-gradient(120deg,#0f172a 0%,#1e3a8a 60%,#0e7490 100%);
  color:#fff;border-radius:14px;padding:18px 24px;margin-bottom:14px}
.tf-hero h1 {font-size:1.7rem;margin:0;color:#fff}
.tf-hero p {margin:.2rem 0 0;opacity:.85}
.tf-kpi {background:#0f172a0d;border:1px solid #cbd5e1;border-radius:12px;padding:10px 14px}
.tf-kpi .v {font-size:1.6rem;font-weight:700}
.tf-kpi .l {font-size:.8rem;color:#475569}
.tf-chip {display:inline-block;padding:4px 10px;border-radius:999px;margin:2px 3px;
  font-size:.78rem;font-weight:600;border:1px solid transparent}
.ok {background:#dcfce7;color:#166534;border-color:#86efac}
.warn {background:#fef9c3;color:#854d0e;border-color:#fde047}
.stop {background:#fee2e2;color:#991b1b;border-color:#fca5a5}
.fail {background:#fee2e2;color:#991b1b;border-color:#fca5a5}
.idle {background:#f1f5f9;color:#64748b;border-color:#e2e8f0}
.run {background:#dbeafe;color:#1e40af;border-color:#93c5fd}
.tf-feed {font-family:ui-monospace,monospace;font-size:.8rem;line-height:1.45}
.tf-req {border-left:4px solid #94a3b8;padding:6px 10px;margin:6px 0;background:#f8fafc;border-radius:6px}
.tf-req.ok {border-color:#22c55e}.tf-req.stop{border-color:#ef4444}.tf-req.warn{border-color:#eab308}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

STAGES = [("spec", "Spec"), ("lint", "Clarify"), ("supervise", "Plan ✓ Supervisor"),
          ("checkpoint", "Code + checkpoints"), ("tests", "Blind tests"),
          ("validate", "nop / oracle"), ("cheater", "Cheater attack"), ("harden", "Harden"),
          ("mutation", "Mutation"), ("repeat", "Repeat x3"), ("package", "Harbor package")]
ICON = {"ok": "✅", "warn": "⚠️", "stop": "⛔", "fail": "❌", "start": "▶", "info": "·"}


def runs() -> list[str]:
    d = EV / "runs"
    if not d.exists():
        return []
    return sorted((p.name for p in d.iterdir() if (p / "events.jsonl").exists()),
                  key=lambda n: (d / n / "events.jsonl").stat().st_mtime, reverse=True)


def last_pass(events: list[dict]) -> list[dict]:
    """Events of the most recent pass (a run id can be resumed several times)."""
    idx = [i for i, e in enumerate(events) if e["task"] == "repo" and e["stage"] == "setup"]
    return events[idx[-1]:] if idx else events


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def kpi(col, value, label):
    col.markdown(f"<div class='tf-kpi'><div class='v'>{value}</div><div class='l'>{label}</div></div>",
                 unsafe_allow_html=True)


def stage_status(evs: list[dict], stage: str) -> str:
    s = [e for e in evs if e["stage"] == stage]
    if not s:
        return "idle"
    st_ = [e["status"] for e in s]
    if stage in ("cheater", "supervise", "checkpoint") and "stop" in st_ and st_[-1] != "stop":
        return "warn"          # stopped, then recovered: show amber
    last = st_[-1]
    return {"ok": "ok", "warn": "warn", "stop": "stop", "fail": "fail"}.get(last, "run")


# ---------------------------------------------------------------- navigation
sys.path.insert(0, str(Path(__file__).resolve().parent))
import importlib  # noqa: E402

import product  # noqa: E402

product = importlib.reload(product)      # pick up edits without restarting

PAGES = ["🏠 Home", "🎓 Tutorial", "➕ New project", "📡 Live run", "📊 Results",
         "▶ Replay", "📦 Task packages"]
st.session_state.setdefault("nav", "🏠 Home")
if "_goto" in st.session_state:               # navigation requested by a page action
    st.session_state["nav"] = st.session_state.pop("_goto")
st.sidebar.markdown("## 🏭 Coding Task Factory")
page = st.sidebar.radio("Menu", PAGES, key="nav")
st.sidebar.divider()

if page in ("🏠 Home", "🎓 Tutorial", "➕ New project", "📦 Task packages"):
    {"🏠 Home": lambda: product.home(kpi), "🎓 Tutorial": product.tutorial,
     "➕ New project": product.new_project, "📦 Task packages": product.packages}[page]()
    st.sidebar.caption("Offline demo needs no API key. Live mode uses your keys through "
                       "LiteLLM (Gemini, Groq, OpenAI, Anthropic...).")
    st.stop()

available = runs()
pick = st.session_state.get("run_pick")
if pick and pick not in available:
    available.insert(0, pick)
default = available.index(pick) if pick in available else 0
run_id = st.sidebar.selectbox("Pipeline run", available, index=default) if available else None
mode = {"📊 Results": "Results", "▶ Replay": "▶ Replay animation"}.get(page, "Live tail")
speed = st.sidebar.slider("Replay speed (events/s)", 2, 60, 12) if mode.startswith("▶") else 12
st.sidebar.caption("Start a new run from ➕ New project. Dashboard runs never overwrite the "
                   "submitted tasks/.")

metrics = load_json(EV / "metrics.json", {})
harbor_id = (EV / "harbor" / "LATEST").read_text().strip() if (EV / "harbor" / "LATEST").exists() else None
harbor = load_json(EV / "harbor" / harbor_id / "results.json", []) if harbor_id else []
harbor_label = "Harbor nop/oracle checks"
if not harbor:   # fall back to the local-image smoke test (clearly labelled)
    harbor = load_json(EV / "harbor_smoke" / "results.json", [])
    harbor_label = "real Harbor checks (local image)"

summary = load_json(EV / "runs" / run_id / "summary.json", {}) if run_id else {}
st.markdown(f"""<div class='tf-hero'><h1>🏭 Coding Task Factory</h1>
<p>Repository → validated, cheat-hardened Harbor coding tasks · <b>pallets/click</b> @
<code style='color:#fff;background:#ffffff22'>{(summary.get('base_commit') or 'cf19179e8e2fd54c601378cec9e0d21bb12b6fb1')[:12]}</code>
· run <b>{run_id or '-'}</b></p></div>""", unsafe_allow_html=True)

if not run_id:
    st.info("No runs yet. Run `python -m taskfactory run --provider replay`.")
    st.stop()

ev_file = EV / "runs" / run_id / "events.jsonl"
if not ev_file.exists():
    st.info(f"Run **{run_id}** is starting (cloning and checking the repository)...")
    log = ROOT / "work" / f"{run_id}.log"
    if log.exists():
        st.code(log.read_text()[-3000:] or "...")
    time.sleep(2)
    st.rerun()
events_all = last_pass(read_events(ev_file))


def render(events: list[dict], live: bool = False):
    tasks = []
    for e in events:
        if e["task"] not in ("repo", "factory") and e["stage"] == "spec" and e["task"] not in tasks:
            tasks.append(e["task"])
    accepted = [e["task"] for e in events if e["stage"] == "accepted"]
    rejected = [e for e in events if e["stage"] in ("novelty", "variation", "rejected") and e["status"] == "fail"]

    c = st.columns(6)
    kpi(c[0], f"{len(accepted)}/5", "tasks accepted")
    stops = sum(1 for e in events if e["status"] == "stop" and e["stage"] == "cheater")
    kpi(c[1], stops, "cheats that fooled tests → hardened")
    kpi(c[2], sum(1 for e in events if e["stage"] == "cheater" and "BLOCKED" in e["message"]), "cheats blocked")
    muts = [e["data"] for e in events if e["stage"] == "mutation"]
    killed = sum(len(m.get("killed", [])) for m in muts)
    total = killed + sum(len(m.get("survived", [])) for m in muts)
    kpi(c[3], f"{killed}/{total}" if total else "-", "mutants killed")
    lints = [e["data"] for e in events if e["stage"] == "lint"]
    if lints:
        b = sum(l["before"] for l in lints) / len(lints)
        a = sum(l["after"] for l in lints) / len(lints)
        kpi(c[4], f"{b:.0f}→{a:.0f}", "requirement clarity /100")
    else:
        kpi(c[4], "-", "requirement clarity /100")
    hp = sum(1 for h in harbor if h["pass"])
    kpi(c[5], f"{hp}/{len(harbor)}" if harbor else "run it", harbor_label)

    st.markdown("#### Pipeline")
    rows = []
    for t in tasks:
        evs = [e for e in events if e["task"] == t]
        chips = "".join(f"<span class='tf-chip {stage_status(evs, s)}'>{label}</span>"
                        for s, label in STAGES)
        badge = ("<span class='tf-chip ok'>ACCEPTED</span>" if t in accepted else
                 "<span class='tf-chip fail'>REJECTED</span>" if any(e['stage'] == 'rejected' for e in evs)
                 else "<span class='tf-chip run'>running…</span>")
        rows.append(f"<div style='margin:4px 0'><b style='display:inline-block;width:190px'>{t}</b>{chips} {badge}</div>")
    st.markdown("".join(rows) or "<i>waiting for proposals…</i>", unsafe_allow_html=True)
    if rejected:
        with st.expander(f"Gate rejections ({len(rejected)}): the factory refuses weak candidates"):
            for e in rejected:
                st.markdown(f"❌ **{e['task']}**: {e['stage']}: {e['message']}")

    if not tasks:
        return
    st.divider()
    sel = st.radio("Task", tasks, horizontal=True, key=f"sel-{live}")
    evs = [e for e in events if e["task"] == sel]
    audit = load_json(EV / "tasks" / sel / "audit.json", {})
    lint_ev = next((e for e in evs if e["stage"] == "lint"), None)
    sup = [e for e in evs if e["stage"] == "supervise"]

    left, mid, right = st.columns([1.15, 1.1, 1])
    with left:
        st.markdown("##### 📋 Frozen requirements")
        reqs = lint_ev["data"]["requirements"] if lint_ev else []
        cov = (audit.get("validation") or {}).get("coverage", {})
        for r in reqs:
            n = len(cov.get(r["id"], []))
            st.markdown(f"<div class='tf-req ok'><b>{r['id']}</b> {r['text']}"
                        f"<br><small>🧪 {n} hidden test(s)</small></div>", unsafe_allow_html=True)
    with mid:
        st.markdown("##### 🧠 LLM understanding vs supervisor")
        if sup:
            last = sup[-1]["data"]
            und = {u["req"]: u["interpretation"] for u in last.get("understanding", [])}
            for rid, interp in und.items():
                m = last.get("matrix", {}).get(rid, {})
                cls = {"ok": "ok", "misread": "stop", "missing": "stop"}.get(m.get("status"), "warn")
                st.markdown(f"<div class='tf-req {cls}'><b>{rid}</b> {interp}<br><small>"
                            f"{ICON['ok'] if cls == 'ok' else ICON['stop']} supervisor: {m.get('note', '')}"
                            f"</small></div>", unsafe_allow_html=True)
            st.caption(f"Plan revisions: {len(sup)}. A misread requirement stops coding until corrected.")
    with right:
        st.markdown("##### 🛡️ Supervisor & cheater log")
        for e in evs:
            if e["stage"] in ("supervise", "checkpoint", "cheater", "harden", "judge", "mutation",
                              "repeat", "validate"):
                st.markdown(f"{ICON.get(e['status'], '·')} **{e['stage']}**: {e['message']}")

    t1, t2, t3, t4 = st.tabs(["📝 Spec: before → after", "💻 Live code diff",
                              "🧪 Hidden tests (final)", "📊 Validation matrix"])
    with t1:
        if lint_ev:
            d = lint_ev["data"]
            a, b = st.columns(2)
            a.markdown(f"**Draft ticket**: clarity **{d['before']}/100**")
            a.code(d.get("draft", ""), language="markdown")
            b.markdown(f"**Frozen instruction.md**: clarity **{d['after']}/100**")
            b.code(d.get("instruction", ""), language="markdown")
            st.markdown("**Ambiguities fixed:** " + " · ".join(d.get("issues", [])))
    with t2:
        cps = [e for e in evs if e["stage"] in ("checkpoint", "repair")]
        if cps:
            labels = [f"{e['data'].get('step', 'final')} {ICON.get(e['status'])}" for e in cps]
            i = st.select_slider("Checkpoint", options=list(range(len(cps))), value=len(cps) - 1,
                                 format_func=lambda k: labels[k], key=f"cp-{sel}-{live}")
            if cps[i]["data"].get("error"):
                st.error(cps[i]["data"]["error"])
            st.code(cps[i]["data"].get("diff", "")[:20000], language="diff")
    with t3:
        code = [e for e in evs if e["stage"] in ("tests", "harden")]
        if code:
            st.caption(f"{len(code)} version(s): original blind tests + {len(code) - 1} hardening round(s)")
            st.code(code[-1]["data"].get("code", ""), language="python")
    with t4:
        if audit.get("validation"):
            v = audit["validation"]
            st.table({
                "check": ["nop (base) reward", "oracle (reference) reward", "fail_to_pass tests",
                          "pass_to_pass tests", "mutation score", "cheats blocked / hardened",
                          "repeat runs identical"],
                "result": [str(x) for x in [v["nop_reward"], v["oracle_reward"], len(v["f2p"]), v["p2p_count"],
                           f"{audit['mutation']['score']:.0%}",
                           f"{audit['cheater']['blocked']} / {audit['cheater']['hardening_rounds']}",
                           f"{audit['repeatability']['runs']}x {audit['repeatability']['identical']}"]],
                "expected": ["0.0", "1.0", "at least 1", "all existing", "at least 60%", "final tests reject all", "True"]})
            if audit["mutation"]["survived"]:
                st.caption("Surviving mutants (reviewed, see TECHNICAL.md): " + "; ".join(
                    s["desc"] for s in audit["mutation"]["survived"]))
            th = [h for h in harbor if h["task"].endswith(sel)]
            if th:
                st.markdown(f"**{harbor_label}**")
                st.table([{k: h[k] for k in ("agent", "reward", "expected", "pass", "seconds")} for h in th])

    with st.expander("Event feed (raw)", expanded=live):
        feed = events[-40:] if live else events
        st.markdown("<div class='tf-feed'>" + "<br>".join(
            f"{ICON.get(e['status'], '·')} [{e['task']}] <b>{e['stage']}</b> {e['message']}"
            for e in feed) + "</div>", unsafe_allow_html=True)


if mode == "Results":
    render(events_all)
elif mode == "▶ Replay animation":
    if "pos" not in st.session_state or st.session_state.get("pos_run") != run_id:
        st.session_state.pos, st.session_state.pos_run = 0, run_id
    c1, c2 = st.columns([1, 6])
    if c1.button("⟲ restart"):
        st.session_state.pos = 0
    c2.progress(min(1.0, st.session_state.pos / max(1, len(events_all))),
                text=f"event {st.session_state.pos}/{len(events_all)}")

    @st.fragment(run_every=1.0)
    def anim():
        st.session_state.pos = min(len(events_all), st.session_state.pos + speed)
        render(events_all[:st.session_state.pos], live=True)
    anim()
else:
    @st.fragment(run_every=1.5)
    def tail():
        evs = last_pass(read_events(EV / "runs" / run_id / "events.jsonl"))
        done = any(e["stage"] == "done" for e in evs)
        accepted = sum(1 for e in evs if e["stage"] == "accepted")
        target = 5
        st.progress(1.0 if done else min(0.99, (accepted + 0.3) / target),
                    text="✅ finished" if done else f"running · {accepted} task(s) accepted so far")
        render(evs, live=True)
        log = ROOT / "work" / f"{run_id}.log"
        if log.exists():
            with st.expander("Process log"):
                st.code(log.read_text()[-4000:])
    tail()
