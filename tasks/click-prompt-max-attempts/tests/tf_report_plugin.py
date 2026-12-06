"""pytest plugin: writes {nodeid: outcome} JSON to $TF_REPORT.

Used identically by the local validator and inside the Harbor verifier, so both
grade from the same per-test outcomes.
"""
import json
import os

_results = {}


def pytest_runtest_logreport(report):
    nid = report.nodeid
    prev = _results.get(nid)
    if report.when == "call":
        if hasattr(report, "wasxfail"):
            outcome = "xfailed" if report.skipped else "xpassed"
        else:
            outcome = report.outcome
        if prev != "failed":
            _results[nid] = outcome
    elif report.failed:                     # setup/teardown error
        _results[nid] = "failed"
    elif report.skipped and report.when == "setup":
        _results[nid] = "skipped"


def pytest_sessionfinish(session, exitstatus):
    path = os.environ.get("TF_REPORT")
    if path:
        with open(path, "w") as fh:
            json.dump(_results, fh, indent=0, sort_keys=True)
