# Folloze LinkedIn Engine

Daily LinkedIn posts delivered to your inbox. Built on your voice. Folloze brand where it counts.

---

## What this does

- Generates one LinkedIn post per day, Monday through Friday
- Delivers it to your email every morning
- Personalizes to your role and communication style
- Follows the 2/5 rule: 2 Folloze-branded posts per week, 3 personal brand posts

---

## Requirements

- ChatGPT Plus **or** Claude.ai Pro
- Gmail connected as a connector
- Google Docs connected as a connector
- 10 minutes for first-time setup

---

## Setup

### Step 1 — Connect your connectors

**ChatGPT Plus:**
Settings → Connectors → Connect Gmail and Google Drive

**Claude.ai:**
Settings → Integrations → Add Gmail MCP and Google Docs MCP

If you don't see these options, reach out to your IT admin — both are approved for Folloze employees.

### Step 2 — Create a new Project

**ChatGPT Plus:**
Left sidebar → Projects → New Project → paste the full contents of `SYSTEM-PROMPT.md` into the project instructions field

**Claude.ai:**
Left sidebar → Projects → New Project → paste the full contents of `SYSTEM-PROMPT.md` into the project instructions field

Name the project: `LinkedIn Post Engine`

### Step 3 — Run setup

In your new project, start a new conversation and type exactly:

```
set me up
```

Answer the questions. Takes about 5 minutes. At the end, you'll get a Google Doc URL — save that link.

### Step 4 — Schedule your daily post

**ChatGPT Plus (recommended for daily automation):**

Go to ChatGPT → look for "Scheduled Tasks" or say to ChatGPT: "Schedule a daily task for me." Set it up with:

- Schedule: Daily, 9:00 AM your local time
- Message: `Today's post. Tracking doc: [paste your Google Doc URL here]`

**Claude.ai / cron job:**

Claude.ai does not support scheduled tasks. You have two options:
- Run it manually each Monday with `weekly posts. Tracking doc: [your doc URL]` to get all 5 posts for the week at once
- Set up a cron job if you have terminal access (ask @trey.harnden for the setup script)

### Step 5 — Done

Posts land in your inbox. Copy and paste into LinkedIn.

---

## Manual commands

Open your LinkedIn Post Engine project and type any of these:

| Command | What it does |
|---------|--------------|
| `set me up` | First-time setup wizard |
| `today's post. Tracking doc: [URL]` | Generate and email one post |
| `weekly posts. Tracking doc: [URL]` | Generate and email 5 posts for the week |
| `status. Tracking doc: [URL]` | Show your calendar status |
| `update my voice. Tracking doc: [URL]` | Redo your voice profile |

---

## Questions

Slack @trey.harnden or drop a note in the team channel.
