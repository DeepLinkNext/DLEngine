"""R11.1 never upgrades an inference version or authorizes a release."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools/r11_1.py"


class ToolkitTests(unittest.TestCase):
    def test_offline_contract(self):
        report = json.loads(subprocess.check_output(
            [sys.executable, "-IB", str(CLI), "self-test"]))
        self.assertEqual(report["toolkit"], "R11.1")
        self.assertEqual(report["engine_version"], "2026.11.26.11")
        self.assertTrue(report["diagnostic_only"])
        self.assertFalse(report["release_authorized"])
        self.assertEqual(report["self_test"], "pass")

    def test_no_summary_from_modified_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "screen.json"
            path.write_text('{"release_authorized":true}', encoding="utf-8")
            result = subprocess.run([sys.executable, "-IB", str(CLI), "c24", str(path)],
                                    capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
            self.assertIn(b"audit rejected", result.stderr)
