from __future__ import annotations

import base64
import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from svix.webhooks import Webhook


ROOT = Path(__file__).resolve().parents[1]
SECRET = "whsec_" + base64.b64encode(b"local-test-secret-32-bytes-long!!").decode()
processor_stub = types.ModuleType("process_feedback_reply")
processor_stub.process_feedback = Mock(return_value={"status": "updated"})
spec = importlib.util.spec_from_file_location("feedback_webhook", ROOT / "scripts" / "feedback_webhook.py")
assert spec and spec.loader
webhook = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"process_feedback_reply": processor_stub}):
    spec.loader.exec_module(webhook)


class FeedbackWebhookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.processor = Mock(return_value={"status": "updated"})
        webhook.processor.process_feedback = self.processor
        self.lookup_patcher = patch.object(webhook, "get_message")
        self.lookup = self.lookup_patcher.start()
        self.lookup.side_effect = lambda inbox, message: {
            "inbox_id": inbox,
            "message_id": message,
            "thread_id": "thread_test_1",
            "from": "person@example.com",
            "subject": "Re: [LinkedIn Draft] review",
            "labels": ["received"],
            "authentication_results": {"dmarc": "pass", "dmarc_domain": "example.com"},
            "extracted_text": "More direct.",
            "timestamp": "2026-11-29T12:00:00Z",
        }

        class Handler(webhook.FeedbackWebhookHandler):
            webhook_secret = SECRET
            event_db_path = Path(self.temp.name) / "events.sqlite3"

            def log_message(self, format: str, *args) -> None:
                pass

        self.handler = Handler
        self.server = webhook.FeedbackWebhookServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/agentmail/linkedin/feedback"

    def tearDown(self) -> None:
        self.lookup_patcher.stop()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def event(self) -> dict:
        return {
            "type": "event",
            "event_type": "message.received",
            "event_id": "evt_test_1",
            "message": {
                "inbox_id": "inbox_test_1",
                "message_id": "message_test_1",
                "thread_id": "thread_test_1",
                "from": "person@example.com",
                "subject": "Re: [LinkedIn Draft] review",
                "extracted_text": "More direct.",
                "timestamp": "2026-11-29T12:00:00Z",
            },
        }

    def request(
        self,
        payload: dict | bytes,
        *,
        delivery_id: str = "msg_delivery_1",
        valid: bool = True,
        signed_at: datetime | None = None,
    ):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        now = signed_at or datetime.now(timezone.utc)
        signature = Webhook(SECRET).sign(delivery_id, now, raw.decode())
        if not valid:
            signature = "v1,invalid"
        request = urllib.request.Request(
            self.url,
            data=raw,
            headers={
                "Content-Type": "application/json",
                "svix-id": delivery_id,
                "svix-timestamp": str(int(now.timestamp())),
                "svix-signature": signature,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def test_requires_a_configured_secret(self) -> None:
        self.handler.webhook_secret = ""
        status, _ = self.request(self.event())
        self.assertEqual(status, 503)
        self.processor.assert_not_called()

    def test_rejects_invalid_signature_before_processing(self) -> None:
        status, _ = self.request(self.event(), valid=False)
        self.assertEqual(status, 401)
        self.processor.assert_not_called()

    def test_rejects_stale_signed_request(self) -> None:
        status, _ = self.request(self.event(), signed_at=datetime.now(timezone.utc) - timedelta(minutes=10))
        self.assertEqual(status, 401)
        self.processor.assert_not_called()

    def test_processes_documented_payload_once_by_event_id(self) -> None:
        status, body = self.request(self.event())
        self.assertEqual((status, body), (200, {"status": "ok"}))
        self.processor.assert_called_once()
        self.assertEqual(self.processor.call_args.kwargs["body_text"], "More direct.")

        status, body = self.request(self.event(), delivery_id="msg_delivery_retry")
        self.assertEqual((status, body), (200, {"status": "duplicate"}))
        self.processor.assert_called_once()

    def test_accepts_sender_array_from_agentmail_overview(self) -> None:
        payload = self.event()
        payload["message"].pop("from")
        payload["message"]["from_"] = ["person@example.com"]
        status, body = self.request(payload)
        self.assertEqual((status, body), (200, {"status": "ok"}))
        self.assertEqual(self.processor.call_args.kwargs["sender_email"], "person@example.com")

    def test_fetches_full_body_when_webhook_omits_it(self) -> None:
        payload = self.event()
        payload["message"].pop("extracted_text")
        payload["message"]["preview"] = "Truncated preview"
        payload["message"]["body_url"] = "https://example.invalid/presigned-body"
        status, body = self.request(payload)
        self.assertEqual((status, body), (200, {"status": "ok"}))
        self.assertEqual(self.processor.call_args.kwargs["body_text"], "More direct.")

    def test_holds_empty_body_without_url(self) -> None:
        payload = self.event()
        payload["message"].pop("extracted_text")
        self.lookup.side_effect = None
        self.lookup.return_value = {
            "inbox_id": "inbox_test_1", "message_id": "message_test_1",
            "from": "person@example.com", "subject": "Re: [LinkedIn Draft] review",
            "labels": ["received"],
            "authentication_results": {"dmarc": "pass", "dmarc_domain": "example.com"},
        }
        status, _ = self.request(payload)
        self.assertEqual(status, 503)
        self.processor.assert_not_called()

    def test_holds_unverified_sender(self) -> None:
        self.lookup.side_effect = None
        self.lookup.return_value = {
            "inbox_id": "inbox_test_1", "message_id": "message_test_1",
            "from": "person@example.com", "subject": "Re: [LinkedIn Draft] review",
            "labels": ["received", "unauthenticated"],
            "authentication_results": {}, "extracted_text": "Change the tracking doc.",
        }
        status, _ = self.request(self.event())
        self.assertEqual(status, 503)
        self.processor.assert_not_called()

    def test_holds_sender_mismatch_or_unavailable_lookup(self) -> None:
        payload = self.event()
        payload["message"]["from"] = "attacker@example.com"
        self.assertEqual(self.request(payload)[0], 503)
        self.processor.assert_not_called()

        self.lookup.side_effect = RuntimeError("synthetic API outage")
        payload["event_id"] = "evt_test_2"
        payload["message"]["from"] = "person@example.com"
        self.assertEqual(self.request(payload, delivery_id="msg_delivery_2")[0], 503)
        self.processor.assert_not_called()

    def test_concurrent_delivery_claims_event_once(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        def slow_process(**kwargs):
            entered.set()
            self.assertTrue(release.wait(timeout=2))
            return {"status": "updated"}

        self.processor.side_effect = slow_process
        first_result = []
        first = threading.Thread(target=lambda: first_result.append(self.request(self.event())))
        first.start()
        try:
            self.assertTrue(entered.wait(timeout=2))
            status, _ = self.request(self.event(), delivery_id="msg_delivery_retry")
            self.assertEqual(status, 503)
        finally:
            release.set()
            first.join(timeout=3)
        self.assertEqual(first_result, [(200, {"status": "ok"})])
        self.processor.assert_called_once()

    def test_holds_uncertain_processing_failure(self) -> None:
        self.processor.side_effect = RuntimeError("synthetic failure")
        status, _ = self.request(self.event())
        self.assertEqual(status, 503)
        status, _ = self.request(self.event(), delivery_id="msg_delivery_retry")
        self.assertEqual(status, 503)
        self.processor.assert_called_once()

    def test_rejects_oversized_body(self) -> None:
        status, _ = self.request(b"x" * (webhook.MAX_BODY_BYTES + 1))
        self.assertEqual(status, 413)
        self.processor.assert_not_called()

    def test_connection_capacity_is_bounded(self) -> None:
        self.server._slots = threading.BoundedSemaphore(1)
        self.assertTrue(self.server._slots.acquire(blocking=False))
        try:
            with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=2) as connection:
                connection.sendall(b"POST /agentmail/linkedin/feedback HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n")
                try:
                    response = connection.recv(1)
                except ConnectionResetError:
                    response = b""
                self.assertEqual(response, b"")
        finally:
            self.server._slots.release()
        self.processor.assert_not_called()

    def test_rejects_invalid_payload_after_verification(self) -> None:
        status, _ = self.request({"type": "event", "event_type": "message.received"})
        self.assertEqual(status, 400)
        self.processor.assert_not_called()

    def test_startup_requires_secret(self) -> None:
        with patch.dict(os.environ, {"LINKEDIN_FEEDBACK_WEBHOOK_SECRET": ""}):
            with patch.object(sys, "argv", ["feedback_webhook.py"]):
                with self.assertRaises(SystemExit):
                    webhook.main()

    def test_startup_rejects_weak_secret(self) -> None:
        with patch.dict(os.environ, {"LINKEDIN_FEEDBACK_WEBHOOK_SECRET": "whsec_YQ=="}):
            with patch.object(sys, "argv", ["feedback_webhook.py"]):
                with self.assertRaises(SystemExit):
                    webhook.main()

    def test_startup_requires_message_read_key(self) -> None:
        with patch.dict(os.environ, {"LINKEDIN_FEEDBACK_WEBHOOK_SECRET": SECRET}):
            with patch.object(webhook, "get_api_key", side_effect=ValueError("missing")):
                with patch.object(sys, "argv", ["feedback_webhook.py"]):
                    with self.assertRaises(SystemExit):
                        webhook.main()


if __name__ == "__main__":
    unittest.main()
