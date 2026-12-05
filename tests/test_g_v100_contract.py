"""Offline contract tests; never start a GPU workload."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import g_v100_contract as g


class Gates(unittest.TestCase):
    def test_matrix(self):
        m = g.contract()
        self.assertEqual(sum(x["repetitions"] for x in m["gates"].values()), 10)
        self.assertEqual(m["gates"]["G4"]["input_tokens"] + 4096 + 8, 131072)
        self.assertEqual([x["input_tokens"] for x in m["gates"].values()],
                         [1024, 32768, 65536, 126968])

    def response(self, gate, output, text="test"):
        return {"done": True, "finish_reason": "length", "ttft_s": 1.0, "text": text,
                "usage": {"prompt_tokens": gate["input_tokens"], "completion_tokens": output,
                          "prompt_tokens_details": {"cached_tokens": 0}},
                "timings": {"cache_n": 0, "prompt_per_second": 1000, "predicted_per_second": 40}}

    def test_exact_output_and_cache(self):
        gate = g.contract()["gates"]["G4"]
        last = {"drafts_offered": 8}
        result = self.response(gate, 4096)
        self.assertTrue(g.verdict("G4", gate, "a", result, last))
        self.assertFalse(g.verdict("G4", gate, "a", self.response(gate, 4095), last))
        result["timings"]["cache_n"] = 1
        self.assertFalse(g.verdict("G4", gate, "a", result, last))

    def test_smoke(self):
        gate = g.contract()["gates"]["G1"]
        result = self.response(gate, 8, g.marker("a"))
        self.assertTrue(g.verdict("G1", gate, "a", result, {"drafts_offered": 1}))
        self.assertFalse(g.verdict("G1", gate, "b", result, {"drafts_offered": 1}))

    def test_no_execute(self):
        with patch.object(g.socket, "gethostname", return_value="p520-llm"), \
             patch.object(g, "command") as cmd:
            with self.assertRaisesRegex(ValueError, "--execute"):
                g.inspect_pair(SimpleNamespace(execute=False))
            cmd.assert_not_called()

    def test_wrong_host(self):
        with patch.object(g.socket, "gethostname", return_value="other"), \
             patch.object(g, "command") as cmd:
            with self.assertRaisesRegex(ValueError, "P520"):
                g.inspect_pair(SimpleNamespace(execute=True))
            cmd.assert_not_called()


if __name__ == "__main__":
    unittest.main()
