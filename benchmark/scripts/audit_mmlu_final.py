"""Read-only final-answer diagnostic for the unified MMLU-Pro 8192 workload.

The frozen scoring policy and the run directory are never modified. Based on
vLLM-HUST/vllm-hust-engine@0905a07 experiments/r11-isolated/final_answer.py.
"""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SCOPE = "8124492d6c59f53817116e27b32cd86c7b06c5ce59a45d1d77df56c080772c87"
END = re.compile(r"\b(?i:answer\s+is)\s+(?:\(([A-J])\)|([A-J]))\.?\s*\Z")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path, digest=None):
    data = path.read_bytes()
    if digest is not None:
        require(sha256(data).hexdigest() == digest, f"Digest mismatch for {path.name}")
    return json.loads(data)


def terminal(content, reasoning, finish):
    """Require a closed inline reasoning segment or a separate reasoning channel."""
    if finish != "stop":
        return None
    _, closed, visible = content.rpartition("</think>")
    if not (closed or reasoning.strip()) or "<think>" in visible:
        return None
    match = END.search(visible)
    return (match[1] or match[2]) if match else None


def replay(folder, row):
    files = list(folder.glob("*.sse.jsonl.gz"))
    require(len(files) == 1, "Missing or ambiguous capture")
    path = files[0]
    require(not path.is_symlink() and sha256(path.read_bytes()).hexdigest() == row["stream_sha256"],
            "Capture mismatch")
    content, reasoning = [], []
    finish = usage = None
    done = False
    with gzip.open(path, "rb") as stream:
        for line in stream:
            raw = json.loads(line)["raw"]
            if not raw.startswith("data:"):
                continue
            require(not done, "Data after DONE")
            data = raw[5:].strip()
            if data == "[DONE]":
                done = True
                continue
            event = json.loads(data)
            require(not event.get("error"), "Stream error")
            if event.get("usage"):
                usage = event["usage"]
            choices = event.get("choices", [])
            require(len(choices) <= 1, "Multiple choices")
            for choice in choices:
                require(choice.get("index", 0) == 0 and finish is None, "Unexpected choice")
                delta = choice.get("delta", {})
                content.append(delta.get("content") or "")
                reasoning.append(delta.get("reasoning_content") or delta.get("reasoning") or "")
                finish = choice.get("finish_reason")
    require(done and usage and usage == row["usage"] and 0 < usage["completion_tokens"] <= 8192
            and finish in ("stop", "length") and finish == row["finish_reason"]
            and "".join(content) == row["content"] and "".join(reasoning) == row["reasoning"],
            "Incomplete or inconsistent capture")


def frozen(inputs):
    scope = read(ROOT / "datasets/mmlu-fixed200.json", SCOPE)
    hashes = scope["frozen_files_sha256"]
    gold = "verified-mmlu-quality-inputs.json"
    plan = "mmlu-quality018-r2/quality-request-plan.json"
    cases = read(inputs / gold, hashes["inputs/" + gold])["cases"]
    requests = read(inputs / plan, hashes["inputs/" + plan])["requests"]
    ids = [case["case_id"] for case in cases]
    require(ids == [case["case_id"] for case in scope["cases"]]
            and len(set(ids)) == len(requests) == 200, "Wrong case population")
    return {case["case_id"]: (case["answer"], body)
            for case, body in zip(cases, requests, strict=True)}


def audit(run, cases):
    config = read(ROOT / "experiments/mmlu-pro-200-out8192.json",
                  "7c8c5b99b5cf80f28c17178a01052bb770e4746f36ba465ef987482c032c221a")
    require(read(run / "plan.json")["workload"] == config, "Expected out8192 workload")
    require(read(run / "status.json")["status"] == "completed", "Incomplete run")
    stats = read(run / "measurement.json")
    paths = list(run.glob("*/result.json"))
    require(len(cases) == stats["planned"] == stats["successful"] == len(paths) == 200,
            "Expected 200 successful records")
    seen = set()
    sessions = set()
    totals = Counter(correct=0, wrong=0, length=0, unresolved=0)
    for path in paths:
        row = read(path)
        cid = row["case_id"]
        require(cid in cases and cid not in seen, "Unknown or duplicate case")
        seen.add(cid)
        gold, body = cases[cid]
        req = row["request"]
        salt = req["cache_salt"]
        require(salt.endswith("-" + cid) and sha256(salt.encode()).hexdigest() == path.parent.name,
                "Mismatched request identity")
        sessions.add((salt.removesuffix("-" + cid), "program_id" in req))
        require(len(sessions) == 1, "Mixed run identities or routes")
        expected = dict(body, max_tokens=config["max_tokens"], cache_salt=salt)
        expected.pop("max_completion_tokens", None)
        if "program_id" in req:
            expected["program_id"] = salt
        require(req == expected and row["status"] == "ok" and row["http_status"] == 200,
                "Request or transport mismatch")
        replay(path.parent, row)
        answer = terminal(row["content"], row["reasoning"], row["finish_reason"])
        if row["finish_reason"] == "length":
            totals["length"] += 1
        elif answer is None:
            totals["unresolved"] += 1
        else:
            totals["correct" if answer == gold else "wrong"] += 1
    return dict(diagnostic_only=True, denominator=len(cases), **totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Completed unified benchmark directory")
    parser.add_argument("inputs", type=Path, help="Frozen mmlu/inputs directory")
    args = parser.parse_args()
    print(json.dumps(audit(args.run, frozen(args.inputs)), sort_keys=True))
