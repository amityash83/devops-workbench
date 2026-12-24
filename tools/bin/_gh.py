"""Shared helpers for the scripts that look at GitHub repos (repo-checks, branch-cleanup).

org_repos() lists an org's repos by name glob, parse_slug() turns owner/repo, a URL or a clone into owner/repo.

git side: run git in a repo, find origin's owner/repo and default branch.
API side (optional): a read-only token from GH_TOKEN / GITHUB_TOKEN, else GITHUB_TOKEN_FILE from the
workbench config (mode 600). No token = the scripts work from git alone and say what they skipped.
The config is optional here: these scripts also run without ~/.config/workbench/config.env.
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_TOKEN_FILE = "~/.config/workbench/github-token"


def git(repo, *args, check=False):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r


def owner_repo(repo):
    """'owner/name' of origin if it is on github.com, else None."""
    url = git(repo, "remote", "get-url", "origin").stdout.strip()
    m = re.match(r"^(?:git@github\.com:|ssh://git@github\.com/|https://(?:[^@/]+@)?github\.com/)([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return m[1] if m else None


def default_branch(repo):
    """origin's default branch as 'origin/<name>' (origin/HEAD), falling back to origin/main or origin/master."""
    r = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    git(repo, "remote", "set-head", "origin", "--auto")
    r = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    for b in ("origin/main", "origin/master"):
        if git(repo, "rev-parse", "--verify", "--quiet", b).returncode == 0:
            return b
    return None


def _config_token_file():
    path = os.environ.get("WORKBENCH_CONFIG") or os.path.expanduser("~/.config/workbench/config.env")
    if os.path.isfile(path):
        for line in open(path):
            m = re.match(r'^\s*(?:export\s+)?GITHUB_TOKEN_FILE=["\']?([^"\'#]*)', line)
            if m and m[1].strip():
                return m[1].strip().replace("$HOME", os.path.expanduser("~"))
    return DEFAULT_TOKEN_FILE


def token():
    """(token, problem): GH_TOKEN / GITHUB_TOKEN, then GITHUB_TOKEN_FILE, then the GitHub CLI login
    (`gh auth token`). Both None = no token anywhere."""
    t = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if t:
        return t.strip(), None
    problem = None
    f = os.path.expanduser(_config_token_file())
    if os.path.isfile(f):
        if os.stat(f).st_mode & 0o077:
            problem = f"{f} is readable by others: chmod 600 {f}"
        else:
            t = open(f).read().strip()
            if t:
                return t, None
            problem = f"{f} is empty: paste the token into it (one line), or log in with 'gh auth login'"
    try:
        r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip(), None
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None, problem

class GitHub:
    """Tiny GitHub REST client. get() returns (data, http_status) and never raises; on an error data is
    None and self.last_error holds GitHub's message. tok=None = unauthenticated (public repos, 60 calls/h)."""

    def __init__(self, tok, agent="workbench"):
        self.tok, self.agent, self.last_error, self.last_link, self.calls = tok, agent, "", "", 0

    def request(self, method, path):
        url = path if path.startswith("https://") else f"https://api.github.com/{path.lstrip('/')}"
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": self.agent}
        if self.tok:
            h["Authorization"] = f"Bearer {self.tok}"
        self.calls += 1
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h, method=method), timeout=30) as r:
                body = r.read()
                self.last_error = ""
                self.last_link = r.headers.get("Link") or ""
                return (json.loads(body) if body else {}), r.status
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read() or b"{}").get("message", "")
            except ValueError:
                msg = ""
            if e.code in (403, 429) and e.headers.get("x-ratelimit-remaining") == "0":
                msg = "API rate limit reached" + ("" if self.tok else " (no token: 60 calls/hour)")
            self.last_error = msg or f"HTTP {e.code}"
            return None, e.code
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            self.last_error = f"network: {e}"
            return None, 0

    def get(self, path):
        return self.request("GET", path)

    def delete(self, path):
        return self.request("DELETE", path)

    def pages(self, path, limit=10, key=None):
        """All items of a list endpoint (per_page=100), up to `limit` pages. Returns (items, status).
        Follows the Link rel="next" header, so it works for page- and cursor-paginated endpoints.
        key: the list's field when the endpoint wraps it (e.g. "items" for search, "check_runs")."""
        out, url = [], f"{path}{'&' if '?' in path else '?'}per_page=100"
        for _ in range(limit):
            self.last_link = ""
            data, st = self.get(url)
            if data is None:
                return (out, st) if out else (None, st)
            out.extend(data.get(key, []) if key else data)
            m = re.search(r'<([^>]+)>;\s*rel="next"', self.last_link)
            if not m:
                break
            url = m[1]
        return out, 200


def q(name):
    """URL-quote a branch or path name for an API path (keeps '/')."""
    return urllib.parse.quote(name, safe="/")


def client(agent):
    """(GitHub client, note). Unauthenticated client when there is no token (public repos only)."""
    tok, problem = token()
    note = problem or (None if tok else "no GitHub token (GH_TOKEN / GITHUB_TOKEN / GITHUB_TOKEN_FILE / gh auth login): "
                       "public repos only, 60 calls/hour, no private repos, alerts or settings")
    return GitHub(tok, agent), note


def parse_slug(arg):
    """'owner/repo', a github.com URL, or a local clone folder -> 'owner/repo' (or None)."""
    a = arg.strip()
    m = re.match(r"^(?:https://github\.com/|git@github\.com:)?([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", a)
    if m and not os.path.isdir(os.path.expanduser(a)):
        return f"{m[1]}/{m[2]}"
    p = os.path.expanduser(a)
    return owner_repo(p) if os.path.isdir(p) else None


def org_repos(gh, org, pattern):
    """Repos of an org whose name matches the glob. Returns (list of repo dicts, problem or None).
    Uses the search API with the glob's literal part, then filters by the glob."""
    import fnmatch
    term = max(re.split(r"[*?\[\]]+", pattern), key=len)
    if term:
        items, st = gh.pages(f"search/repositories?q={urllib.parse.quote(f'org:{org} {term} in:name fork:true')}",
                             limit=10, key="items")
    else:
        items, st = gh.pages(f"orgs/{org}/repos?type=all", limit=50)
    if items is None:
        return [], f"listing {org} repos: {gh.last_error}"
    found = sorted((r for r in items if fnmatch.fnmatch(r["name"], pattern)), key=lambda r: r["name"])
    return found, None


def config_repo_list(cfg):
    """Repos listed in the config: REPOS (space / comma separated) plus REPOS_FILE (one per line, # comments)."""
    out = [x for x in re.split(r"[\s,]+", cfg.raw.get("REPOS", "")) if x]
    f = cfg.get("REPOS_FILE", "") if cfg.raw.get("REPOS_FILE") else ""
    if f:
        if not os.path.isfile(f):
            print(f"workbench config: REPOS_FILE {f} not found", file=sys.stderr)
            sys.exit(2)
        for line in open(f):
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(line)
    seen = set()
    return [x for x in out if not (x.lower() in seen or seen.add(x.lower()))]
