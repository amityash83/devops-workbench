# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

Personal DevOps notes plus the local ops scripts and Claude skills used day to day. It is a *private* personal repo and kept **generic**: nothing specific to an employer, client, product or project. Three parts:

- **Notes**: Markdown, one topic per file, grouped by folder (`terraform/`, `git/`, `tools/`, and later `aws/`, `certificates/`, `ci/`, `ecs/`, `jira/` …).
- **Claude skills**: `claude/`, see below.
- **Scripts**: `tools/bin/`, a mix of bash and Python 3. They are symlinked into `~/.local/bin/`, so an edit here takes effect right away. Edit the files in `tools/bin/` and never copy a script back over a symlink.

**No secrets anywhere in this repo**: no passwords, private keys, tokens or secret values. Names, ARNs and commands are fine. The real `~/.config/workbench/config.env` and `~/.config/workbench/context.md` are never committed, only `tools/config.example.env` and `claude/context.example.md`.

**Nothing org-specific either**: no company, client, product or project names, hostnames, account IDs, ticket keys, Jira IDs or repo names. Use neutral words ("the infra repo", "our load balancers", `example.com`, `api-svc`). Real values belong in `config.env` (scripts) or `context.md` (skills). Before committing, grep for the real names you know, e.g. with the terms you keep in `context.md`.

## Writing notes

- File name = topic, e.g. `aws/ecs-circuit-breaker.md`.
- Start with `*Learned: <date> · Applies to: …*`, then sections **Symptom → Cause → Fix → Result / check → Good to know**.
- Add a line for each new note to the index in `README.md`, under its folder heading, with the date.
- If you add or change a script, update the table in `tools/local-scripts.md`, including the "Changes anything?" column.

## Claude skills, agents, commands

`claude/skills/<name>/SKILL.md`, `claude/agents/*.md` and `claude/commands/*.md` are the real files, symlinked into `~/.claude/`. They are user-level, used from other repos. Keep the folder named `claude/`, not `.claude/`, so they don't load twice as project skills. Edit them here. Skills hold the generic workflow only; every org fact (hosts, Jira site and IDs, repo conventions, incident history) goes in `~/.config/workbench/context.md` (or `$WORKBENCH_CONTEXT`), which each skill reads first. A new kind of fact gets a section in `claude/context.example.md` too. When you add or change one, update the table in `claude/README.md` and make the symlink.

## Script architecture

**No company-specific values in the scripts.** Accounts, AWS profiles, cluster/ASG names, hosts, the IaC repo path, the time zone and so on all come from one config file: `~/.config/workbench/config.env`, or the file named in `$WORKBENCH_CONFIG`. Every new key must also go into `tools/config.example.env` with a placeholder value.

The config file is read two ways, and both must keep working:
- `tools/bin/_cfg.sh`: bash scripts source it with `. "$(dirname "$(readlink -f "$0")")/_cfg.sh"`. It provides `cfg_env_ok <env>`, `cfg_pat <PATTERN_KEY> <env>`, `cfg_env <KEY> <env>`, `cfg_path`, `cfg_need`.
- `tools/bin/_cfg.py`: Python scripts parse the file and never execute it. Use `from _cfg import cfg`, then `cfg.profile(env)`, `cfg.cluster(env)`, `cfg.get(key, env=...)`, `cfg.envs`, `cfg.tz`. It also has `cfg.region`, `cfg.account(env)`, `cfg.repo()`, `cfg.live_dir(env)` and `cfg.check_env(env)`. Look there before adding a new accessor.

`tools/bin/_tf.py` holds the shared terraform helpers (`tf_env`, `tf_init`, `run`, `live_tag`, `needs_image`, `first_error`, `env_of`): git settings for pinned modules (SSH or `gh`), `core.longpaths`, the terraform binary (tfenv on Windows) and an out-of-repo `TF_DATA_DIR`. `tf-plan-many` and `drift-triage` use it; put new terraform-running code there too.

`pr-status` and `git-prune-merged` work from git alone and don't read the config. They act on the current repo, or on `--repo` for `pr-status`. `branch-cleanup` and `repo-checks` work on GitHub through the REST API (`repo-checks --local` or a folder argument reads clones instead) and read the config (`GITHUB_ORG`, `REPO_GLOB`) only when called without repo arguments. `tools/bin/_gh.py` holds their helpers (`token`, `client`, `GitHub.get/pages/delete`, `org_repos`, `parse_slug`, `owner_repo`, `default_branch`); `repo-checks` also needs PyYAML and writes Excel with `tools/bin/_xlsx.py` (standard library only, no openpyxl).

Config rules both loaders enforce: `KEY="value"` lines only; `{env}` in `*_PATTERN` values is filled in with the environment name; per-environment keys are named `KEY_<env>`; `~` and `$HOME` are expanded; `$(...)` and backticks are refused. `ENVS` sets which environment names are valid. A missing config or missing key means exit 2.

Conventions:
- Python scripts use the shebang `#!/usr/bin/python3 -I` (isolated mode). Because of that, the ones that import `_cfg` add their own (realpath) folder to `sys.path` to import `_cfg`, and they turn off bytecode writing so no `__pycache__` appears in `tools/bin/`. Bash scripts use `#!/usr/bin/env bash`.
- Files starting with `_` are helpers. The symlink setup loop skips them.
- Scripts that change things are **dry run / read-only by default** and need an explicit flag (`--apply`, `--delete`, `--import`). Keep it that way for new scripts.
- Every script supports `--help`. `cert-import` instead uses no arguments, `help` or `guide`.
- `git-prune-merged` is run as the git subcommand `git prune-merged`. For its help, run `git-prune-merged --help`, because `git prune-merged --help` looks for a man page that doesn't exist.
- Exit codes: 2 = config or usage error. `ecs-wait` uses 0 = healthy, 2 = tasks failing, 1 = timeout. The report scripts (`traffic-report`, `db-activity`, `app-attacks`) use 0 = nothing unusual, 1 = no data, 2 = something flagged or a source unreadable; `api-endpoints` and `logs-csv` use 2 = some environment or query failed. `repo-checks` uses 1 = a GAP found; `branch-cleanup` 1 = DELETE or REVIEW branches found. Each `--help` states its codes.

`tools/systemd/` holds reference copies of the `daily-brief` user timer (weekdays 09:00; the time zone is set only in the live copy), which runs `daily-brief-save`. The live copies are in `~/.config/systemd/user/`. After changing them, run `systemctl --user daemon-reload`.

## Checking changes

There is no build or test suite. To check a script:

```bash
<script> --help                                        # every script (git-prune-merged: call it by its file name)
bash -n tools/bin/<bash-script>                        # syntax check
python3 -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' tools/bin/<py-script>  # syntax check, no __pycache__
WORKBENCH_CONFIG=tools/config.example.env <script> …  # run against placeholder config
daily-brief --no-aws ; cert-import list                 # smoke tests that don't call AWS
```

Runtime needs: bash, Python 3.9+ with `boto3` (and PyYAML for `repo-checks`), AWS CLI v2 with SSO profiles, git, terraform (`plan-service`), openssl (`cert-import`), and optionally gitleaks (`pr-status`).
 