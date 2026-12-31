"""Shared helpers about the infrastructure repo (IAC_REPO) for daily-brief and change-window.

freeze_part(repo)                 rules in the apply skip file (APPLY_SKIP_FILE) that block a whole env
skip_rules(repo)                  all rules of the apply skip file: [(regex, reason)]
stacks_from_files(repo, files, live)  stacks under `live` affected by changed files (directly or through local modules)
changed_stacks(repo, since, live)     the same for every file changed on origin/main since a commit
All read origin/main through git (fetch first if you need it current). Read-only.
"""
import os
import re
import subprocess

from _cfg import cfg


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout if r.returncode == 0 else ""


def skip_rules(repo):
    path = cfg.get("APPLY_SKIP_FILE", ".github/terraform-apply-skip.conf")
    out = []
    for raw in git(repo, "show", f"origin/main:{path}").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        rule, _, reason = line.partition(" ")
        try:
            out.append((re.compile(rule), rule, reason.strip(), raw.rstrip()))
        except re.error:
            continue
    return out


def _graph(repo):
    calls, roots = {}, set()
    for l in git(repo, "grep", "-n", "-E", r'^\s*source\s*=\s*"\.\.?/', "origin/main", "--", "*.tf").splitlines():
        m = re.match(r'origin/main:(.+?):\d+:\s*source\s*=\s*"([^"]+)"', l)
        if m:
            d = os.path.dirname(m[1])
            calls.setdefault(d, set()).add(os.path.normpath(os.path.join(d, m[2])).replace(os.sep, "/"))
    for l in git(repo, "grep", "-n", "-E", r'backend\s+"s3"', "origin/main", "--", "*.tf").splitlines():
        m = re.match(r"origin/main:(.+?):\d+:", l)
        if m:
            roots.add(os.path.dirname(m[1]))
    return calls, roots


def stacks_from_files(repo, files, live, graph=None):
    """Stacks under `live` (dirs with an s3 backend on origin/main) affected by `files`: a file in the stack, or
    a module it calls by local path (directly or through other modules). Returns paths relative to `live`."""
    files = [f for f in files if f]
    if not files:
        return []
    calls, roots = graph or _graph(repo)
    live = live.strip("/")
    roots = {r for r in roots if r.startswith(live + "/")}
    memo = {}

    def hit(d, seen=()):
        if d not in memo:
            memo[d] = any(f.startswith(d + "/") for f in files) or \
                any(t not in seen and hit(t, seen + (d,)) for t in calls.get(d, ()))
        return memo[d]
    return sorted(r[len(live) + 1:] for r in roots if hit(r))


def changed_stacks(repo, since, live, graph=None):
    files = git(repo, "diff", "--name-only", f"{since}..origin/main").splitlines()
    return stacks_from_files(repo, files, live, graph)


def freeze_part(repo):
    """Rules in the apply skip file that block a whole env -> [{env, rule, reason, since, changed_stacks}]."""
    path = cfg.get("APPLY_SKIP_FILE", ".github/terraform-apply-skip.conf")
    out, graph = [], None
    for rx, rule, reason, raw in skip_rules(repo):
        for env in cfg.envs:
            live = cfg.raw.get(f"LIVE_DIR_{env}")
            # a whole-env rule matches a made-up stack path under the env (no stack-specific word in it)
            if not live or not rx.search(f"{live.strip('/')}/zz-any/zz-stack"):
                continue
            add = git(repo, "log", "-1", "--format=%H%x09%cs", f"-S{raw}", "origin/main", "--", path).strip()
            sha, _, since = add.partition("\t")
            graph = graph or _graph(repo)
            stacks = changed_stacks(repo, sha, live, graph) if sha else []
            out.append({"env": env, "rule": rule, "reason": reason, "since": since or None,
                        "commit": sha[:12] or None, "changed_stacks": stacks})
    return out


def who_applies(repo, stack_path, rules=None):
    """(who, reason) for a stack path relative to the repo: the first non-whole-env skip rule that matches."""
    for rx, rule, reason, _ in rules if rules is not None else skip_rules(repo):
        if rx.search(stack_path) and not any(rx.search(f"{(cfg.raw.get(f'LIVE_DIR_{e}') or '#').strip('/')}/zz-any/zz-stack")
                                             for e in cfg.envs):
            return "not CI", f"{rule}: {reason}"
    return "CI", ""
 