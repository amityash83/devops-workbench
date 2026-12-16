# Repository instructions

## Scope

This is a private, generic DevOps workbench containing personal operations notes, command-line
scripts, Claude skills, and systemd reference units. Keep it free of secrets and organization-specific
values. Real infrastructure names and personal context belong outside the repository.

## Build, validation, and smoke checks

There is no build system, package manifest, automated test suite, or configured linter. Validate each
changed file directly:

```bash
# Bash syntax
bash -n tools/bin/<bash-script>

# Python syntax, for one file
python3 -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' tools/bin/<python-script>

# Script interface
tools/bin/<script> --help
# git-prune-merged is also its Git subcommand; for help use:
tools/bin/git-prune-merged --help
```

For `cert-import`, the no-argument, `help`, `guide`, and `list` forms are its interface instead of
normal `--help`.

Run smoke checks with the placeholder configuration rather than real credentials:

```bash
WORKBENCH_CONFIG=tools/config.example.env daily-brief --no-aws --no-git --no-github
WORKBENCH_CONFIG=tools/config.example.env cert-import list
```

There is no full-suite command and no framework-specific single-test command. Use one script's
syntax check plus its targeted `--help` or read-only smoke command.

## Architecture

- `tools/bin/` contains standalone Bash and Python 3 operations scripts. Scripts are normally installed
  by symlinking them into `~/.local/bin/`; edit the files in `tools/bin/`, never copy a script over a
  symlink.
- `tools/bin/_cfg.sh` and `tools/bin/_cfg.py` are shared configuration loaders. Bash scripts source
  `_cfg.sh`; Python scripts import `_cfg.py`. Both read the same `KEY="value"` configuration format.
- `tools/bin/_alblogs.py` and `tools/bin/_net.py` hold shared access-log and network/AWS helper code.
- `tools/config.example.env` documents every supported key with generic placeholders.
- `tools/local-scripts.md` is the user-facing inventory of scripts and their safety/side-effect behavior.
- `tools/systemd/` contains reference copies of the daily brief units. Live user units belong under
  `~/.config/systemd/user/`.
- `claude/` contains the real Claude skill files. They are symlinked under `~/.claude/`; keep this folder
  named `claude/`, not `.claude/`, because this repository is for user-level skills rather than project
  skills.
- `scripts/collect_review_evidence.py` is a separate read-only evidence collection workflow.
- Markdown notes are one topic per file under folders such as `terraform/`, `git/`, and `tools/`.

## Configuration and script conventions

- The real configuration is `~/.config/workbench/config.env`, or `$WORKBENCH_CONFIG`. It is never
  committed and must never contain secrets. Every new key used by a script belongs in
  `tools/config.example.env` with a placeholder.
- Bash scripts use `#!/usr/bin/env bash`; Python scripts use `#!/usr/bin/python3 -I`. Python scripts
  add their own real directory to `sys.path`, and set `sys.dont_write_bytecode = True` before importing
  shared helpers.
- `_cfg.py` parses values; it does not execute configuration. It supports `{env}` patterns and
  `KEY_<env>` values. `~`, `$HOME`, `ENVS`, `AWS_REGION`, and `TIMEZONE` are part of the shared
  configuration contract.
- New or changed helper keys should use an existing accessor from `_cfg.py` or `_cfg.sh` when possible.
- Scripts that can change infrastructure or local state must be dry-run/read-only by default. Mutating
  operations require an explicit flag such as `--apply`, `--delete`, or `--import`.
- Every script should expose useful `--help` text. Preserve existing exit behavior: `2` for config or
  usage errors, and script-specific exit codes for operation outcomes such as `ecs-wait`, `pr-status` and the report scripts (`traffic-report`, `db-activity`, `app-attacks`: 2 = something flagged).
- AWS scripts use environment-specific profiles and clusters from the config. Preserve account/cluster
  identity checks in scripts that mutate infrastructure.
- Use `boto3` and AWS CLI as established by the script type. Avoid global configuration changes; for
  Terraform module SSH behavior, preserve inherited `GIT_CONFIG_*` environment variables.
- Masked or personal data must remain masked in terminal output and generated reports when it appears
  in logs, URLs, access records, or security evidence.

## Repository content conventions

- Add a Markdown note under the appropriate topic folder. Start it with
  `*Learned: <date> · Applies to: …*`, then `Symptom → Cause → Fix → Result / check → Good to know`,
  and add one dated entry to the matching section in `README.md`.
- When a script is added or changed, update the table in `tools/local-scripts.md`, including the
  "Changes anything?" column.
- Keep names, accounts, ARNs, hosts, Jira IDs, repository names, and product names out of committed
  files. Use neutral placeholders and put real values in `config.env` or `claude/context.example.md`
  section templates.
- Claude skill files must hold generic workflows only. Organization facts belong in
  `~/.config/workbench/context.md` (or `$WORKBENCH_CONTEXT`) and in the template
  `claude/context.example.md` if a new category is introduced.
- When adding or changing a Claude skill, update `claude/README.md` and ensure the corresponding
  symlink setup remains applicable.
- After changing `tools/systemd/` reference units or copying them into a live user configuration, run
  `systemctl --user daemon-reload`.
