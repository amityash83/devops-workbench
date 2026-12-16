"""Load balancer access logs (S3) for the workbench scripts (traffic-report, app-attacks).

    from _alblogs import find_albs, load_rows, edge_ranges, in_nets, parse_since
"""
import concurrent.futures as cf
import datetime as dt
import gzip
import ipaddress
import os
import re
import sys
import urllib.parse

from _cfg import cfg

FIELD_RE = re.compile(r'"([^"]*)"|(\S+)')
ID_RE = re.compile(r"/(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{24,}|\d+|[A-Za-z0-9_-]{32,})(?=/|$)",
                   re.I)


def parse_since(s):
    m = re.fullmatch(r"(\d+)([hd])", s)
    if not m:
        sys.exit("--since: use like 24h, 3d, 7d")
    return dt.timedelta(hours=int(m[1])) if m[2] == "h" else dt.timedelta(days=int(m[1]))


def edge_name():
    """Display name of the CDN / WAF in front of the public load balancer (EDGE_PROXY in config)."""
    return cfg.get("EDGE_PROXY", "edge proxy")


def edge_ranges(env):
    """ingress_cidr_blocks from the public load balancer's tfvars (EDGE_RANGES_TFVARS under LIVE_DIR_<env>):
    the edge proxy's published ranges. Returns ([], reason) when not configured or not readable."""
    rel = cfg.get("EDGE_RANGES_TFVARS", "")
    if not rel:
        return [], "EDGE_RANGES_TFVARS (not set in config)"
    path = os.path.join(cfg.live_dir(env), rel)
    try:
        text = open(path).read()
    except OSError:
        return [], path
    m = re.search(r"ingress_cidr_blocks\s*=\s*\[(.*?)\]", text, re.S)
    nets = []
    for c in re.findall(r'"([0-9a-fA-F:.]+/\d+)"', m[1] if m else ""):
        try:
            nets.append(ipaddress.ip_network(c, strict=False))
        except ValueError:
            pass
    return nets, path


def in_nets(ip, nets):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in n for n in nets)


def clean_path(url):
    # "GET https://host:443/api/x/123?token=… HTTP/1.1" -> /api/x/:id
    p = url.split(" ")[1] if " " in url else url
    p = re.sub(r"^[a-z]+://[^/]+", "", p).split("?", 1)[0] or "/"
    p = ID_RE.sub("/:id", p)                                   # IDs first (UUIDs contain digit runs too)
    p = re.sub(r"/[^/]*\d[\d.,;:_-]{9,}[^/]*", "/:data", p)   # then coordinate lists, long number runs
    return p[:90]


def find_albs(s, which):
    elb = s.client("elbv2")
    out = []
    for page in elb.get_paginator("describe_load_balancers").paginate():
        for lb in page["LoadBalancers"]:
            n = lb["LoadBalancerName"]
            if cfg.name_filter not in n.lower() or lb["Type"] != "application":
                continue
            kind = "public" if lb["Scheme"] == "internet-facing" else "private"
            if which not in ("all", kind):
                continue
            attrs = {a["Key"]: a["Value"] for a in
                     elb.describe_load_balancer_attributes(LoadBalancerArn=lb["LoadBalancerArn"])["Attributes"]}
            out.append({"name": n, "kind": kind, "arn": lb["LoadBalancerArn"], "vpc": lb.get("VpcId", ""),
                        "enabled": attrs.get("access_logs.s3.enabled") == "true",
                        "bucket": attrs.get("access_logs.s3.bucket", ""),
                        "prefix": attrs.get("access_logs.s3.prefix", "")})
    return out


def list_keys(s3, lb, account, start, end):
    keys = []
    base = (lb["prefix"] + "/" if lb["prefix"] else "") + f"AWSLogs/{account}/elasticloadbalancing/{cfg.region}/"
    lbid = lb["arn"].split("loadbalancer/")[1].replace("/", ".")  # app.name.id
    day = start.date()
    while day <= end.date():
        pfx = base + day.strftime("%Y/%m/%d/")
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=lb["bucket"], Prefix=pfx):
            for o in page.get("Contents", []):
                k = o["Key"]
                if lbid in k:
                    keys.append(k)
        day += dt.timedelta(days=1)
    return keys


def fetch(s3, bucket, key):
    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    try:
        return gzip.decompress(body).decode("utf-8", "replace")
    except OSError:
        return body.decode("utf-8", "replace")


def parse_lines(text, start, end, raw=False):
    for line in text.splitlines():
        f = [a if a else b for a, b in FIELD_RE.findall(line)]
        if len(f) < 14:
            continue
        try:
            t = dt.datetime.fromisoformat(f[1].replace("Z", "+00:00"))
        except ValueError:
            continue
        if not (start <= t <= end):
            continue
        tg = f[16] if len(f) > 16 else "-"
        tg = re.sub(r"-tg$", "", tg.split(":targetgroup/")[1].split("/")[0]) if ":targetgroup/" in tg else "(load balancer itself)"
        host = (f[18] if len(f) > 18 else "-").split(":")[0]
        row = {"t": t, "ip": f[3].rsplit(":", 1)[0], "elb": f[8], "tgt": f[9],
               "path": clean_path(f[12]), "ua": f[13][:80], "tg": tg, "host": host if host != "-" else "(no host)"}
        if raw:
            parts = f[12].split(" ")
            target = re.sub(r"^[a-z]+://[^/]+", "", parts[1]) if len(parts) > 1 else f[12]
            row.update(method=parts[0] if parts else "-", target=target, ua_full=f[13],
                       recv=int(f[10]) if f[10].isdigit() else 0)
        yield row




def load_rows(s3, lb, account, start, end, raw=False, workers=24):
    """All access log rows of one load balancer in [start, end]; returns (rows, number of log files)."""
    keys = list_keys(s3, lb, account, start - dt.timedelta(hours=1), end)
    rows = []
    with cf.ThreadPoolExecutor(workers) as ex:
        for text in ex.map(lambda k: fetch(s3, lb["bucket"], k), keys):
            rows.extend(parse_lines(text, start, end, raw))
    return rows, len(keys)


def decode(target):
    """URL-decode twice (attackers double-encode) and lower-case, for signature matching only."""
    t = urllib.parse.unquote_plus(urllib.parse.unquote_plus(target))
    return t.lower()
