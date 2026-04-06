#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data" / "feedback"
EVENT_LOG_PATH = DATA_DIR / "events.jsonl"
CENTRAL_TIMEZONE = ZoneInfo("America/Chicago")
TRACKING_DOC_QUERY = (
    "mimeType = 'application/vnd.google-apps.document' "
    "and trashed = false and name contains 'LinkedIn Engine'"
)
PREFERENCES_END_MARKER = "[[PREFERENCES_END]]"
FEEDBACK_LOG_END_MARKER = "[[FEEDBACK_LOG_END]]"
PREFERENCES_PLACEHOLDER = "- No additional preferences yet.\n"
FEEDBACK_PLACEHOLDER = "- No feedback recorded yet.\n"

GOOGLE_WORKSPACE_ROOT = Path.home() / "Projects" / "google-workspace"
LLM_GATEWAY_ROOT = Path.home() / "Projects" / "llm-gateway"
if str(GOOGLE_WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(GOOGLE_WORKSPACE_ROOT))
if str(LLM_GATEWAY_ROOT) not in sys.path:
    sys.path.insert(0, str(LLM_GATEWAY_ROOT))

from google_workspace.docs import append_text, batch_update, read_doc  # type: ignore  # noqa: E402
from google_workspace.drive import search_files  # type: ignore  # noqa: E402

try:  # noqa: E402
    from llm_gateway import LLMGateway  # type: ignore
except Exception:  # pragma: no cover - optional dependency in runtime
    LLMGateway = None


