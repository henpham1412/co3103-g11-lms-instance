"""Report sample-qualified latency distributions and workload-specific verdicts."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path


def nearest(values, percentile):
    return values[math.ceil(len(values)*percentile)-1] if values else None


def distribution(rows, minima):
    values = sorted(row["ms"] for row in rows)
    metrics = {"samples": len(rows), "errors": sum(row["error"] is not None for row in rows)}
    for name, percentile in (("p50", .5), ("p95", .95), ("p99", .99)):
        metrics[name+"_ms"] = nearest(values, percentile) if len(rows)>=minima.get(name,1) else None
    metrics["sample_max_ms"] = max(values, default=None)
    return metrics


def summarize(path, criteria):
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if not records or records[0].get("record")!="start":
        raise ValueError("missing stage start")
    settings = records[0]["settings"]
    complete = records[-1].get("record")=="finish"
    samples = [r for r in records if "group" in r]
    groups = defaultdict(list)
    operations = defaultdict(list)
    for row in samples:
        groups[row["group"]].append(row)
        operations[f"{row['group']}/{row['operation']}"].append(row)
    minima = criteria["minimum_sample_count"]
    result = {k:distribution(v,minima) for k,v in groups.items()}
    failed = list(records[-1]["issues"]) if complete else ["stage did not finish"]
    insufficient = []
    if any(row["error"] for row in samples):
        failed.append("unexpected request error")
    mode = settings["mode"]
    rules = criteria.get(mode,{}) if mode!="contention" else {}
    for group, limits in rules.items():
        if group=="write" and settings.get("journeys")==0:
            continue
        if result.get(group, {}).get("samples", 0) < minima["p95"]:
            insufficient.append(f"{group} needs at least {minima['p95']} samples")
        for metric, limit in limits.items():
            value = result.get(group,{}).get(metric)
            if value is None:
                insufficient.append(f"{group}/{metric} unavailable")
            elif value>limit:
                failed.append(f"{group}/{metric} exceeded {limit}")
    if mode=="burst":
        lag = sorted(row["arrival_lag_ms"] for row in samples if "arrival_lag_ms" in row)
        if len(lag)>=minima["p95"] and nearest(lag,.95)>criteria["burst_arrival_lag_p95_ms_max"]:
            failed.append("client arrival lag exceeded its limit")
    return {"settings":settings,"groups":result,"operations":{k:distribution(v,minima) for k,v in operations.items()},
            "failures":failed,"insufficient_evidence":insufficient,
            "verdict":"failed" if failed else "insufficient" if insufficient else
            "security_only" if mode=="contention" else "latency_pass"}


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("input",nargs="+",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    criteria=json.loads(Path(__file__).with_name("criteria-native.json").read_text(encoding="utf-8"))
    args.output.write_text(json.dumps({path.name:summarize(path,criteria) for path in args.input},indent=2)+"\n",
                           encoding="utf-8")
