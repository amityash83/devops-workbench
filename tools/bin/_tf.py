"""Shared terraform helpers for tf-plan-many and drift-triage (not run directly).

  env_of(path)               env whose LIVE_DIR contains path, or None
  tf_env(env[, data_dir_for]) os.environ copy for terraform in that env: AWS profile, region, git settings
                             for pinned git::https://github.com/ modules (see git_env)
  git_env()                  GIT_CONFIG_* pairs from the config:
                               GIT_MODULES_OVER_SSH=1  https://github.com/ -> git@github.com: (SSH key)
                               GIT_MODULES_VIA_GH=1    HTTPS with the GitHub CLI login (gh auth git-credential)
                             core.longpaths=true always (Windows: module clones hit the 260-char path limit)
  needs_image(dir)           ECS stack with an image_number variable and no value in tfvars
  live_tag(env, dir)         (tag, info) image tag running now, or (None, reason)
  first_error(text, prof)    one-line reason from terraform output
  tf_init(dir, penv)         CompletedProcess (inits are serialised: shared plugin cache)
  run(cmd, cwd, env)         subprocess.run; a leading "terraform" is replaced by terraform_bin():
                             TERRAFORM_BIN (config), PATH, or on Windows the tfenv-selected terraform.exe
"""
import os
import re
import shutil
import subprocess
import threading

from _cfg import cfg

INIT_LOCK = threading.Lock()


def env_of(path):
    path = os.path.realpath(path)
    for e in cfg.envs:
        base = os.path.realpath(cfg.live_dir(e))
        if path == base or path.startswith(base + os.sep):
            return e
    return None


def git_env():
    pairs = [("core.longpaths", "true")]
    if cfg.get("GIT_MODULES_OVER_SSH", "0") == "1":
        pairs.append(("url.git@github.com:.insteadOf", "https://github.com/"))
    elif cfg.get("GIT_MODULES_VIA_GH", "0") == "1":
        pairs += [("credential.helper", ""), ("credential.helper", "!gh auth git-credential")]
    out = {"GIT_CONFIG_COUNT": str(len(pairs)), "GIT_TERMINAL_PROMPT": "0"}
    for i, (k, v) in enumerate(pairs):
        out[f"GIT_CONFIG_KEY_{i}"], out[f"GIT_CONFIG_VALUE_{i}"] = k, v
    return out


def tf_env(env, data_dir_for=None):
    """data_dir_for=<stack dir>: TF_DATA_DIR in a cache outside the repo (one per stack), so no .terraform folder
    (providers + module clones) is left in the stack; the next run reuses it."""
    penv = dict(os.environ, AWS_PROFILE=cfg.profile(env), AWS_REGION=cfg.region, TF_IN_AUTOMATION="1", TF_INPUT="0")
    penv.pop("AWS_DEFAULT_PROFILE", None)
    penv.update(git_env())
    if data_dir_for:
        import hashlib
        key = hashlib.sha256(os.path.realpath(data_dir_for).encode()).hexdigest()[:16]
        base = os.path.expanduser(cfg.get("TF_CACHE_DIR", "~/.cache/workbench/tf"))
        penv["TF_DATA_DIR"] = os.path.join(base, f"{os.path.basename(data_dir_for)}-{key}")
        penv.setdefault("TF_PLUGIN_CACHE_DIR", os.path.join(base, "plugins"))
        os.makedirs(penv["TF_PLUGIN_CACHE_DIR"], exist_ok=True)
    return penv


def needs_image(d):
    vt = os.path.join(d, "variables.tf")
    if not os.path.isfile(vt) or not re.search(r'variable\s+"image_number"', open(vt).read()):
        return False
    tv = os.path.join(d, "terraform.tfvars")
    return not (os.path.isfile(tv) and re.search(r'^\s*image_number\s*=', open(tv).read(), re.M))


