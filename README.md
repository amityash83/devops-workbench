# DevOps notes

My personal learning and documentation: fixes and how-tos collected while working on AWS infrastructure.
One topic per file, grouped by folder. Each note says what the problem was, why it happened, the fix,
and how to check it.

**Never put secrets here**: no passwords, private keys, tokens or secret values. Commands are fine; nothing specific to an employer, client, product or project (use placeholders).

## Index

### Terraform
- [Plugin cache: stop `.terraform` folders filling the disk](terraform/plugin-cache-and-disk-space.md) — 10 Dec 2026

### Git
- [Personal repo next to work repos: two GitHub accounts on one machine](git/personal-repo-two-github-accounts.md) — 10 Dec 2026

### Tools
- [Local ops scripts: what each does, the config file, new machine setup](tools/local-scripts.md) — 10 Dec 2026
  (scripts in [`tools/bin/`](tools/bin/), example config [`tools/config.example.env`](tools/config.example.env))

### Claude Code
- [Skills, agents and commands: what each does, how they are linked into `~/.claude`](claude/README.md) — 12 Dec 2026

## Adding a note

1. Pick (or create) a folder: `terraform/`, `aws/`, `certificates/`, `ci/`, `ecs/`, `jira/`, `tools/` …
2. Name the file after the topic, e.g. `aws/ecs-circuit-breaker.md`.
3. Start with: *Learned: <date> · Applies to: …*, then **Symptom → Cause → Fix → Result / check → Good to know**.
4. Add a line to the index above.
