---
name: status-report
description: Summarise the user's infrastructure work for a period — what was done, what's in progress, what's blocked on whom, what's next — from the infra repo's git history, open PRs, Jira tickets and the WORK_STATUS.md tracker. Use whenever the user asks "what did I do this week", "what activities did I perform", "what's pending", "what next", for a stand-up or status update, a weekly report, or a summary for their manager.
---

# Status report

Gather facts first, then write one short report. Every item must come from a source checked now; no guesses.
First read `~/.config/workbench/context.md` (or `$WORKBENCH_CONTEXT`) for the repos, tracker and report themes.

## Sources

The infra repo from the context (and, if relevant, the other repos it lists).

1. **Merged work:** `git fetch -q && git log --since=<start> --format='%h %cs %s' origin/main` (merge commits name the PR).
2. **Open PRs:** `git ls-remote origin 'refs/pull/*/head'` and the user's pushed branches not on main
   (`git branch -r --no-merged origin/main`); for each, whether it's merged, waiting, or stacked on another.
3. **Jira:** `assignee = currentUser() AND updated >= -<N>d` and `statusCategory = "In Progress"` (site and
   fields: context → Jira). Note who each blocked ticket waits on.
4. **Tracker:** the tracker file from the context — the latest items for decisions, findings and things done
   outside git (applies by hand, AWS changes, Jira comments).
5. **Live state, only to confirm an item** (e.g. "applied in prod?"): a quick read-only AWS check.

## Report format

```
## <Period> (<start> – <end>)

### Done
- <Ticket> <one line: what, where (env)> — PR #…, <evidence: applied / validated / closed>

### In progress / waiting
| Item | Status | Waiting on | Next step |

### Blocked on others
- <Ticket>: <who> — <what we need>; last update <date>

### Next
1. … (in the user's priority: close in-progress tickets before starting new ones)
```
- Group by theme (themes listed in the context) when there are many items.
- Name environments and accounts precisely; name PRs with repo and number.
- For a stand-up, a "short" version: 3 bullets done, 3 next, blockers.
- For text going to someone else (manager, team), add `Written for: …` above it in the reply, write in the
  user's voice, and **never mention Claude or AI**.

## Also useful

When asked "which of this was repetitive", add a section listing repeated tasks with a suggested script,
skill or CI change for each, and the local scripts that already exist (`plan-service`, `tf-plan-many`,
`ecs-wait`, `roll-ecs-hosts`, `git prune-merged`).
