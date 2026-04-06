#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data" / "feedback"
PROCESSED_IDS_PATH = DATA_DIR / "processed-ids.json"
API_BASE = "https://api.agentmail.to"
DEFAULT_SUBJECT_TOKEN = "[LinkedIn Draft]"

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import process_feedback_reply as processor  # noqa: E402


def get_api_key() -> str:
    result = subprocess.run(
        ["security", "find-generic-password", "-s", "agentmail-api", "-w"],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def api_request(path: str) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{API_BASE}{path}",
        headers={
            "Authorization": f"Bearer {get_api_key()}",
            "Accept": "application/json",
        },
        method="GET",
    )
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read().decode())


def fetch_messages(inbox_email: str, limit: int) -> list[dict[str, Any]]:
    inbox_id = urllib.parse.quote(inbox_email, safe="")
    payload = api_request(f"/inboxes/{inbox_id}/messages?limit={limit}")
    return payload.get("messages", [])


def load_processed_ids() -> set[str]:
    if not PROCESSED_IDS_PATH.exists():
        return set()
    return set(json.loads(PROCESSED_IDS_PATH.read_text()))


def save_processed_ids(processed_ids: set[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_IDS_PATH.write_text(json.dumps(sorted(processed_ids), indent=2))


def message_body_text(message: dict[str, Any]) -> str:
    body = message.get("body")
    if isinstance(body, dict):
        if body.get("text"):
            return str(body["text"])
        if body.get("html"):
            return str(body["html"])
    if isinstance(body, str):
        return body
    return str(message.get("preview", "") or "")


def message_id(message: dict[str, Any]) -> str:
    return str(message.get("id") or message.get("message_id") or "")


def is_feedback_reply(message: dict[str, Any], subject_token: str) -> bool:
    subject = str(message.get("subject", "") or "")
    return subject_token.lower() in subject.lower() and subject.lower().startswith("re:")


def poll_messages(
    *,
    inbox_email: str,
    limit: int,
    subject_token: str,
    process_all: bool,
    dry_run: bool,
) -> dict[str, Any]:
    processed_ids = load_processed_ids()
    messages = fetch_messages(inbox_email, limit)
    results: list[dict[str, Any]] = []

    for message in reversed(messages):
        current_id = message_id(message)
        if not process_all and current_id in processed_ids:
            continue
        if not is_feedback_reply(message, subject_token):
            continue

        result = processor.process_feedback(
            sender_email=str(message.get("from", "") or ""),
            subject=str(message.get("subject", "") or ""),
            body_text=message_body_text(message),
            message_id=current_id,
            thread_id=str(message.get("thread_id", "") or ""),
            received_at=str(message.get("createdAt", "") or ""),
            dry_run=dry_run,
        )
        results.append(result)
        if not dry_run and current_id:
            processed_ids.add(current_id)

    if not dry_run:
        save_processed_ids(processed_ids)

    payload = {
        "inbox_email": inbox_email,
        "processed_count": len(results),
        "results": results,
        "dry_run": dry_run,
    }
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Poll AgentMail for LinkedIn draft feedback replies")
    parser.add_argument("--inbox-email", required=True, help="AgentMail inbox to poll")
    parser.add_argument("--limit", type=int, default=50, help="How many recent messages to inspect")
    parser.add_argument(
        "--subject-token",
        default=DEFAULT_SUBJECT_TOKEN,
        help="Only process replies whose subject contains this token",
    )
    parser.add_argument("--process-all", action="store_true", help="Ignore processed ID tracking")
    parser.add_argument("--dry-run", action="store_true", help="Do not update docs or processed IDs")
    args = parser.parse_args()

    payload = poll_messages(
        inbox_email=args.inbox_email,
        limit=args.limit,
        subject_token=args.subject_token,
        process_all=args.process_all,
        dry_run=args.dry_run,
    )
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1)
