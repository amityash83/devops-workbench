---
name: pr-review
description: Review or validate a pull request in the user's Terraform infrastructure repo (the infra repo named in ~/.config/workbench/context.md). Use whenever the user asks to check, review, validate or "look at" a PR number or branch in that repo, asks whether a PR is safe to merge or apply, or what a PR will change — even if they only say "check PR 135" or "can you validate #121".
---

# Infra PR review

Goal: tell the user whether the PR is safe to merge, what it will change in each account, and exactly how
to roll it out. The plan against **current main** is the evidence; the diff alone is not enough.

First read `~/.config/workbench/context.md` (or `$WORKBENCH_CONTEXT`): infra repo path, profiles, and the
**Infra repo conventions** section (title rule, scripts, sensitive stacks, who applies what). Account IDs:
`ACCOUNT_<env>` in `~/.config/workbench/config.env` (read when needed; never copy IDs into a repo).
Read-only work only: never commit, push, apply or comment on the PR yourself; give the user commands and draft text.

## 1. Get the PR without touching the user's checkout

```bash
git fetch -q origin "+refs/pull/<N>/head:refs/remotes/origin/pr-<N>"
git log --format='%h %an %s' origin/main..origin/pr-<N>     # commits, author, titles
mb=$(git merge-base origin/main origin/pr-<N>); git rev-list --count $mb..origin/main   # how far behind
git diff --stat $mb origin/pr-<N>
git merge-tree --write-tree origin/main origin/pr-<N> >/dev/null && echo merges-clean
```
Work in a scratch worktree with the PR **merged onto current origin/main** (in the session scratchpad),
and remove it at the end: `git worktree add --detach <dir> origin/main && git -C <dir> merge --no-edit origin/pr-<N>`.
Delete the `pr-<N>` ref afterwards. A stale local `main` gives false plans: always plan from the merged worktree.

## 2. Checks (all of them, every time)

1. **Title.** Apply the PR title rule from the context to the PR title and each commit subject. Invented
   scopes fail the title check. (`pr-status <N> --title "…"` checks it too.)
2. **Plan every affected stack**, per account, from the merged worktree:
   - plain stacks: `AWS_PROFILE=<profile> terraform init` + `plan -lock=false`,
     with `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=url.git@github.com:.insteadOf GIT_CONFIG_VALUE_0=https://github.com/`
     for pinned `git::` module sources. Several stacks or envs at once: `tf-plan-many`.
   - ECS service stacks: `plan-service <env> <svc>` (live image tag; warns on unexpected task definition
     replacement). Run it with `INFRA_REPO=<worktree>`.
   - A module change: plan a few stacks that use it in **each** environment; with a new feature off by default
     they must show **No changes**.
   - Report each stack as `add/change/destroy` and name what changes; a stack that errors because an upstream
     output isn't applied yet (e.g. "Unsupported attribute" on remote state) means the PR must be split.
3. **Destroys / replaces.** Use the repo's destroy-list script if the context names one (or read
   `will be destroyed` / `must be replaced`). List every one; say whether intended; name the label needed.
4. **Launch template / user_data changes** (ECS cluster): decode both versions (base64 + gunzip) and diff.
   Say plainly that **existing hosts don't change until rolled** (runbook from the context, or
   `roll-ecs-hosts <env>`); never suggest an ASG instance refresh unless the context allows it.
5. **Cross-stack links that remote state doesn't show** (a stack graph built from `terraform_remote_state`
   misses them): a service routed through an ALB whose security group isn't allowed on the cluster; security
   group IDs, ARNs or secret names typed into tfvars; DNS names. Check whenever a PR adds a listener rule, ALB
   or service; past incidents are in the context.
6. **Stacked PRs.** If the branch contains commits of another unmerged PR, or uses module inputs that aren't on
   main yet, its checks fail until that PR merges: say so and give the merge order.
7. **Secrets and data.** Never print secret values; key names only. Flag anything touching the sensitive
   stacks listed in the context (databases, buckets with data, KMS, IAM/OIDC).

## 3. Who applies what (for the rollout section)

Take it from context → Infra repo conventions → Who applies what (CI vs by hand per environment, change
window, stacks never applied from CI, which accounts the PR plan covers).

## 4. Answer format

Lead with the verdict in one line, then:

1. **What it does** — one or two sentences, author, number of files.
2. **Checks** — merges clean? (main N commits ahead); plan per stack (`env/stack: a/c/d — what`); destroys/replaces.
3. **Findings** — ranked: must fix (e.g. title scope), should fix, nits. Each with the file:line and the fix.
4. **Rollout** — merge order, then per environment: who applies, the expected plan, anything to do after
   (host roll, service deploy, a second PR).

Offer to draft a PR comment (for the user to post). Keep it short: the user reads the verdict and the findings.
