#!/bin/bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

weekday="$(date +%u)"
hour="$(date +%H)"

if [ "$weekday" -gt 5 ] || [ "$hour" -lt 8 ] || [ "$hour" -gt 18 ]; then
  exit 0
fi

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

cd "$ROOT_DIR"
exec python3 "$SCRIPT_DIR/agentmail_feedback_poller.py" \
  --inbox-email "${LINKEDIN_FEEDBACK_INBOX:-juno@elevationengine.co}"
