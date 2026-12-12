"""Shared config loader for the workbench Python scripts.

Reads ~/.config/workbench/config.env (or $WORKBENCH_CONFIG): KEY=value lines, the same file the bash
scripts `source`. Values are never executed here: quotes are stripped, ~ / $HOME expanded, "{env}" filled in.

Usage in a script (run with python3 -I, so add this folder to the path explicitly):
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    from _cfg import cfg
    cfg.profile("staging"), cfg.cluster("prod"), cfg.envs, cfg.tz, cfg.tzlabel …
"""
import datetime as dt
import os
import re
import sys

DEFAULT = os.path.expanduser("~/.config/workbench/config.env")
EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "config.example.env")


def _die(msg):
    print(f"workbench config: {msg}", file=sys.stderr)
    sys.exit(2)


def _parse(path):
    vals = {}
    for n, line in enumerate(open(path), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r'^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$', s)
        if not m:
            _die(f"{path}:{n}: not KEY=value: {s[:60]}")
        k, v = m[1], m[2].strip()
        if v[:1] in "\"'":
            q = v[0]
            end = v.find(q, 1)
            if end < 0:
                _die(f"{path}:{n}: unclosed quote")
            v = v[1:end]
        else:
            v = v.split(" #", 1)[0].strip()
        if "$(" in v or "`" in v:
            _die(f"{path}:{n}: commands are not allowed in values")
        vals[k] = v
    return vals


class Config:
    def __init__(self, path=None):
        self.path = path or os.environ.get("WORKBENCH_CONFIG") or DEFAULT
        if not os.path.isfile(self.path):
            _die(f"{self.path} not found.\n  Create it from the example:\n"
                 f"    mkdir -p ~/.config/workbench && cp {EXAMPLE} {DEFAULT}\n"
                 f"  then fill in the real values (or set WORKBENCH_CONFIG to another file).")
        self.raw = _parse(self.path)
        self.envs = tuple(self.get("ENVS").split())
        self.region = self.get("AWS_REGION")
        try:
            from zoneinfo import ZoneInfo
            self.tz = ZoneInfo(self.get("TIMEZONE", "UTC"))
        except Exception:
            _die(f"TIMEZONE={self.raw.get('TIMEZONE')!r} is not a known time zone")
        self.tzlabel = dt.datetime.now(self.tz).tzname() or self.raw.get("TIMEZONE", "UTC")

    def get(self, key, default=None, env=None):
        v = self.raw.get(key, default)
        if v is None:
            _die(f"{key} is missing in {self.path} (see {EXAMPLE})")
        v = v.replace("$HOME", os.path.expanduser("~"))
        v = os.path.expanduser(v) if v.startswith("~") else v
        return v.replace("{env}", env) if env else v

    def per_env(self, key, env, default=None):
        return self.get(f"{key}_{env}", default)

    def check_env(self, env):
        if env not in self.envs:
            _die(f"unknown environment '{env}'; ENVS in {self.path} is: {' '.join(self.envs)}")
        return env

    # naming helpers
    def profile(self, env):
        return self.get("AWS_PROFILE_PATTERN", env=env)

    def cluster(self, env):
        return self.get("ECS_CLUSTER_PATTERN", env=env)

    def account(self, env):
        return self.per_env("ACCOUNT", env)

    def alarm_prefix(self, env):
        return self.get("ALARM_PREFIX_PATTERN", "{env}-", env=env)

    @property
    def name_filter(self):
        return self.get("NAME_FILTER").lower()

    @property
    def repo(self):
        return self.get("IAC_REPO")

    def live_dir(self, env):
        return os.path.join(self.repo, self.per_env("LIVE_DIR", env))

    def env_of_profile_prefix(self, name):
        """'staging/api-svc' -> 'staging' if it is a known env, else None."""
        p = name.split("/", 1)[0]
        return p if p in self.envs else None


cfg = Config()
