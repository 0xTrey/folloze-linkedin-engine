from __future__ import annotations

import unittest
from unittest.mock import patch

from scripts import agentmail_message_auth as auth


def message(**overrides):
    return {
        "from": "Person <person@example.com>",
        "labels": ["received"],
        "authentication_results": {"dmarc": "pass", "dmarc_domain": "example.com"},
        **overrides,
    }


class AgentMailMessageAuthTests(unittest.TestCase):
    def test_accepts_only_aligned_provider_authentication(self) -> None:
        self.assertEqual(auth.authenticated_sender(message()), "person@example.com")
        self.assertEqual(auth.authenticated_sender(message(
            authentication_results={"dkim": "pass", "dkim_domain": "example.com"}
        )), "person@example.com")
        self.assertIsNone(auth.authenticated_sender(message(
            authentication_results={"dkim": "pass", "dkim_domain": "evil.example.com"}
        )))
        self.assertIsNone(auth.authenticated_sender(message(
            authentication_results={"spf": "pass", "spf_domain": "attacker.example"}
        )))
        self.assertIsNone(auth.authenticated_sender(message(
            authentication_results={"dkim": "pass"}
        )))

    def test_rejects_unauthenticated_or_missing_verdicts(self) -> None:
        self.assertIsNone(auth.authenticated_sender(message(labels=["received", "unauthenticated"])))
        self.assertIsNone(auth.authenticated_sender(message(labels=["sent"])))
        self.assertIsNone(auth.authenticated_sender(message(authentication_results={})))
        self.assertIsNone(auth.authenticated_sender(message(authentication_results=None)))
        self.assertIsNone(auth.authenticated_sender(message(**{"from": "a@example.com, b@example.com"})))

    def test_fetch_uses_fixed_api_and_encoded_message_id(self) -> None:
        with patch.object(auth, "api_request", return_value={"message_id": "<a/b@example.com>"}) as request:
            result = auth.get_message("inbox@example.com", "<a/b@example.com>")
        self.assertEqual(result["message_id"], "<a/b@example.com>")
        request.assert_called_once_with(
            "/inboxes/inbox%40example.com/messages/%3Ca%2Fb%40example.com%3E"
        )

    def test_rejects_mismatched_provider_message_id(self) -> None:
        with patch.object(auth, "api_request", return_value={"message_id": "different"}):
            with self.assertRaises(ValueError):
                auth.get_message("inbox@example.com", "expected")


if __name__ == "__main__":
    unittest.main()
