# Workbench context — EXAMPLE with placeholders. The skills read the real file:
#   ~/.config/workbench/context.md   (or the path in $WORKBENCH_CONTEXT)
# Copy this file there, chmod 600, and fill in your own facts. Never commit the real file.
# No secrets here either: no passwords, keys or tokens. IDs, hostnames and process notes are fine.

## General
- Product in scope: <product name>. Skip other workloads that share the AWS accounts.
- AWS: profile pattern and region as in config.env. Expired SSO → `aws sso login --profile <profile>`.
- Lower environments (Claude may run scripts that show log, traffic or data content): <dev, staging>. Higher
  (masked health checks and describe/list calls only; the user runs content scripts): <preprod, prod>.
- Time zone for anything shown to the user: <e.g. Europe/London>.
- Infra repo: `~/code/<infra-repo>` (GitHub `<org>/<infra-repo>`). Other repos: <…>.
- Tracker: `WORK_STATUS.md` in the infra repo root (gitignored).
- Themes for grouping a report: <theme>, <theme>, …

## Morning brief
- Known patterns that need no re-investigation: <service + symptom = cause>.
- Schedule if asked: <time and cron>.

## Infra repo conventions (PR review)
- PR title rule: <e.g. Conventional Commits; allowed scopes>.
- Destroy list / stack graph scripts: <paths>. Label needed for destroys: <label>.
- Host roll runbook: <path>.
- Cross-stack links remote state doesn't show, past incidents: <…>.
- Sensitive stacks: <…>.
- Who applies what per environment (CI vs by hand, change window, never-from-CI list): <…>.

## Certificates
| Type | Names | Renews by itself? |
|---|---|---|
| `IMPORTED` (<CA> via <portal>) | <public hosts> | No — request + import by hand |
| `AMAZON_ISSUED` (DNS-validated) | <hosts> | Yes, if DNS validation works |
| `PRIVATE` (Private CA) | <hosts> | Yes, if the CA is active and shared |
- Edge (CDN/WAF) vs origin certificate: <…>.
- Monitoring (dashboard, alarm names, runbook): <…>.
- Process: <how certificates are requested, downloaded, imported>. Download layout: <…>.
- CSR subject: `/C=<country>/O=<organisation>/CN=<host>`.

## Jira
- Site: `<site>.atlassian.net` (cloudId `<site>.atlassian.net`). Project `<KEY>`.
- User's account id: `<accountId>`.
- Required fields on create: <e.g. customfield id and value>.
- Epics: <name> `<KEY-n>`, …
- Transition ids: In Progress `<id>`, In Review `<id>`, Blocked `<id>`, Done `<id>`, To Do `<id>`.
- Other quirks: <…>.
 