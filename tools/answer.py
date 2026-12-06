"""Write a session answer: python tools/answer.py <task> <role> < answer.md"""
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent / "cache" / "pending"
task, role = sys.argv[1], sys.argv[2]
hits = [p for p in root.glob("*.prompt.md")
        if re.search(rf"role: {role} \| task: {re.escape(task)} -->", p.read_text().splitlines()[0])]
if len(hits) != 1:
    sys.exit(f"expected 1 pending prompt for {task}/{role}, found {len(hits)}")
(root / hits[0].name.replace(".prompt.md", ".answer.md")).write_text(sys.stdin.read())
print("answered", hits[0].name[:12], task, role)
