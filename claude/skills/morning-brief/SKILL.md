---
name: morning-brief
description: The user's daily morning brief for their infrastructure work — what needs attention today across dev/staging/preprod/prod (unhealthy services, failed deploys, alarms, expiring certificates), open branches and PRs (conflicts, behind main), Jira tickets that can be closed or are blocked on whom, open follow-ups from WORK_STATUS.md — ending with the top 3 things to do today. Use whenever the user says "morning brief", "brief", "what's up today", "start my day", "what should I do today", "anything broken", "daily check", or a scheduled morning run fires, even without the word brief.
---

# Morning brief

Read-only. First read `~/.config/workbench/context.md` (or `$WORKBENCH_CONTEXT`): product scope, profiles,
infra repo, tracker, time zone, known patterns. Then gather facts (all four sources, in parallel where
possible) and write ONE short brief. Every line must come from a source checked now. Takes ~1 minute; the
reader should get it in 60 seconds.

## Rules (from the user — non-negotiable)

- Read-only: no applies, no AWS changes, no commits/pushes, no Jira posts or transitions. Suggest; the user acts.
- Product scope only (context → General): skip other workloads in shared accounts; never propose work on them.
- Never print secret values. Never send preprod/prod logs to external services.
- Priority order for "today": broken prod > broken preprod > **close in-progress tickets** > unblock others
  (send what they wait for) > new work. Don't suggest starting new tickets while in-progress ones are closable.

## 1. All facts — one command

```bash
brief-facts            # health, freeze, branches, PRs, ticket verdicts, tracker lint, active work, follow-ups
brief-facts --since 3d # Mondays (covers the weekend); --days 5 for older log follow-ups; --json to parse
```
It runs daily-brief, ticket-checks, tracker-lint and tracker-brief in parallel (~1–2 min) and keeps only what
needs attention. Use it instead of running those separately or reading the tracker file: open the tracker
only to explain a specific row. `daily-brief` alone (below) when you need the full per-env detail.
Read-only, ~10 s. Exit 0 clear / 1 look / 2 problems. Covers per env: ECS running vs desired, deployments
failed or stuck, problem events (health-check kills), unhealthy targets on our load balancers, alarms in
ALARM (our names only), certificates on our load balancers expiring within 45 days, RDS maintenance,
ECS host AMI (new release available / hosts not rolled to the launch template);
remote branches not merged into main (PR number, ahead/behind, conflicts); and, if a GitHub token is set
(GH_TOKEN/GITHUB_TOKEN or `GITHUB_TOKEN_FILE` in config.env), open PRs and the open drift issue.
A "GitHub IP allow list blocks this machine" line means git/GitHub was not checked (off the allowed network): say so in one line.
A "❄ <env> apply freeze" line at the top means CI doesn't apply that env (change freeze): put it first under
**Health** as one line, with the stacks waiting for the freeze to end; don't suggest applying them.

For anything it flags as ✗ in staging/preprod/prod, dig one level with `svc-health <env> <svc> --since 24h`
(and `svc-logs <env> <svc> --errors --since 24h` for dev/staging only) to give the likely cause in one line.
Known patterns (context → Morning brief): name them instead of re-investigating.
An account read error (expired SSO) → tell the user the `aws sso login` command (context → General) and continue.

## 2. Jira (site and fields: context → Jira; how to post: jira-update)

- `assignee = currentUser() AND statusCategory = "In Progress" ORDER BY updated DESC`
- `assignee = currentUser() AND statusCategory = "To Do" AND (duedate <= 14d OR priority in (Highest, High))`
- Search with `fields: ["summary", "status", "issuetype", "updated"]` only (no `parent`; see jira-update →
  "Keep Jira calls small").
- Ticket verdicts (closable / confirm / split / open) are in brief-facts' Tickets section (ticket-checks).
  Read a ticket's last comment only when it has no checks or the verdict needs explaining. Classify as
  **closable now**, **closable after a confirmation / by splitting off prod**, **waiting on <team/person>**
  (and since when), or **mine to do**.
- Due dates within 7 days go to the top.
- Connector reminders listed in context → Jira: give them once.

## 3. Tracker

From brief-facts: "Tracker to update" (tracker-lint findings) → list as "tracker to update"; "Active work" and
"Follow-ups in the log" give the open items. Read the tracker file itself only for a row you need to explain.
Drop items already done per git/Jira/AWS.
Don't edit the tracker during the brief.

## 4. GitHub (brief-facts' GitHub section)

If it says "not checked", say "GitHub not checked (no token)" in one line.
Otherwise use it: open PRs on the infra repo (review requested from the user, failing checks) and the open
drift issue (label/title "drift") — new drifted stacks only.

## Output format

```
## Brief — <Day DD Mon>, <HH:MM> <TZ>

**Health:** prod ✓ · preprod ✓ · staging ! · dev ✓    (✓ clean, ! look, ✗ problem — one word per env)
- <only the flagged lines, with env, service, cause in plain words, and next step>

**Tickets**
| Ticket | Status | Can close? / waiting on | Next step |
(in-progress first, then due-soon to-do; max ~8 rows)

**Branches / PRs**
- <branch (#PR)>: conflicts / behind N / ready — what to do (pr-status <n> for detail)

**Follow-ups from the tracker**
- <open item> — still open because <fact>

**Today — top 3**
1. … 2. … 3. …   (concrete, by the priority order above; each with the command or ticket)

<one line: optional maintenance / certificates later than 45 days / GitHub not checked>
```
- Skip a section entirely when there's nothing in it (write "nothing" only for Health).
- No raw command output; no ARNs unless needed to act; times in the context's time zone.
- If the user asks for it "short": Health line + top 3 only.

## Scheduling

Scheduled runs (CronCreate) live only in the current Claude session and expire after 30 days. If asked to
schedule: use the time in context → Morning brief (default weekdays ~09:05 local, `5 9 * * 1-5`), prompt
"Run the morning brief", and tell the user it stops when the session closes.
 