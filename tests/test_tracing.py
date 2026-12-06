import json
import os
import tempfile
import unittest
from pathlib import Path

from app.orchestrator import OrchestratorAgent


class TracingTests(unittest.TestCase):
    def test_full_request_trace_sequence_is_structured_and_redacted(self):
        with tempfile.TemporaryDirectory() as directory:
            trace_path = Path(directory) / "trace.jsonl"
            db_path = Path(directory) / "state.sqlite3"
            old_trace_path = os.environ.get("SAHULAT_TRACE_LOG")
            os.environ["SAHULAT_TRACE_LOG"] = str(trace_path)
            try:
                result = OrchestratorAgent().handle(
                    "Find an electrician in Gulshan-e-Iqbal.",
                    session_id="trace-test",
                    db_path=str(db_path),
                )
                self.assertEqual(result["status"], "completed")
                events = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
                raw_log = trace_path.read_text(encoding="utf-8")
            finally:
                if old_trace_path is None:
                    os.environ.pop("SAHULAT_TRACE_LOG", None)
                else:
                    os.environ["SAHULAT_TRACE_LOG"] = old_trace_path

        event_names = [event["event"] for event in events]
        for expected in [
            "request_received",
            "guardrail_decision",
            "routing_decision",
            "handoff",
            "specialist_start",
            "tool_invocation",
            "tool_result",
            "specialist_end",
            "specialist_result",
            "orchestrator_end",
        ]:
            self.assertIn(expected, event_names)
        self.assertNotIn("Find an electrician", raw_log)
        self.assertNotIn("Gulshan-e-Iqbal", raw_log)
        self.assertTrue(all("timestamp" in event and "event_id" in event and "session_ref" in event for event in events))


if __name__ == "__main__":
    unittest.main()

