"""Official validation: runs Harbor's nop and oracle agents on each task package.

    harbor run -p <task_dir> -a nop    -k 1 -o <out> --no-delete -y   -> expect 0.0
    harbor run -p <task_dir> -a oracle -k 1 -o <out> --no-delete -y   -> expect 1.0
Requires Docker running and `harbor` (0.25.x) on PATH.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

EXPECTED = {"nop": 0.0, "oracle": 1.0}


def _find_reward(out: Path):
    for res in sorted(out.rglob("result.json")):
        try:
            data = json.loads(res.read_text())
        except Exception:
            continue
        vr = data.get("verifier_result") if isinstance(data, dict) else None
        if isinstance(vr, dict):
            rewards = vr.get("rewards") or {}
            if "reward" in rewards:
                return rewards["reward"], str(res)
    for rt in sorted(out.rglob("reward.txt")):
        try:
            return float(rt.read_text().strip()), str(rt)
        except ValueError:
            pass
    return None, None


def run_one(task_dir: Path, agent: str, out_root: Path, timeout: int = 3600) -> dict:
    out = out_root / task_dir.name / agent
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    cmd = ["harbor", "run", "-p", str(task_dir), "-a", agent, "-k", "1", "-o", str(out),
           "--no-delete", "-y"]
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    (out / "harbor_stdout.txt").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr)
    reward, src = _find_reward(out)
    return {"task": task_dir.name, "agent": agent, "reward": reward,
            "expected": EXPECTED[agent], "pass": reward == EXPECTED[agent],
            "exit_code": proc.returncode, "seconds": round(time.time() - t0, 1),
            "command": " ".join(cmd), "result_file": src}


def validate_all(tasks_root: Path, out_root: Path, events=None, repeats: int = 1) -> list[dict]:
    rows = []
    for task_dir in sorted(p for p in tasks_root.iterdir() if (p / "task.toml").exists()):
        for agent in ("nop", "oracle"):
            for i in range(repeats):
                r = run_one(task_dir, agent, out_root / f"rep{i + 1}")
                r["repeat"] = i + 1
                rows.append(r)
                if events:
                    events.emit(task_dir.name, "harbor", "ok" if r["pass"] else "fail",
                                f"harbor {agent}: reward {r['reward']} (expected {r['expected']})",
                                **{k: v for k, v in r.items() if k != "task"})
    return rows
