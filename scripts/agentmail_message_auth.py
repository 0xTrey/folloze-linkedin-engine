"""Read AgentMail's authenticated message verdict before applying email feedback."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from email.utils import getaddresses
from typing import Any


API_BASE = "https://api.agentmail.to/v0"
MAX_MESSAGE_BYTES = 1024 * 1024
UNTRUSTED_LABELS = {"unauthenticated", "spam", "blocked"}
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)$")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        raise ValueError("AgentMail API redirected the message request")


def get_api_key() -> str:
    configured = os.environ.get("AGENTMAIL_API_KEY", "").strip()
    if configured:
        return configured
    result = subprocess.run(
        ["security", "find-generic-password", "-s", "agentmail-api", "-w"],
        capture_output=True,
        text=True,
        check=True,
    )
    key = result.stdout.strip()
    if not key:
        raise ValueError("AgentMail API key is unavailable")
    return key


def api_request(path: str) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{API_BASE}{path}",
        headers={"Authorization": f"Bearer {get_api_key()}", "Accept": "application/json"},
        method="GET",
    )
    with urllib.request.build_opener(NoRedirect).open(request, timeout=10) as response:
        raw = response.read(MAX_MESSAGE_BYTES + 1)
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ValueError("AgentMail response is too large")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("AgentMail response is invalid")
    return payload


def get_message(inbox_id: str, message_id: str) -> dict[str, Any]:
    if not inbox_id or not message_id or len(inbox_id) > 256 or len(message_id) > 256:
        raise ValueError("AgentMail message identifiers are invalid")
    inbox = urllib.parse.quote(inbox_id, safe="")
    message = urllib.parse.quote(message_id, safe="")
    result = api_request(f"/inboxes/{inbox}/messages/{message}")
    if result.get("message_id") != message_id:
        raise ValueError("AgentMail returned a different message")
    return result


def sender_address(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 320:
        return None
    addresses = [address for _, address in getaddresses([value]) if address]
    if len(addresses) != 1 or not EMAIL_PATTERN.fullmatch(addresses[0]):
        return None
    return addresses[0].lower()


def _aligned(sender_domain: str, authenticated_domain: Any) -> bool:
    if not isinstance(authenticated_domain, str):
        return False
    domain = authenticated_domain.lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", domain):
        return False
    # Require the exact sender domain. A delegated subdomain can have its own
    # DKIM/SPF authority without permission to speak for the parent mailbox.
    return sender_domain == domain


def authenticated_sender(message: dict[str, Any]) -> str | None:
    labels = message.get("labels")
    if not isinstance(labels, list) or "received" not in labels or any(
        label in UNTRUSTED_LABELS for label in labels
    ):
        return None
    sender = sender_address(message.get("from"))
    if not sender:
        return None
    verdicts = message.get("authentication_results")
    if not isinstance(verdicts, dict):
        return None
    domain = sender.rsplit("@", 1)[1]
    for mechanism in ("dmarc", "dkim", "spf"):
        if verdicts.get(mechanism) == "pass" and _aligned(domain, verdicts.get(f"{mechanism}_domain")):
            return sender
    return None
