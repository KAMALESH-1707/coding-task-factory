"""Reward rule from the Innodata Track 1 guide.

- any pass_to_pass (regression) test not passing -> 0.0
- otherwise reward = share of fail_to_pass (feature) tests passing (1.0 if all)
A missing/unreadable report means the environment crashed: no reward is written,
so Harbor records a null reward.
"""
import argparse
import json
import sys


def grade(results: dict, f2p: list, p2p: list) -> dict:
    p2p_failed = [t for t in p2p if results.get(t) != "passed"]
    f2p_passed = [t for t in f2p if results.get(t) == "passed"]
    if p2p_failed:
        reward = 0.0
    elif not f2p:
        reward = 0.0
    else:
        reward = round(len(f2p_passed) / len(f2p), 4)
    return {"reward": reward, "f2p_total": len(f2p), "f2p_passed": len(f2p_passed),
            "p2p_total": len(p2p), "p2p_failed": p2p_failed[:50],
            "p2p_failed_count": len(p2p_failed),
            "f2p_failed": [t for t in f2p if t not in f2p_passed]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", required=True)
    ap.add_argument("--f2p", required=True)
    ap.add_argument("--p2p", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--details")
    a = ap.parse_args()
    try:
        results = json.load(open(a.report))
    except Exception as exc:  # environment crash -> leave reward unset
        print(f"no test report: {exc}", file=sys.stderr)
        return 2
    g = grade(results, json.load(open(a.f2p)), json.load(open(a.p2p)))
    with open(a.out, "w") as fh:
        fh.write(str(g["reward"]))
    if a.details:
        with open(a.details, "w") as fh:
            json.dump(g, fh, indent=2)
    print(json.dumps({k: v for k, v in g.items() if k != "p2p_failed"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
