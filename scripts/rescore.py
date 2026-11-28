"""Re-score a saved eval run against the current case `expected` blocks. No API calls.

Only classification_correct / action_correct and the expected fields are recomputed;
everything else (trajectories, tool calls, PII, review) is taken from the saved run.
Usage: python scripts/rescore.py runs/<ts> runs/<ts>_rescored
"""
import json, shutil, sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.eval.metrics import compute_metrics, render_summary  # noqa: E402

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
shutil.copytree(src, dst)
cases = {c["id"]: c for c in (yaml.safe_load(p.read_text()) for p in (ROOT / "tests/eval/cases").glob("*.yaml"))}
rows, changed = [], set()
for line in (dst / "results.jsonl").read_text().splitlines():
    r = json.loads(line)
    if r.get("kind") == "case":
        exp = cases[r["case_id"]]["expected"]
        new = {"classification": exp["classification"], "action": exp["action"]}
        if new != r["expected"]:
            changed.add(r["case_id"])
            r["expected"] = new
            if r["status"] == "ok":
                r["evaluators"]["classification_correct"] = r["classification"] == new["classification"]
                r["evaluators"]["action_correct"] = r["action"] == new["action"]
    rows.append(r)
(dst / "results.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
m = compute_metrics(rows)
(dst / "metrics.json").write_text(json.dumps(m, indent=2))
(dst / "summary.md").write_text(render_summary(m, dst.name), encoding="utf-8")
(dst / "RESCORED.md").write_text(f"Re-scored from runs/{src.name}; expected changed for: {sorted(changed)}\n")
print("changed:", sorted(changed))
