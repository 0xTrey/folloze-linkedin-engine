#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SUBJECT_TOKEN = "[LinkedIn Draft]"

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import process_feedback_reply as processor  # noqa: E402


def verify_signature(payload: bytes, signature: str, secret: str) -> bool:
    if not signature or not secret:
        return False
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    clean = signature.replace("v1=", "").replace("sha256=", "")
    return hmac.compare_digest(expected, clean)


def extract_message(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    event_type = payload.get("type") or payload.get("event_type") or ""
    if event_type != "message.received":
        return event_type, {}
    message = payload.get("data", {}).get("message") or payload.get("message") or {}
    return event_type, message


def body_text(message: dict[str, Any]) -> str:
    body = message.get("body")
    if isinstance(body, dict):
        if body.get("text"):
            return str(body["text"])
        if body.get("html"):
            return str(body["html"])
    if isinstance(body, str):
        return body
    return str(message.get("preview", "") or "")


class FeedbackWebhookHandler(BaseHTTPRequestHandler):
    subject_token = DEFAULT_SUBJECT_TOKEN
    webhook_secret = ""

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/agentmail/linkedin/feedback":
            self.send_error(404)
            return

        content_length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(content_length)
        signature = self.headers.get("X-Webhook-Signature", "") or self.headers.get("X-Signature", "")

        if self.webhook_secret and not verify_signature(raw_body, signature, self.webhook_secret):
            self.send_error(401, "Invalid signature")
            return

        try:
            payload = json.loads(raw_body)
            event_type, message = extract_message(payload)
            if event_type != "message.received":
                self._respond({"status": "ignored", "reason": "unsupported_event"})
                return

            subject = str(message.get("subject", "") or "")
            if self.subject_token.lower() not in subject.lower():
                self._respond({"status": "ignored", "reason": "subject_mismatch"})
                return

            result = processor.process_feedback(
                sender_email=str(message.get("from", "") or ""),
                subject=subject,
                body_text=body_text(message),
                message_id=str(message.get("id", "") or message.get("message_id", "") or ""),
                thread_id=str(message.get("thread_id", "") or ""),
                received_at=str(message.get("timestamp", "") or message.get("createdAt", "") or ""),
                dry_run=False,
            )
            self._respond({"status": "ok", "result": result})
        except json.JSONDecodeError:
            self.send_error(400, "Invalid JSON")
        except Exception as exc:
            self.send_error(500, str(exc))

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
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind to")
    parser.add_argument("--port", type=int, default=8091, help="Port to listen on")
    parser.add_argument(
        "--subject-token",
        default=DEFAULT_SUBJECT_TOKEN,
        help="Only process replies whose subject contains this token",
    )
    parser.add_argument(
        "--webhook-secret",
        default=os.environ.get("LINKEDIN_FEEDBACK_WEBHOOK_SECRET", ""),
        help="Optional shared secret for AgentMail webhook verification",
    )
    args = parser.parse_args()

    FeedbackWebhookHandler.subject_token = args.subject_token
    FeedbackWebhookHandler.webhook_secret = args.webhook_secret

    server = HTTPServer((args.host, args.port), FeedbackWebhookHandler)
    print(f"Listening on http://{args.host}:{args.port}/agentmail/linkedin/feedback")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
