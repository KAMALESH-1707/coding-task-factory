"""List prompts awaiting an answer (session provider): key, role, task."""
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent / "cache" / "pending"
for p in sorted(root.glob("*.prompt.md")):
    head = p.read_text().splitlines()[0]
    m = re.search(r"role: (\w+) \| task: ([\w-]+)", head)
    answered = (root / p.name.replace(".prompt.md", ".answer.md")).exists()
    if m and (len(sys.argv) < 2 or m.group(2) in sys.argv[1:] or m.group(1) in sys.argv[1:]):
        print(p.name[:64], m.group(1), m.group(2), "answered" if answered else "")