EMAIL_RE = re.compile(r"([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})", re.IGNORECASE)
DELIVERY_EMAIL_RE = re.compile(r"^Delivery email:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
QUOTE_SPLIT_PATTERNS = (
    r"\n\s*On .+ wrote:\s*\n",
    r"\n\s*From:\s*.+",
    r"\n\s*Sent:\s*.+",
    r"\n\s*To:\s*.+",
    r"\n\s*Subject:\s*.+",
    r"\n-{2,}\s*Original Message\s*-{2,}.*",
)
ACTIONABLE_HINTS = (
    "more ",
    "less ",
    "avoid ",
    "stop ",
    "don't ",
    "do not ",
    "focus ",
    "write ",
    "tone ",
    "hook ",
    "sound ",
    "make it ",
    "use ",
    "customer story",
    "customer stories",
    "revops",
    "sales",
    "marketing",
    "cs ",
    "customer success",
    "product",
    "contrarian",
)
SIMPLE_REACTION_PATTERNS = (
    r"^\s*(thanks|thank you|thx|looks good|sounds good|good to go|posted|ship it|perfect|nice|love it)[.! ]*\s*$",
    r"^\s*(posted\.?|scheduled\.?|done\.?)\s*$",
)


@dataclass(slots=True)
class NormalizedFeedback:
    actionable: bool
    simple_reaction: bool
    summary: str
    preference_updates: list[str]
    confidence: str


def parse_sender_email(raw_value: str) -> str:
    match = EMAIL_RE.search(raw_value or "")
    if not match:
        return (raw_value or "").strip().lower()
    return match.group(1).strip().lower()


def extract_reply_content(body_text: str) -> str:
    if not body_text:
        return ""

    feedback = body_text.strip()
    for pattern in QUOTE_SPLIT_PATTERNS:
        parts = re.split(pattern, feedback, maxsplit=1, flags=re.IGNORECASE | re.MULTILINE | re.DOTALL)
        if parts:
            feedback = parts[0].strip()

    filtered_lines: list[str] = []
    for line in feedback.splitlines():
        stripped = line.strip()
        if not stripped:
            filtered_lines.append("")
            continue
        if stripped.startswith(">"):
            continue
        filtered_lines.append(stripped)

    cleaned = "\n".join(filtered_lines).strip()
    return re.sub(r"\n{3,}", "\n\n", cleaned)


def is_simple_reaction(text: str) -> bool:
    if not text:
        return True
    normalized = " ".join(text.split()).lower()
    return any(re.match(pattern, normalized) for pattern in SIMPLE_REACTION_PATTERNS)


def heuristic_normalization(text: str) -> NormalizedFeedback:
    cleaned = " ".join(text.split())
    if not cleaned or is_simple_reaction(cleaned):
        return NormalizedFeedback(
            actionable=False,
            simple_reaction=True,
            summary=cleaned or "Simple reaction only.",
            preference_updates=[],
            confidence="high",
        )

    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    preference_updates = [
        sentence.strip()
        for sentence in sentences
        if sentence.strip() and any(hint in sentence.lower() for hint in ACTIONABLE_HINTS)
    ]
    actionable = bool(preference_updates) or len(cleaned) > 120
    summary = " ".join(sentences[:2]).strip() or cleaned[:240]
    return NormalizedFeedback(
        actionable=actionable,
        simple_reaction=False,
        summary=summary[:280],
        preference_updates=preference_updates[:4],
        confidence="medium" if preference_updates else "low",
    )


def normalize_feedback(text: str) -> NormalizedFeedback:
    cleaned = " ".join(text.split())
    fallback = heuristic_normalization(cleaned)
    if not cleaned or fallback.simple_reaction or LLMGateway is None:
        return fallback

    profile = os.environ.get("LINKEDIN_FEEDBACK_LLM_PROFILE", "gemini")
    prompt = (
        "You normalize internal team feedback about AI-generated LinkedIn drafts. "
        "Return strict JSON only with keys: actionable, simple_reaction, summary, "
        "preference_updates, confidence. "
        "Set actionable=true only when the feedback clearly changes future writing. "
        "Ignore pure reactions like thanks, posted, looks good, perfect. "
        "Keep summary under 220 characters. "
        "Make preference_updates a short list of future writing rules."
    )
    try:
        client = LLMGateway(profile=profile)
        raw = client.chat(
            [
                {"role": "system", "content": prompt},
                {"role": "user", "content": cleaned},
            ],
            temperature=0.1,
            max_tokens=500,
        )
        payload = _extract_json(raw)
        return NormalizedFeedback(
            actionable=bool(payload.get("actionable")),
            simple_reaction=bool(payload.get("simple_reaction")),
            summary=str(payload.get("summary", "")).strip()[:280],
            preference_updates=[
                str(item).strip()
                for item in payload.get("preference_updates", [])
                if str(item).strip()
            ][:4],
            confidence=str(payload.get("confidence", "medium")).strip() or "medium",
        )
    except Exception:
        return fallback


def _extract_json(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in LLM response")
    return json.loads(text[start : end + 1])


def find_tracking_doc_by_email(email: str) -> tuple[dict[str, Any] | None, str]:
    email = email.strip().lower()
    candidates = sorted(
        search_files(TRACKING_DOC_QUERY),
        key=lambda item: item.get("modifiedTime", ""),
        reverse=True,
    )
    for file_obj in candidates:
        doc_text = read_doc(file_obj["id"])
        match = DELIVERY_EMAIL_RE.search(doc_text)
        if match and parse_sender_email(match.group(1)) == email:
            return file_obj, doc_text
    return None, ""


def update_tracking_doc(
    doc_id: str,
    existing_text: str,
    normalized: NormalizedFeedback,
    sender_email: str,
    subject: str,
    received_at: str,
) -> None:
    date_label, timestamp_label = format_labels(received_at)

    requests: list[dict[str, Any]] = [
        {
            "replaceAllText": {
                "containsText": {"text": FEEDBACK_PLACEHOLDER, "matchCase": True},
                "replaceText": "",
            }
        }
    ]

    if normalized.actionable and normalized.preference_updates:
        requests.append(
            {
                "replaceAllText": {
                    "containsText": {"text": PREFERENCES_PLACEHOLDER, "matchCase": True},
                    "replaceText": "",
                }
            }
        )
        preference_lines = "".join(
            f"- {date_label}: {item}\n" for item in normalized.preference_updates
        )
        requests.append(
            {
                "replaceAllText": {
                    "containsText": {"text": PREFERENCES_END_MARKER, "matchCase": True},
                    "replaceText": f"{preference_lines}{PREFERENCES_END_MARKER}",
                }
            }
        )

    log_summary = normalized.summary or subject.strip() or "Feedback received."
    requests.append(
        {
            "replaceAllText": {
                "containsText": {"text": FEEDBACK_LOG_END_MARKER, "matchCase": True},
                "replaceText": (
                    f"- {timestamp_label} | {sender_email} | {log_summary}\n"
                    f"{FEEDBACK_LOG_END_MARKER}"
                ),
            }
        }
    )

    markers_present = (
        PREFERENCES_END_MARKER in existing_text and FEEDBACK_LOG_END_MARKER in existing_text
    )
    if markers_present:
        batch_update(doc_id, requests)
        return

    append_text(
        doc_id,
        (
            "\n## Feedback Sync\n"
            f"- {timestamp_label} | {sender_email} | {log_summary}\n"
        ),
    )


def format_labels(received_at: str) -> tuple[str, str]:
    try:
        parsed = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
    except ValueError:
        parsed = datetime.now(tz=CENTRAL_TIMEZONE)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=CENTRAL_TIMEZONE)
    central = parsed.astimezone(CENTRAL_TIMEZONE)
    return central.strftime("%Y-%m-%d"), central.strftime("%Y-%m-%d %I:%M %p CT")


def write_event_log(payload: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with EVENT_LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload) + "\n")


