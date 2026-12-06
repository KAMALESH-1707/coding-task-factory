"""Test-output parsers for every supported ecosystem. Standard library only.

The same file is used by the pipeline (local runs) and copied into each Harbor
task's tests/ folder, so local validation and the Harbor verifier read results
the same way. Every parser returns {test_id: "passed"|"failed"|"skipped"}.

CLI (inside a task container):
    python3 result_parsers.py --format go --input out.txt --out results.json
"""
from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _clean(text: str) -> list[str]:
    return ANSI.sub("", text).splitlines()


def parse_go(text: str) -> dict:
    """`go test -v ./...`: --- PASS: TestName (0.00s) ; subtests keep their path."""
    out = {}
    for line in _clean(text):
        m = re.match(r"\s*--- (PASS|FAIL|SKIP): (\S+)", line)
        if m:
            out[m.group(2)] = {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped"}[m.group(1)]
    return out


def parse_cargo(text: str) -> dict:
    """`cargo test`: test module::name ... ok | FAILED | ignored."""
    out = {}
    for line in _clean(text):
        m = re.match(r"\s*test (\S+) \.\.\. (ok|FAILED|ignored)", line)
        if m:
            out[m.group(1)] = {"ok": "passed", "FAILED": "failed",
                               "ignored": "skipped"}[m.group(2)]
    return out


def parse_jest(text: str) -> dict:
    """jest / vitest verbose reporter: ✓ name, ✕ name, ○ skipped name.
    File headers (PASS/FAIL path, or ✓ path (n tests)) prefix the test names."""
    out, suite = {}, ""
    for line in _clean(text):
        m = re.match(r"\s*(PASS|FAIL)\s+(\S+)", line)
        if m:
            suite = m.group(2)
            continue
        m = re.match(r"\s*([✓√✔]|[✕×✗]|○|↓)\s+(.+?)(\s+\(\d+\s*m?s\))?\s*$", line)
        if not m:
            continue
        name = m.group(2).strip()
        if re.search(r"\(\d+ tests?\)$", name):          # vitest file summary line
            suite = name.split(" ")[0]
            continue
        status = ("passed" if m.group(1) in "✓√✔" else
                  "failed" if m.group(1) in "✕×✗" else "skipped")
        out[f"{suite}::{name}" if suite else name] = status
    return out


def parse_tap(text: str) -> dict:
    """TAP (node --test, tape, prove): ok 1 - name / not ok 2 - name # SKIP."""
    out = {}
    for line in _clean(text):
        m = re.match(r"\s*(not ok|ok)\s+\d+\s*-?\s*(.*)", line)
        if m:
            name = m.group(2).strip()
            skip = re.search(r"#\s*(SKIP|TODO)", name, re.I)
            name = re.sub(r"\s*#.*$", "", name) or f"test_{len(out) + 1}"
            out[name] = "skipped" if skip else ("passed" if m.group(1) == "ok" else "failed")
    return out


def parse_junit_xml(paths) -> dict:
    """JUnit XML (Maven surefire, Gradle, ctest --output-junit, pytest --junitxml)."""
    out = {}
    for p in paths:
        try:
            root = ET.parse(p).getroot()
        except (ET.ParseError, OSError):
            continue
        for tc in root.iter("testcase"):
            name = f"{tc.get('classname', '')}::{tc.get('name', '')}".strip(":")
            if tc.find("failure") is not None or tc.find("error") is not None:
                out[name] = "failed"
            elif tc.find("skipped") is not None:
                out[name] = "skipped"
            else:
                out[name] = "passed"
    return out


def parse_maven_text(text: str) -> dict:
    """Fallback when no XML exists: per-class summary lines from surefire."""
    out = {}
    for line in _clean(text):
        m = re.search(r"Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: (\d+)"
                      r".*? - in (\S+)", line)
        if m:
            run, fail, err, skip = map(int, m.groups()[:4])
            out[m.group(5)] = "failed" if fail or err else ("skipped" if run == skip else "passed")
    return out


def parse_generic(text: str) -> dict:
    """Try every text format; keep the one that recognised the most tests."""
    best: dict = {}
    for fn in (parse_go, parse_cargo, parse_jest, parse_tap, parse_maven_text, parse_ctest):
        r = fn(text)
        if len(r) > len(best):
            best = r
    return best


def parse_ctest(text: str) -> dict:
    """ctest: `1/3 Test #1: name ......   Passed    0.01 sec`."""
    out = {}
    for line in _clean(text):
        m = re.search(r"Test\s+#\d+:\s+(\S+)\s+\.+\s*\**(Passed|Failed|Not Run|Skipped)", line)
        if m:
            out[m.group(1)] = {"Passed": "passed", "Failed": "failed"}.get(m.group(2), "skipped")
    return out


PARSERS = {"go": parse_go, "cargo": parse_cargo, "jest": parse_jest, "tap": parse_tap,
           "maven": parse_maven_text, "ctest": parse_ctest, "generic": parse_generic}


def parse(fmt: str, text: str, xml_paths=()) -> dict:
    results = parse_junit_xml(xml_paths) if xml_paths else {}
    if not results:
        results = PARSERS.get(fmt, parse_generic)(text)
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default="generic")
    ap.add_argument("--input", required=True)
    ap.add_argument("--xml-glob", default="")
    ap.add_argument("--root", default=".")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    xmls = sorted(Path(a.root).glob(a.xml_glob)) if a.xml_glob else []
    text = Path(a.input).read_text(errors="ignore") if Path(a.input).exists() else ""
    Path(a.out).write_text(json.dumps(parse(a.format, text, xmls), indent=1))
