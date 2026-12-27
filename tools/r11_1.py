"""R11.1 read-only diagnostics. No model loading, network access or score writes."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
VERSION = "R11.1"
ENGINE = "2026.11.26.11"
PUBLIC_C24 = "2a89ae587290acb4cd84c4d9683c755daf232db064be5bc113f27241bc1c349f"


def c24(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PUBLIC_C24:
        raise ValueError("Expected the published R11 C24 v1 bytes")
    data = json.loads(raw)
    if data["release_authorized"] or data["engine"] != ENGINE:
        raise ValueError("Not R11 development evidence")
    results = {}
    for arm in "ARGJ":
        rows = [r["arms"][arm] for r in data["rounds"]]
        results[arm] = {
            "attempts": sum(r["n"] for r in rows),
            "correct": sum(r["correct"] for r in rows),
            "truncated": sum(r["length"] for r in rows),
            "output_tokens_per_second": sum(r["tokens"] for r in rows)
            / sum(r["seconds"] for r in rows),
        }
    return dict(source_sha256=PUBLIC_C24, unique_cases=data["unique_cases"],
                completed=data["completed"], planned=data["planned"], arms=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"{VERSION} tools / R11 engine {ENGINE}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("self-test", help="Check profiles and final-answer handling offline")
    commands.add_parser("c24", help="Replay the published 9B screen").add_argument("file", type=Path)
    mmlu = commands.add_parser("mmlu", help="Audit a completed DLEngine fixed200 out8192 run")
    mmlu.add_argument("run", type=Path)
    mmlu.add_argument("inputs", type=Path)
    args = parser.parse_args()
    report = dict(toolkit=VERSION, engine_version=ENGINE, diagnostic_only=True,
                  release_authorized=False, command=args.command)
    if args.command == "c24":
        report.update(c24(args.file))
    else:
        audit = runpy.run_path(str(ROOT / "benchmark/scripts/audit_mmlu_final.py"))
        read = audit["read"]
        if args.command == "mmlu":
            report.update(audit["audit"](args.run, audit["frozen"](args.inputs)))
        else:
            read(ROOT / "datasets/mmlu-fixed200.json", audit["SCOPE"])
            read(ROOT / "experiments/mmlu-pro-200-out8192.json", "7c8c5b99b5cf80f28c17178a01052bb770e4746f36ba465ef987482c032c221a")
            for text, reasoning, finish, expected in [
                ("answer is D</think>Answer is (B).", "", "stop", "B"),
                ("Answer is A", "Answer is D", "stop", "A"),
                ("</think>Answer is A", "", "length", None),
                ("Answer is B", "", "stop", None),
                ("</think>Answer is (B) or C", "", "stop", None),
            ]:
                if audit["terminal"](text, reasoning, finish) != expected:
                    raise ValueError("Final answer self-test failed")
            report["self_test"] = "pass"
    print(json.dumps(report, sort_keys=True, allow_nan=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, TypeError, ValueError, EOFError) as error:
        sys.exit(f"{VERSION}: audit rejected ({type(error).__name__})")
