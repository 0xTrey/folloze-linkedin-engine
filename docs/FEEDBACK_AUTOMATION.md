# Feedback Automation

This repo includes a lightweight feedback sync path for LinkedIn draft replies.

## What it does

When a team member replies with explicit guidance like:

- `More direct`
- `Less product language`
- `Write more for RevOps leaders`
- `Use more customer stories`

the local automation will:

1. normalize the feedback
2. map the sender email back to that person's tracking doc
3. append the normalized guidance to `## Influence / Preferences`
4. append a dated note to `## Feedback Log`

Simple reactions like `thanks`, `looks good`, and `posted` are ignored.

## Tracking doc markers

The tracking doc created by [SYSTEM-PROMPT.md](/Users/treyharnden/Projects/folloze-linkedin-engine/SYSTEM-PROMPT.md) includes these required markers:

- `[[PREFERENCES_END]]`
- `[[FEEDBACK_LOG_END]]`

Do not remove them. The scripts use those markers for safe updates.

## Current recommendation

Use the poller as the durable path today.

The webhook server is included for future public ingress, but if this machine still does not have a public AgentMail webhook target attached, the poller is the reliable option.

## Scripts

### Process one reply directly

```bash
python scripts/process_feedback_reply.py \
  --sender-email person@company.com \
  --subject "Re: [LinkedIn Draft] Trey Harnden 2026-04-03" \
  --body-text "More direct. Less product language. Write more for RevOps leaders."
```

### Poll an AgentMail inbox

```bash
python scripts/agentmail_feedback_poller.py \
  --inbox-email your-agentmail-inbox@domain.com
```

The poller reads each candidate's full AgentMail message before changing a Doc.
It requires a received message with an SPF, DKIM, or DMARC pass for the exact sender domain from
AgentMail's `authentication_results`. Unauthenticated, spam, blocked, old
messages without verdicts, and messages without a full text body are held for
manual review. The subject token and `From` address alone are not proof of a
reply. Set `AGENTMAIL_API_KEY` or provide the `agentmail-api` macOS Keychain
item for these reads.

Useful flags:

- `--dry-run`
- `--process-all`
- `--subject-token "[LinkedIn Draft]"`

### Run the webhook receiver

The poller remains the default. Use the webhook only after AgentMail has a reachable HTTPS endpoint and a signing secret. Install the webhook verifier, set the secret in the server environment, then start the receiver:

```bash
python -m pip install -r requirements-webhook.txt
export LINKEDIN_FEEDBACK_WEBHOOK_SECRET="<AgentMail webhook signing secret>"
export AGENTMAIL_API_KEY="<AgentMail API key>"
python scripts/feedback_webhook.py \
  --port 8091
```

Endpoint:

- `POST /agentmail/linkedin/feedback` on `127.0.0.1:8091` by default. Use `--host` only behind HTTPS ingress that forwards the raw body and Svix headers and limits connections.

The receiver requires AgentMail's `whsec_` signing secret, verifies its Svix headers, then fetches the full message and checks the sender authentication verdict before processing. It accepts at most 256 KiB per request and 32 active requests. Duplicate `event_id` values are skipped after completion. If lookup, authentication, or processing fails after a claim, the event stays held in `data/feedback/webhook-events.sqlite3` for manual reconciliation. Check the event log and tracking doc before deciding whether to reprocess; an uncertain Google Docs write is never repeated automatically. Run either the poller or webhook for an inbox, not both. [AgentMail's webhook reference](https://docs.agentmail.to/webhooks-overview) explains signatures and retries; [Get Message](https://docs.agentmail.to/api-reference/inboxes/messages/get) defines the authentication verdicts.

## Matching logic

The processor finds the tracking doc by looking for:

- Google Docs whose title contains `LinkedIn Engine`
- a `Delivery email:` line that matches the sender email

That makes the email address the stable identity key.

## Local event log

Processed feedback is also written to:

- `data/feedback/events.jsonl`
- `data/feedback/processed-ids.json`