def live_tag(env, d):
    """Image tag running now for an ECS stack: service -> task definition -> family <name>-td / <name>."""
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
    names = [os.path.basename(d)]
    tv = os.path.join(d, "terraform.tfvars")
    if os.path.isfile(tv):
        names += re.findall(r'^\s*(?:service_name|name)\s*=\s*"([^"]+)"', open(tv).read(), re.M)
    names = list(dict.fromkeys(names))
    try:
        ecs = boto3.Session(profile_name=cfg.profile(env), region_name=cfg.region).client("ecs")
        td = None
        svcs = ecs.describe_services(cluster=cfg.cluster(env), services=names[:10])["services"]
        act = [s for s in svcs if s["status"] == "ACTIVE"]
        if act:
            td = act[0]["taskDefinition"]
        else:
            for fam in [f"{n}-td" for n in names] + names:
                try:
                    td = ecs.describe_task_definition(taskDefinition=fam)["taskDefinition"]["taskDefinitionArn"]
                    break
                except ClientError:
                    continue
        if not td:
            return None, "no running service or task definition found"
        img = ecs.describe_task_definition(taskDefinition=td)["taskDefinition"]["containerDefinitions"][0]["image"]
        return img.rsplit(":", 1)[-1], td.rsplit("/", 1)[-1]
    except (BotoCoreError, ClientError) as e:
        return None, str(e)[:160]


KNOWN = [
    (r"IP allow list enabled,\s+and\s+([\d.]+)\s+is\s+not\s+permitted", r"GitHub IP allow list blocks this machine (\1) — connect the VPN / allowed network"),
    (r"Permission\s+denied\s+\(publickey\)", "GitHub SSH key not accepted (ssh -T git@github.com); or set GIT_MODULES_OVER_SSH=0 GIT_MODULES_VIA_GH=1"),
    (r"Filename too long", "Windows path limit while cloning a module (core.longpaths is set; delete .terraform/modules and retry)"),
    (r"terminal prompts disabled|could not read Username", "GitHub login needed for module clones: gh auth login, then GIT_MODULES_VIA_GH=1"),
    (r"Token has expired|ExpiredToken|SSO session .* expired|refresh failed", "AWS SSO expired — aws sso login --profile {profile}"),
    (r"Backend configuration changed|Backend initialization required", "backend changed — run terraform init -reconfigure in the folder"),
]


def first_error(text, profile=""):
    for pat, msg in KNOWN:
        m = re.search(pat, text)
        if m:
            return m.expand(msg).replace("{profile}", profile)
    lines = [l.strip() for l in re.sub(r"\x1b\[[0-9;]*m", "", text).splitlines()]
    for i, l in enumerate(lines):
        if l.startswith("Error:") or l.startswith("│ Error:"):
            msg = l.lstrip("│ ").strip()
            nxt = next((x.lstrip("│ ").strip() for x in lines[i + 1:i + 6] if x.lstrip("│ ").strip()), "")
            return f"{msg} {('— ' + nxt) if nxt and not nxt.startswith('with ') and not nxt.startswith('on ') else ''}".strip()
    return next((l for l in reversed(lines) if l), "unknown error")[:200]


def terraform_bin():
    """TERRAFORM_BIN from the config, else terraform on PATH. On Windows a tfenv install is only a bash script
    (~/.tfenv/bin/terraform) that Python can't start, so use the version tfenv selected: ~/.tfenv/version
    -> ~/.tfenv/versions/<v>/terraform.exe."""
    b = cfg.get("TERRAFORM_BIN", "")
    if b:
        return os.path.expanduser(b)
    found = shutil.which("terraform")
    if found:
        return found
    root = os.environ.get("TFENV_ROOT") or os.path.expanduser("~/.tfenv")
    v = os.environ.get("TFENV_TERRAFORM_VERSION")
    if not v and os.path.isfile(os.path.join(root, "version")):
        v = open(os.path.join(root, "version")).read().strip()
    for name in ("terraform.exe", "terraform"):
        p = os.path.join(root, "versions", v or "", name)
        if v and os.path.isfile(p):
            return p
    return "terraform"


TF = terraform_bin()


def run(cmd, cwd, env):
    if cmd and cmd[0] == "terraform":
        cmd = [TF] + cmd[1:]
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")


def tf_init(d, penv):
    with INIT_LOCK:
        return run(["terraform", "init", "-input=false", "-no-color"], d, penv)
 