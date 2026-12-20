import unittest
from unittest.mock import patch

from ops import cosa_ops as ops
from ops.audit_workflow import audit
from gateway import Metrics, network_reason, requests
import socket


class OperationsTests(unittest.TestCase):
    def test_workflow_report_excludes_parameters(self):
        result = audit({"nodes": [{"type": "@n8n/n8n-nodes-langchain.agent",
                        "parameters": {"options": {"systemMessage": "secret", "maxIterations": 4}}}]})
        self.assertEqual(result, [{"kind": "agent", "disabled": False,
                                  "systemMessage_chars": 6, "maxIterations": 4}])

    @patch.object(ops.time, "sleep")
    @patch.object(ops, "api")
    def test_uncertain_load_is_not_repeated(self, api, sleep):
        api.side_effect = [{"models": []}, TimeoutError(), {"models": []},
                           {"models": [{"name": ops.MODEL}]}]
        self.assertEqual(ops.warmup(), 0)
        self.assertEqual(sum(c.args[0] == "/api/generate" for c in api.call_args_list), 1)

    @patch.object(ops.time, "sleep")
    @patch.object(ops, "api")
    def test_readiness_load_verify(self, api, sleep):
        api.side_effect = [OSError(), {"models": []}, {}, {"models": [{"name": ops.MODEL}]}]
        self.assertEqual(ops.warmup(), 0)
        self.assertEqual(api.call_args_list[2].args[1], {
            "model": ops.MODEL, "stream": False, "keep_alive": -1})
        sleep.assert_called_once()

    @patch.object(ops, "api", return_value={"models": [{"name": ops.MODEL}]})
    def test_already_loaded(self, api):
        self.assertEqual(ops.warmup(), 0)
        api.assert_called_once_with("/api/ps")

    @patch.object(ops.time, "sleep")
    @patch.object(ops, "api", side_effect=OSError())
    def test_finite_failure(self, api, sleep):
        self.assertEqual(ops.warmup(), 1)
        self.assertEqual(api.call_count, 6)

    @patch.object(ops, "api")
    def test_rates(self, api):
        api.side_effect = [{"models": []}, {"done": True, "eval_count": 50,
                           "eval_duration": 5_000_000_000, "response": "private"}]
        result = ops.measure(0)
        self.assertEqual(result["eval_tokens_s"], 10)
        self.assertNotIn("response", result)
        self.assertNotIn("prompt_eval_count", result)

    def test_percentiles(self):
        m = Metrics()
        for i in range(19):
            m.record("ok", 1, 2, i)
        self.assertNotIn("P95", m.report())
        m.record("timeout", 1, 2, 19)
        self.assertIn("P95 18.05", m.report())

    def test_dns(self):
        error = requests.ConnectionError("private")
        error.__context__ = socket.gaierror()
        self.assertEqual(network_reason(error), "DNS")
