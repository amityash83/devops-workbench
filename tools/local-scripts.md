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
| `daily-brief` | Morning facts across all envs: **apply freeze** at the top (a rule in the apply skip file on main that blocks a whole env: since when, reason, that env's stacks changed on main since, module changes included), ECS, alarms, certificates, RDS maintenance, ECS host AMI vs newest CIS release, open branches; with a GitHub token also open PRs (checks, review requests) and the drift issue; GitHub part (open PRs, drift issue, **apply workflow**: last run failed and which stacks it didn't apply, plans waiting for approval) uses GH_TOKEN / GITHUB_TOKEN_FILE or your `gh auth login` | No |
| `daily-brief-save [--show\|--list]` | Runs daily-brief and saves dated reports (used by the timer) | Writes reports only |
| `tf-plan-many [--envs a,b] <stack>...` | Parallel `terraform plan` (`-lock=false`, not saved) for several stacks or the same stack in several envs; one line each: No changes / Plan x/y/z (flags DESTROY/REPLACE) / the error in plain words. `--show` lists changed resources. ECS stacks get the live image tag | No (plan only) |
| `promote-stack <stack>... <to-env> [--write [--overwrite]] [--check] [--diff]` | Copies live stacks to another environment and replaces the per-env values in one pass (account id, profile, env name, DNS label, CIS host type, provider tags learned from that env). Lists what to review: AWS ids, ARNs, IPs/CIDRs, changed comments, leftover source-env words, missing remote state, newer module pins, docs to update. `--check`: fmt, validate, `STACK_CHECK_CMD`, apply order | **Yes, with `--write`** (new files in the repo only; existing targets need `--overwrite`). Dry run by default |
| `traffic-report <env> [--since 7d] [--alb public\|private] [--flow]` | Requests per client IP per day from the load balancer access logs (S3), with flags: public load balancer reached outside the edge proxy ranges (`EDGE_RANGES_TFVARS`), new busy IPs (needs 48 h+ of history), day/hour spikes, scanning (4xx, probe paths, tool user agents), 5xx days. Per target service and host name too. `--flow` adds connection attempts rejected by security groups (VPC flow logs), with the resource each was aimed at. Counts only; query strings and IDs removed | No |
| `db-activity <env> [--since 7d] [--db id]` | Who used each RDS database: per client IP, user and database per day (pgaudit WRITE/DDL/ROLE), schema and permission changes, failed logins and errors (values masked), connections on 5432 from flow logs (reads included), max connections. The network section covers only the instance's own IP (from its endpoint). Flags unknown sources, new user and client pairs, app credentials used from a WorkSpace, DDL/ROLE batches, failed logins. Statement text is never fetched. About 4 Logs Insights queries per run (~2.5 GB scanned in dev) | No |
| `app-attacks <env> [--since 7d] [--no-alb\|--no-app]` | Application attack signs. From the load balancer logs: SQL injection, XSS, path traversal, command injection, SSRF, Log4Shell/template injection, scanner tools, odd HTTP methods (URL decoded twice), directory busting, ID/folder enumeration, login/MFA POST volume, floods (per IP per minute, site-wide peaks). From the app logs: login audit (failures per IP/user, spraying, failures then success, MFA failures) and attacks that reached a service, with the status it returned. Shows the matched token only, never the query string; user IDs as short hashes. Says so when a Logs Insights row cap is hit | No |
| `app-attacks <env> --csv FILE [--csv-ips]` | Same checks, plus a shareable CSV: one row per date (UTC) × signal (DDoS, brute force, reconnaissance, SQL injection, XSS, traversal, command injection, SSRF, Log4Shell, protocol abuse, baseline) × activity × service, with event count, unique IPs, source kind, allowed/rejected/5xx, daily peak, rule, status (Detected / Below threshold / None observed / Not checked) and severity. Login checks ignore service-to-service hops inside the VPC. With `--csv-ips`: top 5 source IPs and names per row, plus `<file>-sources.csv` (one row per source IP, 50 per row then a '(N more IPs)' summary; `--sources-max 0` lists all; Source Kind `corporate` for addresses in `~/.config/workbench/known-sources.txt` (VPN, proxy, NAT egress) or reverse DNS ending in CORPORATE_DNS_SUFFIXES. Source Name: AWS resource label, former ECS host, WorkSpace computer name via reverse DNS, edge proxy range + its DNS name, or reverse DNS). Application column = `APP_NAME`. On login rows, "Detected" means at least one IP crossed the threshold that day, while the counts cover all login traffic that day (stated in Notes) | No |
| `signals-summary <csv>... [--out FILE] [--owner NAME] [--no-names]` | One-sheet review summary from app-attacks CSVs (any environments): Application, Traffic Type, Resource Type, Signal Type, Activity Type, Activity Location, Owner, All Envs, Scope, Activity (per env counts and daily maximum), What has been reviewed, Any High Signal Events. Five requested rows plus suggested ones (flood/spike, spraying/MFA/takeover, traversal, command injection, SSRF, Log4Shell, scanners, protocol abuse). Application comes from the input CSVs, Owner defaults to your login name; files that are not main app-attacks CSVs (e.g. `*-sources.csv`) are skipped | No |
| `api-endpoints [env...] [--observed 7d] [--out PREFIX]` | API endpoint inventory, public and private, all environments by default. `-routes.csv`: every listener rule (exposure, listener, certificate names, priority, host/path/method conditions, action, target group, ECS service, container port, health check, healthy targets) plus DNS names (Route 53 records + PUBLIC_HOST_<env>); load balancers not starting with `ALB_NAME_PREFIX_PATTERN` are marked. `-observed.csv` (with `--observed`): host + method + path template actually called, per service, with status mix, client IPs, first/last seen | No |
| `logs-csv <env> [--since 7d] [--row LOGINS] [--max-rows N] [--out DIR] [--from-plan plan.json]` | Saves every LOGS dashboard panel (logins, app requests, database, network, SFTP) as one CSV per panel, using the dashboard's saved queries so the numbers match the dashboard. Before the dashboard is applied, `--from-plan` reads the queries from `terraform show -json <plan>`. Times in UTC; files open in Excel | No |
| `sftp-activity <env> [--user u] [--since 7d] [--files]` | Who used our SFTP server(s): logins, source IPs, clients, uploads/downloads, deletes/renames, errors, auth failures (Transfer structured logs, Logs Insights). `--files` adds paths | No |
| `sftp-finish <env> [--server id] [--no-probe]` | What is left on an SFTP server after its apply: AWS-generated host key still presented (prints the delete command), DNS name resolves to the endpoint, presented fingerprint = managed key (ssh-keyscan, from inside the network), users have keys and homes; prints the login test line. Exit 0 = all done | No (prints commands only) |
| `ticket-checks [KEY...] [--list] [--json]` | Runs the live checks listed per ticket (`~/.config/workbench/ticket-checks.conf`, example `tools/ticket-checks.example.conf`) and gives a verdict per ticket: closable / confirm (only manual items left) / split (only `[prod]` items left) / open. Commands must be read-only (workbench read-only scripts, `aws describe/list/get`, `gh view/list/api` GET, read-only `git`); no shell | No |
| `tracker-lint [--checks] [--json]` | Finds out-of-date rows in the "Active work" table of the tracker (`TRACKER_FILE`, default `<IAC_REPO>/WORK_STATUS.md`): merged/closed PRs still listed as to do, branches merged or with no commits of their own, an old "updated" date, cells longer than `TRACKER_MAX_CELL` (300) and log entries older than 7 days (→ tracker-archive); `--checks` adds ticket-checks verdicts. Never edits the tracker | No (runs `git fetch`) |
| `promotion-status <repo> [--commit SHA] [--env E] [--limit N] [--json]` | For an app or job repo (local clone, or folder name under `REPOS_DIR`): commits in the first env's branch not yet in the later env branches (cherry-picks count as promoted), and which build each env really runs: ECS services (primary deployment) and scheduled ECS jobs (EventBridge rules targeting the env's cluster), image tag mapped to the build workflow's run (`image_tag: ${{ github.run_number }}`) and to the commit built from `branch_name` (`≈` when a manual run was started from another branch). Flags an env running an older build than its branch tip, and a newer build that isn't running ("image built ✓, deploy ✗"). `--commit` = is that commit in each branch and in each running image. Exit 0 in sync, 1 something pending, 2 couldn't check | No (runs `git fetch`; `--no-fetch` skips it) |
| `doc-drift [--repo PATH] [DOC...] [--json]` | Stale claims in a repo's docs, checked against the code: repo paths named in the text that don't exist (suggests the right upper/lower case), convention values in HCL examples the code never uses (provider `version`, `required_version`, `ca_cert_identifier`, `volume_type`, `region`), `backend "s3"` keys and `default_tags` keys that differ from the code. Default doc set: top-level `*.md`, `docs/`, `.github/`, READMEs, `*_ACCOUNT_INFO.md`; the tracker, `*archive*` and changelogs are skipped. Findings are hints, never edits | No |
| `deploy-readiness <env> <service> [--repo APP] [--json]` | Can this ECS service be deployed to this env: name length, stack exists, listener priority (priorities.md + free on our load balancers), placement constraints match attributes the env's hosts really have, `<env>/<service>` and other `<env>/…` secrets named in the stack exist (service secret parsed as JSON, never shown; value not read in `SECRET_VALUE_SKIP_ENVS`), observability entry present / commented out / due to uncomment, ECS service state; `--repo` adds the env's build (promotion-status). Verdict ready / look / not ready | No |
| `brief-facts [--since 3d] [--days N] [--json]` | One call for the morning brief: runs daily-brief, ticket-checks, tracker-lint and tracker-brief in parallel and keeps only what needs attention (health per env, freeze, branches/PRs to act on, ticket verdicts, tracker findings, active rows, log follow-ups). ~8 KB instead of ~47 KB of separate outputs plus the tracker | No (runs `git fetch`) |
| `tracker-brief [--followups] [--width N] [--json]` | Compact view of the tracker's Active table (item → next step ⏳ waiting, cut to --width) and follow-up lines from recent log entries. Used by the SessionStart hook (~2.9 KB instead of ~8 KB per session) | No |
| `tracker-archive [--days 7] [--apply]` | Moves dated log entries older than N days from the tracker to its archive (`TRACKER_ARCHIVE_FILE`, default `<tracker>-archive.md`), verbatim, under a "Moved from … on <date>" line. Backups in `~/.cache/workbench/tracker-archive/` | **Yes, with `--apply`** (the two local files). Dry run by default |
| `change-window [env] [--plan] [--md FILE] [--json]` | Checklist for one env's change window (default the last env): freeze and stacks changed since, open PRs touching the env (directly, or through shared modules), drifted stacks from the drift issue, tracker rows waiting for the window, health and hosts to roll; all stacks in apply order (`STACK_ORDER_CMD`) with who applies each (CI or the skip file's reason); before / after / rollback steps. `--plan` adds a read-only plan per stack and flags destroy/replace | No (plans only with `--plan`; writes `--md FILE`) |
| `encryption-report <env>... [--all] [--only rds,s3,...] [--csv FILE]` | Encryption at rest per resource (RDS + manual snapshots, S3, Secrets Manager, log groups, EBS volumes + account default, SNS, SQS, DynamoDB, ECR, EFS, ElastiCache, Backup vaults, SSM SecureString): NONE / AWS-owned / SSE-S3 / AWS-managed / CMK with the key alias, plus how a switch to a CMK works for that service (in place or new resource, what happens to existing data). Bolt resources only unless `--all`. Exit 1 if anything is not on a CMK | No |
| `secret-check <env>/<svc>` | Checks a Secrets Manager secret's values without printing them (length and hash only) | No |
| `secret-check <name> --expect …` | Format checks for non-service secrets: `private-key` (whole value is a plain-text key: not JSON, line breaks intact, not PuTTY, no passphrase; prints the fingerprint of the **public** half), `FIELD=ssh-public-key` (`<type> <base64>`, with fingerprint), `FIELD=int`, `FIELD=nonempty`, `keys:A,B,C`. Names without `env/` get the profile from an env word in the name, or `--env` | No |
| `run-job <env> <name> [--run] [--task id] [--full]` | Scheduled ECS job (EventBridge rule with an ECS target): shows what the schedule runs and a summary of the last run; `--run` starts one task with the schedule's exact settings, waits, summarises the log. Summary keeps level, event, numbers and error text only (no paths or names); `--full` = raw lines. `--list` = all scheduled jobs in the env | **Yes, with `--run`** (one task). Read-only otherwise |
| `drift-triage --from-issue` / `<stacks>` | Fresh plan per drifted stack (from the open drift issue, or given stacks), each change classified: tags-only / known (rules in `KNOWN_DRIFT_FILE`) / replace / other (attribute names only), plus a hint from state-file time vs last commit: "merged but not applied" or "changed outside Terraform". `--json` for agents. Plans go to a temp folder and are deleted; terraform's working data to `TF_CACHE_DIR`, not the repo | No (plan only) |
| `claude-backup [--with-sessions] [--encrypt]` | Backs up Claude Code's user setup (settings, CLAUDE.md, hooks, skills, agents, commands, per-project memory, MCP definitions redacted), the workbench config (no token files) and `BACKUP_EXTRA_PATHS` to one archive in `BACKUP_DIR`; scans for credential-like content first. `--restore FILE` (dry run) / `--apply` puts it back on another machine, renaming project folders for the new home folder and OS | Writes the backup (and prunes beyond `BACKUP_KEEP`); restore only with `--apply` (overwritten files saved first) |
| `cert-import <env> [bundle] [--import]` | Splits a certificate bundle, checks it, and imports it into ACM over the same ARN | **Yes, with `--import`** (asks first) |

