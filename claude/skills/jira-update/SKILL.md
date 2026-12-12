---
name: jira-update
description: Draft and, after the user approves, post Jira updates for the user's infrastructure work (site, project and fields in ~/.config/workbench/context.md) — status comments, new tasks or stories, closing tickets, moving status, linking PRs. Use whenever the user says "update the ticket", "put it under review", "close <KEY>-…", "create a task for …", "what tickets can be closed", or mentions a ticket key in connection with progress, even without the word Jira.
---

# Jira updates

First read `~/.config/workbench/context.md` (or `$WORKBENCH_CONTEXT`) → **Jira**: site and cloudId, project,
the user's account id, required fields on create, epics, transition ids and known quirks. Use the Atlassian
MCP tools.

## Rules the user set (non-negotiable)

1. **Show the exact text first; post only after the user approves it.** "Update the ticket", "close it" or
   "create it" in reply to a draft counts as approval of that draft. Without a draft on screen, draft first.
   Edits to a posted comment: show the changed lines, then update the same comment (`commentId`).
2. **Never mention Claude, AI, assistants or automation** in anything posted (comments, descriptions, titles).
   Write as the user, in plain team language.
3. Status changes only when asked, or as part of an approved "close it" / "put it under review".
4. Product scope only (context → General): don't create or suggest tickets for other workloads.

## Facts that save lookups

All in the context: assignee account id for new tickets, required fields on create, epics (put a new task
under its epic with `parent`), where new tickets land, transition ids (still call `getTransitionsForJiraIssue`
before transitioning), tickets not visible to this account, connector reminders to give once per session.

## Writing the update

Start the message that shows a draft with one line: `Written for: the team following <KEY-n> in Jira.`

Comment shape (markdown):
```
**Status update (<Mon DD>)**   or   **<Short headline> (<Mon DD>)**

* What was done — concrete: names, environments, accounts, PR numbers (repo + #).
* Evidence of validation — what was checked and the result (HTTP 200, healthy targets, plan No changes …).
* **Remaining** — each item with who it waits on (team / person / request number).
* Next step.
```
- Facts must be checked live before they go in (state, versions, ARNs, hostnames) — don't copy from memory.
- No secret values, no private keys, no internal session details. ARNs, hostnames and request numbers are fine.
- Keep it short: a reader should get it in 30 seconds. Details live in PRs.
- New tickets: small description (what, which account, done-when); put long detail in a first comment.
- **@mention someone** (it notifies them): post with `contentFormat: "adf"` and a
  `{"type":"mention","attrs":{"id":"<accountId>","text":"@Name"}}` node; markdown can't mention. Get the
  accountId from the ticket's reporter/assignee or `lookupJiraAccountId`. In ADF the `code` mark can't be
  combined with `strong` (Jira returns INVALID_INPUT).

## "What can be closed?"

Search `assignee = currentUser() AND statusCategory = "In Progress"` (and `"To Do"` if asked). For each, read
the description and comments, check the remaining items live (AWS, git, logs), and sort into:
closable now (with evidence) · closable after a small step · waiting on others (name who) · epics.

## After posting

Report the comment id / ticket key and new status in one line, and add an entry to the tracker file (context
→ General) with the date, ticket, comment id and what changed.
