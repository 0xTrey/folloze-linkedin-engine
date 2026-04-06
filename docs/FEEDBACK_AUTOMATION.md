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

Useful flags:

- `--dry-run`
- `--process-all`
- `--subject-token "[LinkedIn Draft]"`

### Run the webhook receiver

```bash
python scripts/feedback_webhook.py \
  --port 8091
```

Endpoint:

- `POST /agentmail/linkedin/feedback`

If you have a shared secret configured for AgentMail, pass it with:

```bash
export LINKEDIN_FEEDBACK_WEBHOOK_SECRET="your-secret"
```

## Matching logic

The processor finds the tracking doc by looking for:

- Google Docs whose title contains `LinkedIn Engine`
- a `Delivery email:` line that matches the sender email

That makes the email address the stable identity key.

## Local event log

Processed feedback is also written to:

- `data/feedback/events.jsonl`
- `data/feedback/processed-ids.json`