**Inventory scripts** (`tools/inventory/`, not linked in `~/.local/bin`; see `tools/inventory/README.md`). Without `-p`, they cover every account in `$IAC_REPO/.github/terraform-accounts.conf`.

| Script | What it does | Changes anything? |
|---|---|---|
| `tools/inventory/vpc_inventory.sh [-p prof] [-f csv]` | Every VPC per account: name, ID, CIDR, default or not | No |
| `tools/inventory/ec2_inventory.sh [-p prof] [-s running,stopped] [-f csv]` | Every EC2 instance, any state: used by ECS / EKS / ASG / standalone, IaC tags, ECS cluster, agent, tasks | No |
| `tools/inventory/ecs_instance_inventory.sh [-p prof] [-f csv]` | Only instances registered to an ECS cluster (shorter view of the above) | No |
| `tools/inventory/replace_ecs_instances.sh -p prof -c cluster [-n] [-y]` | Replaces ECS hosts **one at a time** (drain, terminate, wait for the replacement). `roll-ecs-hosts` does the same in one batch | **Yes** (`-n` = dry run) |

Helpers (not run directly): `_cfg.sh` (bash loader), `_cfg.py` (Python loader), `_tracker.py` (tracker table + log entries), `_iac.py` (apply skip rules, freeze, stacks affected by changed files incl. local modules; used by daily-brief and change-window), `_tf.py` (terraform runs: git settings, terraform binary, live image tag, error lines; used by `tf-plan-many` and `drift-triage`), `_alblogs.py` (load balancer access logs from S3, edge proxy ranges) and `_net.py` (Logs Insights queries, network interface labels, known sources).