def process_feedback(
    *,
    sender_email: str,
    subject: str,
    body_text: str,
    message_id: str = "",
    thread_id: str = "",
    received_at: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    sender = parse_sender_email(sender_email)
    cleaned_text = extract_reply_content(body_text)
    normalized = normalize_feedback(cleaned_text)
    doc_file, doc_text = find_tracking_doc_by_email(sender)

    result = {
        "sender_email": sender,
        "subject": subject,
        "message_id": message_id,
        "thread_id": thread_id,
        "received_at": received_at or datetime.now(tz=CENTRAL_TIMEZONE).isoformat(),
        "cleaned_text": cleaned_text,
        "normalized": asdict(normalized),
        "tracking_doc_id": doc_file["id"] if doc_file else "",
        "tracking_doc_url": doc_file["webViewLink"] if doc_file else "",
        "status": "",
        "dry_run": dry_run,
    }

    if normalized.simple_reaction:
        result["status"] = "ignored_simple_reaction"
    elif not doc_file:
        result["status"] = "no_tracking_doc"
    else:
        result["status"] = "updated"
        if not dry_run:
            update_tracking_doc(
                doc_file["id"],
                doc_text,
                normalized,
                sender,
                subject,
                result["received_at"],
            )

    write_event_log(result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalize LinkedIn draft feedback and update tracking docs")
    parser.add_argument("--sender-email", required=True, help="Sender email address")
    parser.add_argument("--subject", default="", help="Inbound email subject")
    parser.add_argument("--body-text", default="", help="Inbound email body text")
    parser.add_argument("--body-file", default="", help="Path to a file containing body text")
    parser.add_argument("--message-id", default="", help="Inbound message ID")
    parser.add_argument("--thread-id", default="", help="Inbound thread ID")
    parser.add_argument("--timestamp", default="", help="Inbound timestamp")
    parser.add_argument("--dry-run", action="store_true", help="Do not write back to Google Docs")
    args = parser.parse_args()

    body_text = args.body_text
    if args.body_file:
        body_text = Path(args.body_file).read_text(encoding="utf-8")

    result = process_feedback(
        sender_email=args.sender_email,
        subject=args.subject,
        body_text=body_text,
        message_id=args.message_id,
        thread_id=args.thread_id,
        received_at=args.timestamp,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1)
