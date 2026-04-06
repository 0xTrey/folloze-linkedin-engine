# Folloze LinkedIn Engine

LinkedIn drafts for the Folloze team, rooted in the same-day Folloze blog brief and adapted to each person's voice, role, and audience.

## What changed

- The Folloze blog is now the upstream source of truth for scheduled LinkedIn content.
- The engine reads the same-day social brief from `https://www.folloze-blog.com/social-briefs/latest.json`.
- Default cadence is `3-day` (`Mon/Wed/Fri`).
- Users can opt in to `5-day` (`Mon-Fri`).
- The old 20-topic calendar is gone.
- Tracking docs now store voice, role angle, preferences, feedback log, and post history.
- LinkedIn posts never include the blog URL.

## Requirements

- ChatGPT Plus or Claude.ai Pro
- Gmail connected
- Google Docs or Google Drive connected
- 10 minutes for first-time setup

## Setup

### 1. Create the project

Create a new project in ChatGPT or Claude and paste in the full contents of [SYSTEM-PROMPT.md](/Users/treyharnden/Projects/folloze-linkedin-engine/SYSTEM-PROMPT.md).

### 2. Run first-time setup

Type:

```text
set me up
```

Answer the questions. The engine will create a tracking doc for that person.

### 3. Schedule the daily run

Use the same scheduled prompt every weekday at `9:30 AM` local time:

```text
Today's post. Tracking doc: [paste the tracking doc URL]
```

The engine will:

- send `Mon/Wed/Fri` only for `3-day` users
- send `Mon-Fri` for `5-day` users
- skip off-cadence days automatically

## Tracking doc model

Each tracking doc stores:

- profile fields
- voice
- role angle
- influence / preferences
- feedback log
- post history

The doc also includes automation markers that local feedback scripts use. Do not remove them.

## Daily behavior

On an active publish day the engine:

1. reads the tracking doc
2. fetches the same-day social brief
3. adapts the shared theme to the user's role and preferences
4. emails the draft
5. appends to post history

If the same-day brief is unavailable, fallback order is:

1. personal fallback post
2. customer story fallback

## Feedback automation

This repo also includes local scripts that can sync explicit email feedback back into the tracking doc when replies are routed through an AgentMail-monitored inbox.

Files:

- [scripts/process_feedback_reply.py](/Users/treyharnden/Projects/folloze-linkedin-engine/scripts/process_feedback_reply.py)
- [scripts/agentmail_feedback_poller.py](/Users/treyharnden/Projects/folloze-linkedin-engine/scripts/agentmail_feedback_poller.py)
- [scripts/feedback_webhook.py](/Users/treyharnden/Projects/folloze-linkedin-engine/scripts/feedback_webhook.py)
- [docs/FEEDBACK_AUTOMATION.md](/Users/treyharnden/Projects/folloze-linkedin-engine/docs/FEEDBACK_AUTOMATION.md)

## Manual commands

- `set me up`
- `today's post. Tracking doc: [URL]`
- `status. Tracking doc: [URL]`
- `update my voice. Tracking doc: [URL]`
- `update my preferences. Tracking doc: [URL]`
