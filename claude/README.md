# Claude Code skills, agents and commands

*Learned: 12 Dec 2026 · Applies to: Claude Code on my laptop/VM, infra work*

The files here are the real copies. Claude Code finds them through symlinks in `~/.claude/`, the same way
`tools/bin/` is linked into `~/.local/bin/`. Edit them here, and the change applies at the next Claude session.

| Folder | Linked as | What it is |
|---|---|---|
| `skills/<name>/SKILL.md` | `~/.claude/skills/<name>` | Instructions Claude loads when a request matches the `description` |
| `agents/<name>.md` | `~/.claude/agents/<name>.md` | Subagents (see below) |
| `commands/<name>.md` | `~/.claude/commands/<name>.md` | `/name` slash commands (none yet) |

The folder is `claude/`, not `.claude/`. A `.claude/` folder would also load them as project skills inside this
repo, so they would show up twice here. They are user-level so they work from any repo, mainly the infra repo.

The skills are generic. Every org-specific fact (hosts, Jira site and IDs, repo conventions, history) lives in
`~/.config/workbench/context.md` (or `$WORKBENCH_CONTEXT`), which each skill reads first. Template:
[`context.example.md`](context.example.md). The real file is never committed.

## Skills

| Skill | Use it for | Changes anything? |
|---|---|---|
| `morning-brief` | Daily check: unhealthy services, alarms, certificates, branches, Jira, top 3 for today | No |
| `pr-review` | Is a PR in the infra repo safe to merge, what it changes, how to roll it out | No (gives commands only) |
| `status-report` | What I did / what's pending / what's next, for stand-up or a weekly report | No |
| `jira-update` | Draft Jira comments, tasks, transitions | **Yes**, posts to Jira after I approve the draft |
| `cert-renewal` | Check, renew or import ACM certificates | No (read-only checks; gives me the import commands to run) |

## Agents

Subagents run in their own context on a cheaper model (`model: sonnet`) and return only a short answer, so long
plan and log output stays out of the main session. plan-reviewer and aws-investigator are read-only by instruction; routine-pr edits the clone on a new branch but never commits. The user-level deny rules and the
Bash guard hook apply to them too. They read `context.md` (General: product scope, lower vs higher envs).

| Agent | Use it for | Answer |
|---|---|---|
| `plan-reviewer` | "plan these stacks", "what would this change in preprod", before a change window | ≤15 lines: verdict SAFE / REVIEW / BLOCK, per stack +/~/-, destroys and replaces named, SG/IAM/network watch list, apply order |
| `aws-investigator` | unhealthy/restarting service, failed deploy, job not running, "is X live in env Y" | ≤12 lines: cause, evidence, next step, confidence |
| `routine-pr` | small infra PRs: uncomment an observability entry, priority row, secret shell, tfvars value to the next env, pinned module bump | branch from origin/main + change + offline checks + read-only plan; returns commit/push commands, PR title and body. **Changes files in the clone** (new branch); never commits or pushes. Refuses module changes, new stacks, destroys, frozen envs |

Windows without symlinks: copy `agents/*.md` to `~/.claude/agents/` after editing (as for the skills).

## New machine setup

```bash
R=~/code/devops-workbench/claude
mkdir -p ~/.claude/skills ~/.claude/agents ~/.claude/commands
install -m 600 "$R"/context.example.md ~/.config/workbench/context.md   # then fill it in (skip if it exists)
for d in "$R"/skills/*/;  do [ -d "$d" ] && ln -sfn "${d%/}" ~/.claude/skills/"$(basename "$d")"; done
for f in "$R"/agents/*.md "$R"/commands/*.md; do
  [ -f "$f" ] && ln -sfn "$f" ~/.claude/"$(basename "$(dirname "$f")")"/"$(basename "$f")"
done
ls -la ~/.claude/skills ~/.claude/agents ~/.claude/commands
```

## Good to know

- **Nothing org-specific and no secrets in these files**: no account IDs, hostnames, repo or product names,
  Jira IDs. Put them in `context.md` or `config.env` and refer to the section or key.
- `~/.claude/skills/synced/` holds Anthropic's built-in skills. It is managed by Claude and does not belong here.
 