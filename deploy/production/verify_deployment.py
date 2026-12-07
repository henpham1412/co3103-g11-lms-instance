"""Verify the owner-admitted production Compose model and optionally its pulled images."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from production_admission import check_production_lock
from production_handoff import load_bound, require


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--project", default="g11-production")
    parser.add_argument("--production-record", type=Path, required=True)
    parser.add_argument("--owner-record-sha256", required=True)
    parser.add_argument("--production-lock", type=Path, required=True)
    parser.add_argument("--owner-lock-sha256", required=True)
    parser.add_argument("--inspect-pulled", action="store_true")
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    require(args.project == "g11-production",
            "Use the isolated g11-production project")
    require(Path(__file__).resolve().parents[2] == checkout,
            "Run the production verifier from the exact deployment checkout")
    plan = load_bound(args.production_record, args.owner_record_sha256, "Production record")
    lock = check_production_lock(args.production_lock, args.owner_lock_sha256, plan, checkout)

    sys.path.insert(0, str(checkout / "deploy" / "dep2"))
    from check_release import check
    compose = SimpleNamespace(lms=checkout, runtime=args.runtime, images=args.images, project=args.project,
                              release_lock=None, approval_sha256=None, inspect_pulled=args.inspect_pulled)
    print(json.dumps(check(compose, admitted_lock=lock), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        print(f"Production verification blocked: {error}", file=sys.stderr)
        raise SystemExit(1) from None
