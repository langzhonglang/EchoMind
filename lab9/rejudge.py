"""用修正后的判断规则重算已保存的 DeepSeek 结果，不重新调用模型。"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab9.run_eval import VERSIONS, judge, summarize


def main() -> int:
    out = ROOT / "lab9" / "outputs"
    cases = json.loads((ROOT / "lab9" / "testset.json").read_text(encoding="utf-8"))
    by_case = {c["id"]: c for c in cases}
    summary_path = out / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    all_rows = {}
    for version in VERSIONS:
        path = out / f"{version}.json"
        rows = json.loads(path.read_text(encoding="utf-8"))
        for row in rows:
            row["judge"] = judge(by_case[row["case_id"]], row)
        rows.sort(key=lambda r: r["case_id"])
        all_rows[version] = rows
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary["versions"][version].update(summarize(rows))
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with (out / "compare.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["case", "category", "baseline", "iter1", "iter2",
                         "baseline_ms", "iter1_ms", "iter2_ms"])
        for case in cases:
            cid = case["id"]
            vals = {v: next((r for r in all_rows[v] if r["case_id"] == cid), {}) for v in VERSIONS}
            writer.writerow([cid, case["category"],
                             vals["baseline"].get("judge", {}).get("passed"),
                             vals["iter1"].get("judge", {}).get("passed"),
                             vals["iter2"].get("judge", {}).get("passed"),
                             vals["baseline"].get("latency_ms"),
                             vals["iter1"].get("latency_ms"),
                             vals["iter2"].get("latency_ms")])
    print(json.dumps({k: {x: summary["versions"][k][x] for x in ("passed", "pass_rate", "citation_rate")}
                      for k in VERSIONS}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