Outside `tools/bin/` (not symlinked, doesn't read the config): `scripts/collect_review_evidence.py --output-dir DIR …` collects read-only evidence for a security review (S3, RDS, ECS, CloudTrail settings via `get-*`/`describe-*` calls; WAF, IdP and CSPM exports given as files) and writes a `summary.md`. `--help` lists the inputs. Changes anything? No (writes only to `--output-dir`).

## The config file

`~/.config/workbench/config.env`, mode 600. Uses `KEY="value"` lines, read by bash (`source`) and by Python
(parsed, never executed).

- `{env}` in a `*_PATTERN` value is replaced with the environment name, e.g. `AWS_PROFILE_PATTERN="myorg-{env}"`.
- Per-environment values use `KEY_<env>`, e.g. `ACCOUNT_prod`, `LIVE_DIR_staging`, `PUBLIC_HOST_dev`.
- `~` and `$HOME` are expanded. Commands (`$(...)`, backticks) are refused.
- `ENVS` decides which environment names the scripts accept.
- `WORKBENCH_CONFIG=/path/other.env <script> …` uses another file, e.g. for a test.
- `AMI_OWNER` / `AMI_NAME_FILTER` (daily-brief AMI line): copy them from the ECS cluster stack's AMI data source.
- `DB_ADMIN_CIDRS` (db-activity, app-attacks, optional; default `10.0.0.0/22`): networks people connect to the databases from (WorkSpaces / management VPC), space separated.
- `HUMAN_WRITE_ENVS` (db-activity, optional; default `preprod prod`): environments where writes by a person are flagged.
- `APP_LOGIN_PATHS`, `APP_FLOOD_PER_MIN` (300), `APP_DIRBUST_404_PER_10MIN` (30), `APP_ENUM_IDS` (50) (app-attacks, optional): login endpoint regex and thresholds.
- `APP_NAME` (app-attacks CSV, optional): the Application column.
- `EDGE_PROXY` (optional): display name of the CDN / WAF in front of the public load balancer. `EDGE_RANGES_TFVARS` (traffic-report, app-attacks, optional): tfvars file under `LIVE_DIR_<env>` whose `ingress_cidr_blocks` are the edge proxy's ranges; unset = bypass check skipped.
- `ALB_NAME_PREFIX_PATTERN` (api-endpoints, optional): load balancers not starting with it are marked as other naming.
- `LOGS_DASHBOARD_PATTERN` (logs-csv, required by it): dashboard name; `KNOWN_SOURCES_FILE`, `CORPORATE_DNS_SUFFIXES` (app-attacks `--csv-ips`, optional): how corporate sources are recognised.
- `GITHUB_TOKEN_FILE` (daily-brief GitHub part): path of the token file, never the token itself.
- `APPLY_SKIP_FILE` (daily-brief freeze line, optional; default `.github/terraform-apply-skip.conf`): the apply skip file in `IAC_REPO`, one `<regex> <reason>` per line; a rule matching any stack under an env's `LIVE_DIR_<env>` is shown as that env's apply freeze.
- `DOC_DRIFT_GLOBS`, `DOC_DRIFT_EXCLUDE`, `DOC_DRIFT_VALUE_ATTRS` (doc-drift, optional): docs to check, docs to skip, and the attributes whose values are a repo-wide convention (space separated globs / names).
- `ECS_SERVICES_DIR` (default `ecs-services`), `SERVICE_NAME_MAX` (28), `OBSERVABILITY_GLOB` (`observability/*/terraform.tfvars`), `SECRET_VALUE_SKIP_ENVS` (default: the last env) (deploy-readiness, optional).
- `TRACKER_ARCHIVE_FILE`, `TRACKER_FOLLOWUP_WORDS`, `TRACKER_MAX_CELL` (tracker-archive, tracker-brief, tracker-lint, optional) and `CHANGE_WINDOW_WORDS` (change-window, optional, regex; default `change window|freeze|after the freeze`).
- `REPOS_DIR` (promotion-status, optional; default the folder that holds `IAC_REPO`): where repo clones given by name are found. `PROMOTION_BRANCH_<env>` (optional): the env's branch when the build workflows don't say (`branch_name`); default the env name, `main`/`master` for the last env.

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

## Unusual traffic: Logs Insights queries for the console

`traffic-report` covers this from the terminal. The same checks by hand, in CloudWatch → Logs Insights:

- **Rejected connections from public IPs, per IP and day** (log group `/aws/vpc-flow-log/<env>-vpc`, or whatever yours is called):
  ```
  filter action = "REJECT" and not isIpv4InSubnet(srcAddr, "10.0.0.0/8") and not isIpv4InSubnet(srcAddr, "172.16.0.0/12")
  | stats count(*) as attempts, count_distinct(dstPort) as ports by srcAddr, datefloor(@timestamp, 1d) as day
  | sort attempts desc | limit 50
  ```
  Many ports from one IP is a port scan. It was blocked, so no harm was done.
- **Accepted traffic from public IPs to anything other than 443 or 80** (should be empty):
  ```
  filter action = "ACCEPT" and not isIpv4InSubnet(srcAddr, "10.0.0.0/8") and not isIpv4InSubnet(srcAddr, "172.16.0.0/12")
    and dstPort not in [443, 80] and dstPort < 32768
  | stats count(*) by srcAddr, dstAddr, dstPort | sort `count(*)` desc | limit 50
  ```
- **Requests per hour for one service** (app log group `/ecs/<cluster>/<svc>`; client IPs here are the load balancer's, so use it for volume, not for who sent the requests):
  ```
  filter logger = "uvicorn.access" and message not like /health/
  | stats count(*) as requests by bin(1h) | sort @timestamp
  ```

The load balancer access logs (client IP, URL, user agent) are in S3, not CloudWatch, so only `traffic-report` reads them. Behind an edge proxy / WAF, the public load balancer sees the proxy's IPs, not the real users; the real client IPs are in the proxy's own logs.

## Good to know

- **Git modules over SSH:** `plan-service` and `tf-plan-many` set `GIT_CONFIG_*` env vars for their own run (`GIT_MODULES_OVER_SSH=1`). Child git processes inherit them, so Terraform's module clones use SSH too; no global git setting needed.
- **No SSH key on the machine (e.g. a Windows VDI):** set `GIT_MODULES_OVER_SSH="0"` and `GIT_MODULES_VIA_GH="1"`; `tf-plan-many` and `drift-triage` then clone modules over HTTPS with the `gh auth login` session, and always set `core.longpaths=true` (Windows "Filename too long"). `plan-service` (bash) still uses only the SSH setting.
- **Windows + tfenv:** `~/.tfenv/bin/terraform` is a bash script that Python can't start; `_tf.py` uses `~/.tfenv/versions/<selected>/terraform.exe` instead (or `TERRAFORM_BIN`).
- **Personal data:** `sftp-activity --files`, `svc-logs`, `traffic-report`, `db-activity`, `app-attacks`, `api-endpoints --observed`, `signals-summary` and `logs-csv` in preprod/prod can show customer or personal data. Keep that output in your terminal.
- **Edit the scripts in `tools/bin/`.** The links pick up changes at once. Never copy a script back over a link.
- The Python scripts run with `python3 -I`, so they add their own folder to `sys.path` to find `_cfg.py`.
  They also turn off `__pycache__`, so the folder stays clean.
- `tools/systemd/` holds the reference copy of the timer units. The live copies are in `~/.config/systemd/user/`.
  After changing them: `systemctl --user daemon-reload`.
- **Repo:** this folder goes into a *private* personal repo. `config.env` is never committed, only the example.
  See [git/personal-repo-two-github-accounts.md](../git/personal-repo-two-github-accounts.md).
 
## Moving to another machine (Claude Code + workbench)

There is no built-in sync of `~/.claude` between machines. Three layers:

1. **Git** (already): this repo (scripts, skills, notes) and the infra repo. Clone them, then run "New machine setup" above
   and the skill links in [`claude/README.md`](../claude/README.md).
2. **`claude-backup`** for what git doesn't hold: `~/.claude` settings, hooks, memory, MCP definitions, the workbench
   config, local-only files (`BACKUP_EXTRA_PATHS`), and with `--with-sessions` the transcripts.
3. **Re-create, don't copy:** Claude Code login (`/login`), AWS credentials/SSO, `gh auth login`, the GitHub token file.

Schedule it (daily):
```bash
# Linux: crontab -e
30 18 * * 1-5  $HOME/.local/bin/claude-backup --with-sessions --encrypt >> $HOME/.cache/claude-backup.log 2>&1
```
```powershell
# Windows (Task Scheduler), Git Bash's python3:
schtasks /Create /SC DAILY /ST 18:30 /TN claude-backup /TR "\"C:\Program Files\Git\bin\bash.exe\" -lc 'python3 -I ~/code/devops-workbench/tools/bin/claude-backup --with-sessions --encrypt'"
```
`--encrypt` in a scheduled run needs `BACKUP_PASSPHRASE_FILE` (mode 600, outside `BACKUP_DIR`). Keep the passphrase
somewhere you can reach when the machine is gone (password manager).

Restore on the new machine: `claude-backup --restore <file>` (dry run), then `--apply`. Overwritten files go to
`~/.claude-restore-<time>/` first. `--map OLD=NEW` if repos live at a different path.

**Where to keep backups:** transcripts contain whatever was shown in the sessions (command output, ticket text,
sometimes data). Use storage your company approves for that (company OneDrive / network share), not this personal
repo or a personal cloud drive. 