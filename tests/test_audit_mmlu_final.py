import gzip
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmark import frozen_workload
from benchmark.scripts import audit_mmlu_final as check


def response(config, body, folder):
    folder.mkdir()
    wire = folder / "sample.sse.jsonl.gz"
    reason = "answer is B"
    content = "The answer is (A)."
    finish = "stop"
    if body["cache_salt"].endswith("-q0"):
        finish = "length"
    if body["cache_salt"].endswith("-q1"):
        content = "Still thinking"
    usage = {"completion_tokens": 17}
    events = [
        {"choices": [{"delta": {"reasoning_content": reason}, "index": 0}]},
        {"choices": [{"delta": {"content": content}, "finish_reason": finish}]},
        {"choices": [], "usage": usage},
    ]
    with gzip.open(wire, "wt", encoding="utf8") as stream:
        for line in [json.dumps(e) for e in events] + ["[DONE]"]:
            print(json.dumps({"raw": "data: " + line + "\n"}), file=stream)
    return dict(status="ok", http_status=200, request=body, finish_reason=finish, usage=usage,
                content=content, reasoning=reason, stream_sha256=sha256(wire.read_bytes()).hexdigest())


class FinalAnswerTest(unittest.TestCase):
    def test_visible_boundary(self):
        extract = check.terminal
        self.assertEqual(extract("answer is C</think>\nThe answer is (A).", "", "stop"), "A")
        self.assertEqual(extract("Answer is D", "answer is A", "stop"), "D")
        for raw in ("answer is B", "</think>answer is B or C", "</think>answer is (B",
                    "</think><think>answer is C", "</think>answer is AB"):
            self.assertIsNone(extract(raw, "", "stop"))
        self.assertIsNone(extract("</think>answer is C", "", "length"))

    def test_unified_measurement(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            config = check.read(check.ROOT / "experiments/mmlu-pro-200-out8192.json")
            cases = {f"q{i}": ("B" if i == 2 else "A", {"max_completion_tokens": 8192})
                     for i in range(200)}
            calls = [dict(case_id=cid, body=body) for cid, (_, body) in cases.items()]
            frozen_workload.save(root / "plan.json", {"workload": config})
            frozen_workload.save(root / "status.json", {"status": "completed"})
            with patch.object(frozen_workload.transport, "call", response):
                frozen_workload.measure(calls, config, root, ["unused"], False)
            expected = dict(diagnostic_only=True, denominator=200, correct=197, wrong=1,
                            length=1, unresolved=1)
            self.assertEqual(check.audit(root, cases), expected)
            files = list(root.glob("*/result.json"))
            row = check.read(files[0])
            frozen_workload.save(files[0], dict(row, content="answer is C"))
            with self.assertRaisesRegex(ValueError, "inconsistent capture"):
                check.audit(root, cases)
            frozen_workload.save(files[0], dict(row, request=dict(row["request"], seed=1)))
            with self.assertRaisesRegex(ValueError, "Request"):
                check.audit(root, cases)
            frozen_workload.save(files[0], dict(row, case_id=check.read(files[1])["case_id"]))
            with self.assertRaises(ValueError):
                check.audit(root, cases)
            files[0].unlink()
            with self.assertRaisesRegex(ValueError, "200 successful"):
                check.audit(root, cases)

    def test_missing_done_even_with_updated_digest(self):
        with TemporaryDirectory() as name:
            folder = Path(name) / "req"
            row = response({}, {"cache_salt": "run-q3"}, folder)
            path = next(folder.glob("*.gz"))
            path.write_bytes(gzip.compress(b"".join(gzip.decompress(path.read_bytes()).splitlines(True)[:-1])))
            with self.assertRaisesRegex(ValueError, "Capture mismatch"):
                check.replay(folder, row)
            row["stream_sha256"] = sha256(path.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                check.replay(folder, row)

    def test_wrong_gold_digest(self):
        with TemporaryDirectory() as name:
            inputs = Path(name)
            (inputs / "verified-mmlu-quality-inputs.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "Digest mismatch"):
                check.frozen(inputs)


if __name__ == "__main__":
    unittest.main()
