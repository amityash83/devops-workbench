# Local ops scripts (workbench)

*Learned: 10 Dec 2026 · Applies to: my laptop/VM, AWS infra work across dev / staging / preprod / prod*

The scripts live in [`tools/bin/`](bin/). `~/.local/bin/<name>` is a symlink to each one, so they are on `PATH`.
Every company-specific value (accounts, profiles, cluster names, hosts, repo path, time zone) is in **one
config file**, `~/.config/workbench/config.env`. The scripts hold no org-specific names themselves.
[`config.example.env`](config.example.env) has the same keys with placeholder values.

Every script explains itself: `<script> --help` (cert-import: no arguments, `help` or `guide`).

## The scripts

| Script | What it does | Changes anything? |
|---|---|---|
| `plan-service <env> <svc> [--tag N]` | `terraform plan` for one ECS service stack with the **live** image tag; prints the apply command | No (plan only) |
| `ecs-wait <env> <svc>` | Waits for an ECS deployment. Exit 0 = done and healthy, 2 = tasks failing, 1 = timeout | No |
| `roll-ecs-hosts <env> [--apply]` | Replaces ECS hosts that are not on the latest launch template (surge, drain, terminate) | **Yes, with `--apply`**. Dry run by default |
| `git prune-merged [--delete]` | Lists or deletes local branches already merged into main (squash merges too) | **Yes, with `--delete`** (local branches only) |
| `svc-health <env> <svc>` | Post-deploy check: deployments, task stops, targets, logs, 5xx, CPU and memory, with a verdict | No |
| `svc-logs <env> <svc> [-f]` | Readable logs of the current tasks. Secrets masked, health checks hidden | No |
| `pr-status <n\|branch>` | PR overview: merged?, ahead/behind, conflicts, fmt, gitleaks, title rule | No (fetches the PR ref) |
| `daily-brief` | Morning facts across all envs: ECS, alarms, certificates, RDS maintenance, ECS host AMI vs newest CIS release, open branches; with a GitHub token also open PRs (checks, review requests) and the drift issue | No |
| `daily-brief-save [--show\|--list]` | Runs daily-brief and saves dated reports (used by the timer) | Writes reports only |
| `tf-plan-many [--envs a,b] <stack>...` | Parallel `terraform plan` (`-lock=false`, not saved) for several stacks or the same stack in several envs; one line each: No changes / Plan x/y/z (flags DESTROY/REPLACE) / the error in plain words. `--show` lists changed resources. ECS stacks get the live image tag | No (plan only) |
| `sftp-activity <env> [--user u] [--since 7d] [--files]` | Who used our SFTP server(s): logins, source IPs, clients, uploads/downloads, deletes/renames, errors, auth failures (Transfer structured logs, Logs Insights). `--files` adds paths | No |
| `secret-check <env>/<svc>` | Checks a Secrets Manager secret's values without printing them (length and hash only) | No |
| `cert-import <env> [bundle] [--import]` | Splits a certificate bundle, checks it, and imports it into ACM over the same ARN | **Yes, with `--import`** (asks first) |

Helpers (not run directly): `_cfg.sh` (bash loader) and `_cfg.py` (Python loader).

## The config file

`~/.config/workbench/config.env`, mode 600. Uses `KEY="value"` lines, read by bash (`source`) and by Python
(parsed, never executed).

- `{env}` in a `*_PATTERN` value is replaced with the environment name, e.g. `AWS_PROFILE_PATTERN="myorg-{env}"`.
- Per-environment values use `KEY_<env>`, e.g. `ACCOUNT_prod`, `LIVE_DIR_staging`, `PUBLIC_HOST_dev`.
- `~` and `$HOME` are expanded. Commands (`$(...)`, backticks) are refused.
- `ENVS` decides which environment names the scripts accept.
- `WORKBENCH_CONFIG=/path/other.env <script> …` uses another file, e.g. for a test.
- `AMI_OWNER` / `AMI_NAME_FILTER` (daily-brief AMI line): copy them from the ECS cluster stack's AMI data source.
- `GITHUB_TOKEN_FILE` (daily-brief GitHub part): path of the token file, never the token itself.

If the file is missing, every script stops with exit 2 and prints the copy command.

## New machine setup

```bash
# 1. scripts on PATH
mkdir -p ~/.local/bin
for f in ~/code/devops-workbench/tools/bin/*; do
  case "$(basename "$f")" in _*) continue ;; esac
  ln -sfn "$f" ~/.local/bin/"$(basename "$f")"
done

# 2. config
mkdir -p ~/.config/workbench && chmod 700 ~/.config/workbench
cp ~/code/devops-workbench/tools/config.example.env ~/.config/workbench/config.env
chmod 600 ~/.config/workbench/config.env
# edit it: real accounts, profile pattern, hosts, repo path …

# 3. optional: daily brief timer (weekdays 09:00)
mkdir -p ~/.config/systemd/user
cp ~/code/devops-workbench/tools/systemd/daily-brief.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now daily-brief.timer
loginctl enable-linger "$USER"     # so it runs without an open session

# 4. check
daily-brief --no-aws ; cert-import list ; systemctl --user list-timers daily-brief.timer
```

Needs: bash, Python 3.9+ with `boto3`, AWS CLI v2 with SSO profiles, git, terraform (plan-service),
openssl (cert-import), and optionally gitleaks (pr-status).

## GitHub token for daily-brief

A fine-grained, read-only personal access token. Only the **path** goes in the config.

1. GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token.
2. Resource owner: the work organisation; Repository access: **Only select repositories** → the infra repo.
3. Permissions (Repository): **Pull requests: Read**, **Issues: Read**, **Checks: Read**, **Commit statuses: Read**
   (Metadata: Read is added by itself). Nothing else. Expiry: 90 days or less.
4. If the org requires approval for fine-grained tokens, wait until an org owner approves it.
5. Save it (no echo into shell history):
   ```bash
   install -m 600 /dev/null ~/.config/workbench/github-token
   read -rs TOKEN && printf '%s\n' "$TOKEN" > ~/.config/workbench/github-token; unset TOKEN
   daily-brief --no-aws --no-git     # github section should list the open PRs
   ```
GitHub's org IP allow list also applies to the API: off the allowed network the section shows that error.

## Good to know

- **Git modules over SSH:** `plan-service` and `tf-plan-many` set `GIT_CONFIG_*` env vars for their own run (`GIT_MODULES_OVER_SSH=1`). Child git processes inherit them, so Terraform's module clones use SSH too; no global git setting needed.
- **Personal data:** `sftp-activity --files` and `svc-logs` in preprod/prod can show customer or personal data. Keep that output in your terminal.
- **Edit the scripts in `tools/bin/`.** The links pick up changes at once. Never copy a script back over a link.
- The Python scripts run with `python3 -I`, so they add their own folder to `sys.path` to find `_cfg.py`.
  They also turn off `__pycache__`, so the folder stays clean.
- `tools/systemd/` holds the reference copy of the timer units. The live copies are in `~/.config/systemd/user/`.
  After changing them: `systemctl --user daemon-reload`.
- **Repo:** this folder goes into a *private* personal repo. `config.env` is never committed, only the example.
  See [git/personal-repo-two-github-accounts.md](../git/personal-repo-two-github-accounts.md).
