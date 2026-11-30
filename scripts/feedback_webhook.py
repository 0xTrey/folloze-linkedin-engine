#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import sqlite3
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from svix.webhooks import Webhook, WebhookVerificationError


ROOT_DIR = Path(__file__).resolve().parent.parent
EVENT_DB_PATH = ROOT_DIR / "data" / "feedback" / "webhook-events.sqlite3"
DEFAULT_SUBJECT_TOKEN = "[LinkedIn Draft]"
MAX_BODY_BYTES = 256 * 1024
MAX_ACTIVE_REQUESTS = 32

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from agentmail_message_auth import authenticated_sender, get_api_key, get_message, sender_address  # noqa: E402
import process_feedback_reply as processor  # noqa: E402


def extract_message(payload: Any) -> tuple[str, dict[str, Any]]:
    if not isinstance(payload, dict) or payload.get("type") != "event":
        raise ValueError("Invalid event")
    event_type = payload.get("event_type")
    if not isinstance(event_type, str):
        raise ValueError("Invalid event type")
    if event_type != "message.received":
        return event_type, {}
    message = payload.get("message")
    if not isinstance(message, dict):
        raise ValueError("Invalid message")
    return event_type, message


def body_text(message: dict[str, Any]) -> str:
    for key in ("extracted_text", "text"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def sender_email(message: dict[str, Any]) -> str | None:
    candidates: list[str] = []
    sender = message.get("from")
    if sender is not None:
        parsed = sender_address(sender)
        if not parsed:
            return None
        candidates.append(parsed)
    senders = message.get("from_")
    if senders is not None:
        if not isinstance(senders, list) or len(senders) != 1:
            return None
        parsed = sender_address(senders[0])
        if not parsed:
            return None
        candidates.append(parsed)
    return candidates[0] if candidates and len(set(candidates)) == 1 else None


def event_state(event_id: str, db_path: Path) -> str | None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(db_path, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(descriptor)
    with sqlite3.connect(db_path, timeout=5) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY, state TEXT NOT NULL)"
        )
        inserted = connection.execute(
            "INSERT OR IGNORE INTO events (event_id, state) VALUES (?, 'processing')",
            (event_id,),
        )
        if inserted.rowcount:
            return None
        row = connection.execute(
            "SELECT state FROM events WHERE event_id = ?", (event_id,)
        ).fetchone()
        return row[0] if row else "processing"


def mark_processed(event_id: str, db_path: Path) -> None:
    with sqlite3.connect(db_path, timeout=5) as connection:
        updated = connection.execute(
            "UPDATE events SET state = 'processed' WHERE event_id = ? AND state = 'processing'",
            (event_id,),
        )
        if updated.rowcount != 1:
            raise RuntimeError("Event claim was lost")


class FeedbackWebhookServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(MAX_ACTIVE_REQUESTS)
        super().__init__(*args, **kwargs)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(10)
        return connection, address

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class FeedbackWebhookHandler(BaseHTTPRequestHandler):
    subject_token = DEFAULT_SUBJECT_TOKEN
    webhook_secret = ""
    event_db_path = EVENT_DB_PATH

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/agentmail/linkedin/feedback":
            self.send_error(404)
            return

        if not self.webhook_secret:
            self.send_error(503, "Webhook is not configured")
            return

        length_header = self.headers.get("Content-Length", "")
        if not length_header:
            self.send_error(411, "Content-Length is required")
            return
        if not length_header.isascii() or not length_header.isdigit():
            self.send_error(400, "Invalid Content-Length")
            return
        if len(length_header) > 6:
            self.send_error(413, "Webhook body is too large")
            return
        content_length = int(length_header)
        if content_length > MAX_BODY_BYTES:
            self.send_error(413, "Webhook body is too large")
            return
        if content_length < 1:
            self.send_error(400, "Webhook body is empty")
            return

        try:
            raw_body = self.rfile.read(content_length)
        except TimeoutError:
            self.send_error(408, "Webhook body timed out")
            return
        if len(raw_body) != content_length:
            self.send_error(400, "Incomplete webhook body")
            return

        try:
            Webhook(self.webhook_secret).verify(raw_body, dict(self.headers.items()))
        except (WebhookVerificationError, ValueError, TypeError):
            self.send_error(401, "Invalid signature")
            return

        try:
            payload = json.loads(raw_body)
            event_type, message = extract_message(payload)
        except (json.JSONDecodeError, ValueError):
            self.send_error(400, "Invalid webhook payload")
            return

        if event_type != "message.received":
            self._respond({"status": "ignored", "reason": "unsupported_event"})
            return

        subject = message.get("subject", "")
        if not isinstance(subject, str) or self.subject_token.lower() not in subject.lower():
            self._respond({"status": "ignored", "reason": "subject_mismatch"})
            return

        event_id = payload.get("event_id")
        message_id = message.get("message_id")
        inbox_id = message.get("inbox_id")
        if not isinstance(event_id, str) or not event_id or not isinstance(message_id, str) or not message_id or not isinstance(inbox_id, str) or not inbox_id:
            self.send_error(400, "Event identifiers are required")
            return
        sender = sender_email(message)
        if sender is None:
            self.send_error(400, "Sender is required")
            return

        try:
            state = event_state(event_id, self.event_db_path)
        except (OSError, sqlite3.Error) as exc:
            print(f"Webhook claim failed: {type(exc).__name__}", file=sys.stderr)
            self.send_error(503, "Webhook storage is unavailable")
            return
        if state == "processed":
            self._respond({"status": "duplicate"})
            return
        if state:
            self.send_error(503, "Event is held for review")
            return

        try:
            detail = get_message(inbox_id, message_id)
            verified_sender = authenticated_sender(detail)
        except Exception as exc:
            print(f"Webhook event {event_id} held: message lookup {type(exc).__name__}", file=sys.stderr)
            self.send_error(503, "Event is held for review")
            return
        if detail.get("inbox_id") != inbox_id or verified_sender != sender or detail.get("subject") != subject:
            print(f"Webhook event {event_id} held: sender authentication unavailable", file=sys.stderr)
            self.send_error(503, "Event is held for review")
            return
        feedback_text = body_text(detail)
        if not feedback_text.strip():
            print(f"Webhook event {event_id} held: body unavailable", file=sys.stderr)
            self.send_error(503, "Event is held for review")
            return

        try:
            processor.process_feedback(
                sender_email=verified_sender,
                subject=str(detail.get("subject", "") or ""),
                body_text=feedback_text,
                message_id=message_id,
                thread_id=str(detail.get("thread_id", "") or ""),
                received_at=str(detail.get("timestamp", "") or ""),
                dry_run=False,
            )
            mark_processed(event_id, self.event_db_path)
        except Exception as exc:
            print(f"Webhook event {event_id} held: {type(exc).__name__}", file=sys.stderr)
            self.send_error(503, "Event is held for review")
            return
        self._respond({"status": "ok"})

    def _respond(self, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        print(format % args)


def main() -> None:
    parser = argparse.ArgumentParser(description="Receive AgentMail feedback webhooks for LinkedIn draft replies")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind to")
    parser.add_argument("--port", type=int, default=8091, help="Port to listen on")
    parser.add_argument(
        "--subject-token",
        default=DEFAULT_SUBJECT_TOKEN,
        help="Only process replies whose subject contains this token",
    )
    args = parser.parse_args()
    if not args.subject_token.strip():
        parser.error("Subject token is required")
    secret = os.environ.get("LINKEDIN_FEEDBACK_WEBHOOK_SECRET", "").strip()
    if not secret.startswith("whsec_"):
        parser.error("LINKEDIN_FEEDBACK_WEBHOOK_SECRET must contain an AgentMail webhook signing secret")
    try:
        if len(base64.b64decode(secret.removeprefix("whsec_"), validate=True)) < 16:
            parser.error("LINKEDIN_FEEDBACK_WEBHOOK_SECRET is invalid")
        Webhook(secret)
    except (binascii.Error, ValueError, TypeError):
        parser.error("LINKEDIN_FEEDBACK_WEBHOOK_SECRET is invalid")
    try:
        get_api_key()
    except (OSError, ValueError, subprocess.CalledProcessError):
        parser.error("AGENTMAIL_API_KEY or the local agentmail-api Keychain item is required")

    FeedbackWebhookHandler.subject_token = args.subject_token
    FeedbackWebhookHandler.webhook_secret = secret

    server = FeedbackWebhookServer((args.host, args.port), FeedbackWebhookHandler)
    print(f"Listening on http://{args.host}:{args.port}/agentmail/linkedin/feedback")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
