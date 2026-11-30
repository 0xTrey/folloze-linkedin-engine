from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
processor_stub = types.ModuleType("process_feedback_reply")
processor_stub.process_feedback = Mock(return_value={"status": "updated"})
spec = importlib.util.spec_from_file_location("agentmail_feedback_poller", SCRIPTS / "agentmail_feedback_poller.py")
assert spec and spec.loader
poller = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"process_feedback_reply": processor_stub}):
    spec.loader.exec_module(poller)


class AgentMailFeedbackPollerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.process = Mock(return_value={"status": "updated"})
        poller.processor.process_feedback = self.process
        self.list_patcher = patch.object(poller, "fetch_messages", return_value=[{
            "message_id": "message_1", "subject": "Re: [LinkedIn Draft] review"
        }])
        self.get_patcher = patch.object(poller, "get_message")
        self.load_patcher = patch.object(poller, "load_processed_ids", return_value=set())
        self.save_patcher = patch.object(poller, "save_processed_ids")
        self.list_patcher.start()
        self.get = self.get_patcher.start()
        self.load_patcher.start()
        self.save = self.save_patcher.start()
        self.get.return_value = {
            "inbox_id": "inbox@example.com", "message_id": "message_1",
            "from": "Person <person@example.com>", "subject": "Re: [LinkedIn Draft] review",
            "labels": ["received"],
            "authentication_results": {"dmarc": "pass", "dmarc_domain": "example.com"},
            "text": "More direct.",
        }

    def tearDown(self) -> None:
        self.list_patcher.stop()
        self.get_patcher.stop()
        self.load_patcher.stop()
        self.save_patcher.stop()

    def poll(self):
        return poller.poll_messages(
            inbox_email="inbox@example.com", limit=50,
            subject_token="[LinkedIn Draft]", process_all=False, dry_run=False,
        )

    def test_verified_reply_updates_tracking_doc_once(self) -> None:
        result = self.poll()
        self.assertEqual(result["processed_count"], 1)
        self.get.assert_called_once_with("inbox@example.com", "message_1")
        self.process.assert_called_once()
        self.assertEqual(self.process.call_args.kwargs["sender_email"], "person@example.com")
        self.save.assert_called_once_with({"inbox@example.com:message_1"})

    def test_unaligned_sender_is_held_before_doc_write(self) -> None:
        self.get.return_value["authentication_results"] = {
            "spf": "pass", "spf_domain": "attacker.example"
        }
        result = self.poll()
        self.assertEqual(result["results"], [{"message_id": "message_1", "status": "held_sender_auth"}])
        self.process.assert_not_called()
        self.save.assert_called_once_with({"inbox@example.com:message_1"})

    def test_missing_full_body_is_held(self) -> None:
        self.get.return_value.pop("text")
        self.get.return_value["preview"] = "Partial preview"
        result = self.poll()
        self.assertEqual(result["results"], [{"message_id": "message_1", "status": "held_body_unavailable"}])
        self.process.assert_not_called()


if __name__ == "__main__":
    unittest.main()
