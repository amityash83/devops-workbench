#!/usr/bin/python3 -I
"""Collect read-only evidence for the security review and summarize it.

AWS evidence is gathered with read-only AWS CLI calls (get-*/describe-* only).
Imperva, Okta and Wiz exports are supplied as files and copied in unchanged.
Exported CloudTrail logs (S3 data events) are analyzed locally.
Everything lands in one output directory with a summary.md that reports on
each review item.
"""

import argparse
import csv
import gzip
import ipaddress
import os
import json
import shutil
import statistics
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Imperva field aliases (matched case-insensitively; "-", " " and "_" equal)
# ---------------------------------------------------------------------------
STATUS_FIELDS = ("status", "statusCode", "http_status", "response_code")
PATH_FIELDS = ("path", "uri", "request_uri", "url", "requestPath")
CLIENT_FIELDS = ("client", "client_ip", "source_ip", "remote_ip", "ip")
TIME_FIELDS = ("timestamp", "time", "event_time", "datetime")
HOST_FIELDS = ("host", "hostname", "site", "site_name", "domain", "server_name")
METHOD_FIELDS = ("method", "http_method", "request_method")
BYTES_FIELDS = ("bytes", "bytes_sent", "response_size", "response_bytes",
                "content_length", "body_bytes_sent")
AGENT_FIELDS = ("user_agent", "useragent", "http_user_agent", "ua")
ACTION_FIELDS = ("action", "waf_action", "security_action", "rule_action")

REQUEST_COLUMNS = ["timestamp", "host", "method", "status", "bytes", "action",
                   "path", "client", "user_agent", "raw"]

PUBLIC_GRANTEES = ("http://acs.amazonaws.com/groups/global/AllUsers",
                   "http://acs.amazonaws.com/groups/global/AuthenticatedUsers")
PAB_FLAGS = ("BlockPublicAcls", "IgnorePublicAcls",
             "BlockPublicPolicy", "RestrictPublicBuckets")

# CloudWatch Logs filter pattern for traversal attempts in ECS application logs
# (quoted terms are literal; "?" means OR).
ECS_TRAVERSAL_FILTER = ('?"../" ?"..%2f" ?"..%2F" ?"%2e%2e" ?"%2E%2E" '
                        '?"%2e." ?".%2e" ?"..\\\\"')
ECS_MAX_EVENTS = "2000"


# ---------------------------------------------------------------------------
# AWS (read-only)
# ---------------------------------------------------------------------------
class Aws:
    def __init__(self, region, out_dir, profile=None):
        self.region = region
        self.out_dir = out_dir
        self.profile = profile

    def call(self, args, save_as=None):
        """Run a read-only AWS CLI call. Returns parsed JSON, or a dict with
        an "error" key. When save_as is given the result is written there as
        valid JSON either way."""
        command = ["aws"] + (["--profile", self.profile] if self.profile else []) + \
            ["--region", self.region] + args + ["--output", "json"]
        proc = subprocess.run(command, capture_output=True, text=True)
        if proc.returncode == 0:
            try:
                result = json.loads(proc.stdout) if proc.stdout.strip() else {}
            except json.JSONDecodeError:
                result = {"error": "unparseable output", "output": proc.stdout}
        else:
            result = {"error": proc.stderr.strip() or "exit %d" % proc.returncode}
        result_to_save = result
        if isinstance(result, dict) and "error" in result:
            result_to_save = dict(result, command=" ".join(command))
        if save_as:
            path = self.out_dir / save_as
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(result_to_save, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")
        return result


def profile_region(profile):
    """Region configured for the profile in ~/.aws/config, or None."""
    if shutil.which("aws") is None:
        return None
    command = ["aws", "configure", "get", "region"]
    if profile:
        command += ["--profile", profile]
    proc = subprocess.run(command, capture_output=True, text=True)
    return proc.stdout.strip() or None


def is_error(value):
    return isinstance(value, dict) and "error" in value


def safe(name):
    return "".join("_" if c in '/:*?"<>|\\' else c for c in name)


def collect_account(aws):
    identity = aws.call(["sts", "get-caller-identity"], "aws/caller_identity.json")
    account_pab = {"error": "no account id"}
    if not is_error(identity):
        account_pab = aws.call(["s3control", "get-public-access-block",
                                "--account-id", identity["Account"]],
                               "aws/account/s3_public_access_block.json")
    trails = aws.call(["cloudtrail", "describe-trails", "--include-shadow-trails"],
                      "aws/account/cloudtrail_trails.json")
    selectors = {}
    if not is_error(trails):
        for trail in trails.get("trailList", []):
            arn = trail["TrailARN"]
            selectors[arn] = aws.call(
                ["cloudtrail", "get-event-selectors", "--trail-name", arn],
                "aws/account/cloudtrail_%s_event_selectors.json" % safe(arn.split("/")[-1]))
    return {"identity": identity, "account_pab": account_pab,
            "trails": trails, "selectors": selectors}


def collect_bucket(aws, bucket):
    base = "aws/s3/%s/" % safe(bucket)
    data = {}
    for key, command in (
            ("policy_status", "get-bucket-policy-status"),
            ("public_access_block", "get-public-access-block"),
            ("policy", "get-bucket-policy"),
            ("acl", "get-bucket-acl"),
            ("ownership_controls", "get-bucket-ownership-controls"),
            ("logging", "get-bucket-logging")):
        data[key] = aws.call(["s3api", command, "--bucket", bucket], base + key + ".json")
    return data


def collect_rds(aws, instance):
    base = "aws/rds/%s/" % safe(instance)
    data = {"config": aws.call(["rds", "describe-db-instances",
                                "--db-instance-identifier", instance],
                               base + "configuration.json")}
    for kind in ("error", "audit"):
        data[kind + "_log_files"] = aws.call(
            ["rds", "describe-db-log-files", "--db-instance-identifier", instance,
             "--filename-contains", kind], base + kind + "_log_files.json")

    db = {}
    if not is_error(data["config"]) and data["config"].get("DBInstances"):
        db = data["config"]["DBInstances"][0]
    data["parameters"] = {}
    for group in db.get("DBParameterGroups", []):
        name = group["DBParameterGroupName"]
        data["parameters"][name] = aws.call(
            ["rds", "describe-db-parameters", "--db-parameter-group-name", name,
             "--query", "Parameters[?contains(ParameterName, 'log') || "
                        "contains(ParameterName, 'audit') || "
                        "ParameterName=='shared_preload_libraries']"],
            base + "parameters_%s.json" % safe(name))
    data["option_groups"] = {}
    for group in db.get("OptionGroupMemberships", []):
        name = group["OptionGroupName"]
        data["option_groups"][name] = aws.call(
            ["rds", "describe-option-groups", "--option-group-name", name],
            base + "option_group_%s.json" % safe(name))
    data["log_groups"] = aws.call(
        ["logs", "describe-log-groups", "--log-group-name-prefix",
         "/aws/rds/instance/%s/" % instance], base + "cloudwatch_log_groups.json")
    data["db"] = db
    return data


def collect_ecs(aws, cluster, services, extra_groups, start, end):
    """Find the services' awslogs log groups and pull traversal-like log lines
    for the review window."""
    groups = set(extra_groups)
    notes = []
    for service in services:
        base = "aws/ecs/%s/" % safe(service)
        described = aws.call(["ecs", "describe-services", "--cluster", cluster,
                              "--services", service], base + "service.json")
        if is_error(described):
            notes.append("%s: describe-services failed: %s" % (service, short(described["error"])))
            continue
        for failure in described.get("failures", []):
            notes.append("%s: %s" % (service, failure.get("reason")))
        task_definitions = set()
        for svc in described.get("services", []):
            task_definitions.add(svc.get("taskDefinition"))
            for deployment in svc.get("deployments", []):
                task_definitions.add(deployment.get("taskDefinition"))
        for arn in sorted(t for t in task_definitions if t):
            task = aws.call(["ecs", "describe-task-definition", "--task-definition", arn],
                            base + "task_definition_%s.json" % safe(arn.split("/")[-1]))
            if is_error(task):
                continue
            for container in task.get("taskDefinition", {}).get("containerDefinitions", []):
                config = container.get("logConfiguration") or {}
                group = (config.get("options") or {}).get("awslogs-group")
                if config.get("logDriver") == "awslogs" and group:
                    groups.add(group)
                elif config:
                    notes.append("%s/%s logs via %s, not CloudWatch; check that destination" % (
                        service, container.get("name"), config.get("logDriver")))

    matches = {}
    if groups and not (start and end):
        notes.append("no --review-start/--review-end, so ECS logs were not searched")
    elif groups:
        start_ms = int(datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp() * 1000)
        end_ms = int((datetime.fromisoformat(end).replace(tzinfo=timezone.utc)
                      + timedelta(days=1)).timestamp() * 1000)
        for group in sorted(groups):
            matches[group] = aws.call(
                ["logs", "filter-log-events", "--log-group-name", group,
                 "--start-time", str(start_ms), "--end-time", str(end_ms),
                 "--filter-pattern", ECS_TRAVERSAL_FILTER, "--max-items", ECS_MAX_EVENTS],
                "aws/ecs/log_matches_%s.json" % safe(group.strip("/")))
    return {"groups": sorted(groups), "matches": matches, "notes": notes}


# ---------------------------------------------------------------------------
# CloudTrail S3 data events (local export)
# ---------------------------------------------------------------------------
def read_cloudtrail(source_dir):
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        name = path.name.lower()
        opener = gzip.open if name.endswith(".gz") else open
        try:
            if name.endswith((".jsonl", ".jsonl.gz", ".ndjson")):
                with opener(path, "rt", encoding="utf-8-sig") as handle:
                    for line in handle:
                        try:
                            item = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(item, dict):
                            yield item
            elif name.endswith((".json", ".json.gz")):
                with opener(path, "rt", encoding="utf-8-sig") as handle:
                    value = json.load(handle)
                if isinstance(value, dict):
                    value = value.get("Records") or value.get("records") or []
                for item in value if isinstance(value, list) else []:
                    if isinstance(item, dict):
                        yield item
        except (OSError, json.JSONDecodeError, UnicodeDecodeError, EOFError):
            continue


def principal_of(record):
    identity = record.get("userIdentity") or {}
    if identity.get("accountId") == "anonymous":
        return "anonymous"
    return (identity.get("arn") or identity.get("principalId") or
            identity.get("type") or "(unknown)")


def is_ip(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def analyze_cloudtrail(source_dir, out_dir, start, end, account_id, networks):
    total = 0
    denied = Counter()
    listing = []
    for record in read_cloudtrail(source_dir):
        if record.get("eventSource") != "s3.amazonaws.com":
            continue
        event_time = str(record.get("eventTime", ""))
        if start and event_time[:10] < start:
            continue
        if end and event_time[:10] > end:
            continue
        total += 1
        if "AccessDenied" not in str(record.get("errorCode", "")):
            continue
        identity = record.get("userIdentity") or {}
        params = record.get("requestParameters") or {}
        source = str(record.get("sourceIPAddress", ""))
        caller_account = identity.get("accountId") or ""
        key = (event_time[:10], params.get("bucketName", "(unknown)"),
               record.get("eventName", ""), principal_of(record),
               identity.get("type", ""), caller_account, source,
               short(record.get("userAgent", ""), 120))
        denied[key] += 1
        if str(record.get("eventName", "")).startswith(("ListObjects", "ListBucket")):
            listing.append({
                "time": event_time, "bucket": params.get("bucketName", ""),
                "event": record.get("eventName", ""), "principal": principal_of(record),
                "identity_type": identity.get("type", ""),
                "caller_account": caller_account,
                "other_account": bool(account_id and caller_account and
                                      caller_account not in (account_id, "anonymous")),
                "source_ip": source, "source_is_ip": is_ip(source),
                "in_watched_cidr": in_networks(source, networks),
                "user_agent": record.get("userAgent", ""),
                "error": "%s: %s" % (record.get("errorCode"), record.get("errorMessage", "")),
            })

    out_dir.mkdir(parents=True, exist_ok=True)
    write_rows(out_dir / "s3_access_denied_summary.csv",
               ["date", "bucket", "event", "principal", "identity_type",
                "caller_account", "source_ip", "user_agent", "count"],
               [list(k) + [n] for k, n in sorted(denied.items(), key=lambda i: (-i[1], i[0]))])
    with (out_dir / "s3_denied_listing_requests.csv").open("w", newline="",
                                                           encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "time", "bucket", "event", "principal", "identity_type", "caller_account",
            "other_account", "source_ip", "source_is_ip", "in_watched_cidr",
            "user_agent", "error"])
        writer.writeheader()
        writer.writerows(listing)
    return {"total": total, "denied": denied, "listing": listing}


# ---------------------------------------------------------------------------
# Imperva log analysis (local only)
# ---------------------------------------------------------------------------
def read_records(path):
    suffix = path.suffix.lower()
    if suffix == ".json":
        try:
            with path.open("r", encoding="utf-8-sig") as handle:
                value = json.load(handle)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        if isinstance(value, dict):
            value = value.get("events") or value.get("records") or value.get("data")
        if isinstance(value, list):
            yield from (item for item in value if isinstance(item, dict))
    elif suffix in (".jsonl", ".ndjson"):
        with path.open("r", encoding="utf-8-sig") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    yield item
    elif suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            yield from csv.DictReader(handle)


def normalize(name):
    return name.lower().replace("-", "_").replace(" ", "_")


def get(record, names):
    folded = {normalize(key): key for key in record if key is not None}
    for name in names:
        key = name if name in record else folded.get(normalize(name))
        if key is not None and record[key] not in (None, ""):
            return str(record[key])
    return ""


def flatten(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    return str(value)


def in_networks(client, networks):
    if not networks or not client:
        return False
    try:
        address = ipaddress.ip_address(client.strip())
    except ValueError:
        return False
    return any(address in network for network in networks)


def analyze_imperva(source_dir, out_dir, start, end, hosts, networks):
    hosts = [host.lower() for host in hosts]
    records = []
    for path in sorted(source_dir.rglob("*")):
        if path.is_file():
            records.extend(read_records(path))

    fourxx, client_paths, hourly, clients = Counter(), Counter(), Counter(), Counter()
    ok_sizes = {}
    traversal, watched = [], []
    analyzed = host_missing = 0

    for record in records:
        timestamp = get(record, TIME_FIELDS)
        if timestamp:
            if start and timestamp[:10] < start:
                continue
            if end and timestamp[:10] > end:
                continue
        host = get(record, HOST_FIELDS)
        if hosts:
            if not host:
                host_missing += 1
                continue
            if not any(wanted in host.lower() for wanted in hosts):
                continue

        analyzed += 1
        status = get(record, STATUS_FIELDS)
        path = get(record, PATH_FIELDS)
        client = get(record, CLIENT_FIELDS)
        detail = {
            "timestamp": timestamp, "host": host,
            "method": get(record, METHOD_FIELDS), "status": status,
            "bytes": get(record, BYTES_FIELDS), "action": get(record, ACTION_FIELDS),
            "path": path, "client": client,
            "user_agent": get(record, AGENT_FIELDS), "raw": flatten(record),
        }

        lowered = path.lower()
        is_traversal = ("../" in lowered or "..\\" in lowered or
                        "%2e" in lowered or "%2f" in lowered)
        if not is_traversal and status.isdigit() and 200 <= int(status) <= 299 \
                and detail["bytes"].isdigit():
            ok_sizes.setdefault(host, []).append(int(detail["bytes"]))
        if status.isdigit() and 400 <= int(status) <= 499:
            fourxx[path or "(unknown)"] += 1
            clients[client or "(unknown)"] += 1
            client_paths[(client or "(unknown)", path or "(unknown)")] += 1
            hourly[(timestamp[:13] if len(timestamp) >= 13 else "(unknown)", status)] += 1

        if is_traversal:
            traversal.append(detail)
        if in_networks(client, networks):
            watched.append(detail)

    out_dir.mkdir(parents=True, exist_ok=True)
    write_rows(out_dir / "4xx_by_path.csv", ["path", "count"],
               sorted(fourxx.items(), key=lambda item: (-item[1], item[0])))
    write_rows(out_dir / "4xx_by_client_and_path.csv", ["client", "path", "count"],
               [[c, p, n] for (c, p), n in
                sorted(client_paths.items(), key=lambda item: (-item[1], item[0]))])
    write_rows(out_dir / "4xx_by_hour.csv", ["hour", "status", "count"],
               [[h, s, n] for (h, s), n in sorted(hourly.items())])
    write_dicts(out_dir / "path_traversal_requests.csv", traversal)
    if networks:
        write_dicts(out_dir / "watched_cidr_requests.csv", watched)

    return {"total": len(records), "analyzed": analyzed, "host_missing": host_missing,
            "fourxx": fourxx, "clients": clients, "hourly": hourly,
            "traversal": traversal, "watched": watched,
            "median_2xx_bytes": {h: statistics.median(v) for h, v in ok_sizes.items()}}


def write_rows(path, header, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def write_dicts(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=REQUEST_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def count_okta_failures(path):
    """Count rows whose outcome-like column says FAILURE/DENY."""
    total = failures = 0
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                total += 1
                for key, value in row.items():
                    if key and "outcome" in key.lower() and value and \
                            value.strip().upper() in ("FAILURE", "DENY"):
                        failures += 1
                        break
    except (OSError, UnicodeDecodeError, csv.Error):
        return None, None
    return total, failures


# ---------------------------------------------------------------------------
# Assessments for summary.md (automated first pass; a person confirms)
# ---------------------------------------------------------------------------
def assess_bucket(bucket, data, account_pab):
    notes, public, policy_public = [], False, False

    status = data["policy_status"]
    if not is_error(status):
        if status.get("PolicyStatus", {}).get("IsPublic"):
            public = True
            notes.append("AWS reports the bucket policy as **public**")
            policy_public = True
        else:
            notes.append("AWS reports the bucket policy as not public")
    elif "NoSuchBucketPolicy" in status["error"]:
        notes.append("no bucket policy")
    else:
        notes.append("policy status unavailable: %s" % short(status["error"]))

    effective = {flag: False for flag in PAB_FLAGS}
    for label, pab in (("bucket", data["public_access_block"]), ("account", account_pab)):
        if is_error(pab):
            notes.append("%s public access block: not configured or unreadable" % label)
        else:
            config = pab.get("PublicAccessBlockConfiguration", {})
            for flag in PAB_FLAGS:
                effective[flag] = effective[flag] or bool(config.get(flag))
            off = [flag for flag in PAB_FLAGS if not config.get(flag)]
            notes.append("%s public access block: %s" % (
                label, "all four settings on" if not off else "off: " + ", ".join(off)))

    acl = data["acl"]
    if is_error(acl):
        notes.append("ACL unreadable: %s" % short(acl["error"]))
    else:
        grants = [g for g in acl.get("Grants", [])
                  if g.get("Grantee", {}).get("URI") in PUBLIC_GRANTEES]
        if grants:
            described = ", ".join(
                "%s %s" % (g["Grantee"]["URI"].rsplit("/", 1)[-1], g.get("Permission"))
                for g in grants)
            if effective["IgnorePublicAcls"]:
                notes.append("ACL grants to public groups (%s), neutralized by "
                             "IgnorePublicAcls" % described)
            else:
                public = True
                notes.append("ACL grants to public groups: **%s**" % described)
        else:
            notes.append("no public ACL grants")

    policy = data["policy"]
    if not is_error(policy):
        try:
            document = json.loads(policy.get("Policy", "{}"))
        except json.JSONDecodeError:
            document = {}
        for statement in as_list(document.get("Statement")):
            principal = statement.get("Principal")
            wildcard = principal == "*" or (isinstance(principal, dict) and
                                            "*" in as_list(principal.get("AWS")))
            actions = [a.lower() for a in as_list(statement.get("Action"))]
            lists = any(a in ("s3:*", "*", "s3:listbucket", "s3:list*") for a in actions)
            if statement.get("Effect") == "Allow" and wildcard and lists:
                condition = " (has a Condition; check it)" if statement.get("Condition") else ""
                notes.append("policy statement %s allows listing to any principal%s" % (
                    statement.get("Sid", "(no Sid)"), condition))

    if policy_public and effective["RestrictPublicBuckets"]:
        notes.append("RestrictPublicBuckets limits the public policy to AWS service "
                     "principals and this account")
        public = any("ACL grants to public groups: **" in n for n in notes)

    logging = data["logging"]
    if is_error(logging):
        notes.append("access-logging setting unreadable")
    elif logging.get("LoggingEnabled"):
        target = logging["LoggingEnabled"]
        notes.append("server access logging on, to s3://%s/%s" % (
            target.get("TargetBucket"), target.get("TargetPrefix", "")))
    else:
        notes.append("server access logging **off**")
    return public, notes


def trails_with_s3_data_events(account, bucket):
    found = []
    for arn, selectors in account["selectors"].items():
        if is_error(selectors):
            continue
        for selector in selectors.get("EventSelectors") or []:
            for resource in selector.get("DataResources", []):
                if resource.get("Type") == "AWS::S3::Object" and any(
                        value in ("arn:aws:s3", "arn:aws:s3:::") or
                        value.startswith("arn:aws:s3:::%s/" % bucket)
                        for value in resource.get("Values", [])):
                    found.append(arn.split("/")[-1])
        for selector in selectors.get("AdvancedEventSelectors") or []:
            fields = {f.get("Field"): f for f in selector.get("FieldSelectors", [])}
            if "AWS::S3::Object" in fields.get("resources.type", {}).get("Equals", []):
                arn_filter = fields.get("resources.ARN")
                if not arn_filter or any(bucket in value for value in
                                         arn_filter.get("StartsWith", []) +
                                         arn_filter.get("Equals", [])):
                    found.append(arn.split("/")[-1])
    return sorted(set(found))


def assess_rds(instance, data, review_start):
    db = data["db"]
    if not db:
        return "Not collected", ["configuration unreadable: %s" % short(
            data["config"].get("error", "no instance returned"))]
    engine = db.get("Engine", "")
    exports = db.get("EnabledCloudwatchLogsExports", [])
    notes = ["engine %s %s" % (engine, db.get("EngineVersion", "")),
             "CloudWatch log exports: %s" % (", ".join(exports) or "**none**")]

    if "postgres" in engine:
        required = {"postgresql"}
    elif engine in ("mysql", "mariadb") or "aurora-mysql" in engine:
        required = {"error", "audit"}
    else:
        required = {"error"}
    missing = sorted(required - set(exports))

    params = {}
    for group in data["parameters"].values():
        if isinstance(group, list):
            for p in group:
                params[p.get("ParameterName")] = p.get("ParameterValue")
    if "postgres" in engine:
        for name in ("log_connections", "log_disconnections", "pgaudit.log"):
            notes.append("%s = %s" % (name, params.get(name) or "(default/unset)"))
        preload = params.get("shared_preload_libraries") or ""
        if "pgaudit" not in preload:
            notes.append("pgaudit **not** in shared_preload_libraries")
            missing.append("pgaudit")
        if params.get("log_connections") not in ("1", "on", "true"):
            missing.append("log_connections")
    else:
        audit_plugin = any(
            option.get("OptionName") == "MARIADB_AUDIT_PLUGIN"
            for group in data["option_groups"].values() if not is_error(group)
            for og in group.get("OptionGroupsList", [])
            for option in og.get("Options", []))
        notes.append("MARIADB_AUDIT_PLUGIN option: %s" % ("present" if audit_plugin else "**absent**"))
        if not audit_plugin and "audit" in required:
            missing.append("audit plugin")

    log_groups = data["log_groups"]
    if not is_error(log_groups):
        needed_days = None
        if review_start:
            needed_days = (date.today() - date.fromisoformat(review_start)).days
        for group in log_groups.get("logGroups", []):
            days = group.get("retentionInDays")
            verdict = ""
            if needed_days is not None and days is not None and days < needed_days:
                verdict = " (**shorter than the %d days back to review start**)" % needed_days
                missing.append("retention")
            notes.append("log group %s retention: %s%s" % (
                group["logGroupName"], "%d days" % days if days else "never expires", verdict))

    if missing:
        return "Gap", notes + ["missing: " + ", ".join(sorted(set(missing)))]
    return "Configured", notes + [
        "exports only capture logs from when they were enabled; "
        "confirm whether that predates the review window"]


def as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def short(text, limit=160):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit] + "…"


def md(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
def write_summary(out, args, account, buckets, rds, imperva, okta, wiz,
                  ecs=None, cloudtrail=None):
    lines = ["# Review evidence summary", "",
             "Collected %s UTC, profile `%s`, region `%s`, review window %s to %s." % (
                 datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
                 args.profile or "default", args.region,
                 args.review_start or "?", args.review_end or "?"),
             "",
             "Statuses below are an automated first pass over the raw evidence in "
             "this folder. Confirm each one before updating the tracker.", ""]
    identity = account["identity"] if account else {"error": "AWS not queried"}
    lines.append("AWS identity: " + ("`%s`" % identity.get("Arn") if not is_error(identity)
                                     else "unavailable (%s)" % short(identity["error"])))
    lines.append("")

    # 1. Path traversal
    lines += ["## 1. Path traversal requests", ""]
    if imperva is None:
        lines += ["Not collected: no `--imperva-dir` given.", ""]
    else:
        rows = imperva["traversal"]
        served = [r for r in rows if r["status"][:1] in ("2", "3")]
        lines.append("%d traversal-like request(s) in the analyzed Imperva records, "
                     "%d of them answered with 2xx/3xx." % (len(rows), len(served)))
        if served:
            lines += ["", "**A 2xx/3xx answer means the request reached the app and something "
                          "was returned.** For each one, confirm from the app logs what was "
                          "served. A 3xx is usually a redirect (for example to login). A 2xx "
                          "close in size to the host's typical page is usually a normal page "
                          "or app fallback, not a file."]
            medians = imperva["median_2xx_bytes"]
            for host in sorted({r["host"] for r in served}):
                if host in medians:
                    lines.append("- Median 2xx response size for `%s`: %d bytes" % (
                        md(host or "(no host)"), medians[host]))
        if rows:
            lines += ["", "| Time | Client | Method | Status | Bytes | WAF action | Path |",
                      "|---|---|---|---|---|---|---|"]
            for r in rows[:50]:
                lines.append("| %s |" % " | ".join(md(r[k] or "–") for k in (
                    "timestamp", "client", "method", "status", "bytes", "action", "path")))
            if len(rows) > 50:
                lines.append("\n…%d more in `imperva/path_traversal_requests.csv`." % (len(rows) - 50))
            if any(not r["bytes"] for r in rows):
                lines += ["", "Some rows have no response size. Request an export that "
                              "includes response bytes to show no content was served."]
        lines.append("")
    if ecs is not None:
        lines += ["### ECS application logs", ""]
        lines += ["- " + n for n in ecs["notes"]]
        if not ecs["groups"]:
            lines.append("- No CloudWatch log groups found for the given services.")
        for group in ecs["groups"]:
            result = ecs["matches"].get(group)
            if result is None:
                continue
            if is_error(result):
                lines.append("- `%s`: search failed: %s" % (group, short(result["error"])))
                continue
            events = result.get("events", [])
            more = " (capped; more exist)" if result.get("NextToken") else ""
            lines.append("- `%s`: %d traversal-like log line(s)%s" % (group, len(events), more))
            for event in events[:20]:
                stamp = datetime.fromtimestamp(event.get("timestamp", 0) / 1000,
                                               timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                lines.append("  - %s `%s`" % (stamp, md(short(event.get("message", ""), 300))))
        lines += ["", "Full matches: `aws/ecs/log_matches_*.json`.", ""]

    # 2. Spike
    lines += ["## 2. Public traffic spike (4xx breakdown)", ""]
    if imperva is None:
        lines += ["Not collected: no `--imperva-dir` given.", ""]
    else:
        lines.append("Analyzed %d of %d records%s; %d were 4xx." % (
            imperva["analyzed"], imperva["total"],
            " for hosts matching " + ", ".join("`%s`" % h for h in args.imperva_host)
            if args.imperva_host else "", sum(imperva["fourxx"].values())))
        if imperva["host_missing"]:
            lines.append("**%d records had no host field and were excluded.** Add the export's "
                         "host field name to HOST_FIELDS." % imperva["host_missing"])
        for title, counter in (("Top paths", imperva["fourxx"]),
                               ("Top clients", imperva["clients"])):
            if counter:
                lines += ["", "%s:" % title, "", "| Value | 4xx count |", "|---|---|"]
                lines += ["| %s | %d |" % (md(k), v) for k, v in counter.most_common(10)]
        if imperva["hourly"]:
            per_hour = Counter()
            for (hour, _), n in imperva["hourly"].items():
                per_hour[hour] += n
            lines += ["", "Busiest hours: " + ", ".join(
                "%s (%d)" % (h, n) for h, n in per_hour.most_common(5))]
        lines += ["", "Full breakdowns: `imperva/4xx_by_*.csv`.", ""]

    # 3. S3
    lines += ["## 3. External S3 listing attempts", ""]
    if args.watch_cidr and imperva is not None:
        agents = Counter(r["user_agent"] or "(none)" for r in imperva["watched"])
        lines.append("%d Imperva request(s) from %s." % (
            len(imperva["watched"]), ", ".join(args.watch_cidr)))
        if agents:
            lines.append("User agents: " + "; ".join(
                "`%s` (%d)" % (md(short(a, 120)), n) for a, n in agents.most_common(5)))
        lines.append("")
    if cloudtrail is not None:
        listing = cloudtrail["listing"]
        lines.append("CloudTrail: %d denied S3 listing request(s) in the review window." %
                     len(listing))
        if listing:
            lines += ["", "| Time | Bucket | Principal / type | Other account | Source | "
                          "In watched CIDR | User agent |",
                      "|---|---|---|---|---|---|---|"]
            for r in listing[:50]:
                lines.append("| %s |" % " | ".join(md(v) for v in (
                    r["time"], r["bucket"],
                    r["principal"] if r["principal"] == r["identity_type"] or
                    r["principal"] == "anonymous" else
                    "%s (%s)" % (r["principal"], r["identity_type"]),
                    "yes" if r["other_account"] else "no", r["source_ip"],
                    "yes" if r["in_watched_cidr"] else "no", short(r["user_agent"], 80))))
            lines += ["", "Full list: `cloudtrail/s3_denied_listing_requests.csv`."]
        lines.append("")
    if not buckets:
        lines += ["No buckets given (`--s3-bucket`).", ""]
    for bucket, (public, notes, trails) in buckets.items():
        lines += ["### `%s`: %s" % (bucket, "**possibly public**" if public else
                                    "no public access found"), ""]
        lines += ["- " + n for n in notes]
        lines.append("- CloudTrail S3 data events covering this bucket: %s" % (
            ", ".join(trails) if trails else "**none found**"))
        if not trails and not any("logging on" in n for n in notes):
            lines.append("- Neither access logging nor data events are on, so AWS holds "
                         "no record of who attempted to list this bucket.")
        lines.append("")

    # 4/5. Wiz, Okta
    lines += ["## 4. Wiz scanner denials", "",
              "Owner record copied to `wiz/%s`." % wiz if wiz else
              "**Gap**: no `--wiz-record` given. Needs confirmation from the Wiz owner.", ""]
    if cloudtrail is not None:
        per_principal = Counter()
        for (day, bucket, event, principal, kind, account_id, _, _), n in \
                cloudtrail["denied"].items():
            if event == "GetObject":
                per_principal[(day, bucket, principal, kind, account_id)] += n
        total = sum(per_principal.values())
        lines.append("CloudTrail: %d denied GetObject request(s) in the review window." % total)
        if per_principal:
            lines += ["", "| Date | Bucket | Principal | Type | Account | Denials |",
                      "|---|---|---|---|---|---|"]
            for (day, bucket, principal, kind, account_id), n in per_principal.most_common(15):
                flag = " **(Wiz?)**" if "wiz" in principal.lower() else ""
                lines.append("| %s | %s | %s%s | %s | %s | %d |" % (
                    day, md(bucket), md(principal), flag, md(kind), md(account_id), n))
            wiz_share = sum(n for k, n in per_principal.items() if "wiz" in k[2].lower())
            lines += ["", "%d of %d denials came from principals with \"wiz\" in the name. "
                          "Any others need explaining separately." % (wiz_share, total)]
        lines += ["", "Full breakdown: `cloudtrail/s3_access_denied_summary.csv`.", ""]
    lines += ["## 5. Okta SSO sign-in failures", ""]
    if okta:
        total, failures = okta
        lines.append("Okta export copied to `okta/okta_system_log.csv`: %s rows, %s marked "
                     "FAILURE/DENY." % (total if total is not None else "?",
                                        failures if failures is not None else "?"))
    else:
        lines.append("**Gap**: no `--okta-csv` given. Request the System Log export from IAM.")
    lines.append("")

    # 6. RDS
    lines += ["## 6. RDS engine log export", ""]
    if not rds:
        lines += ["No instances given (`--rds-instance`).", ""]
    for instance, (status, notes) in rds.items():
        lines += ["### `%s`: %s" % (instance, status), ""] + ["- " + n for n in notes] + [""]

    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--profile", default=None,
                        help="AWS CLI profile (default: AWS_PROFILE, else the CLI default)")
    parser.add_argument("--region", default=None,
                        help="AWS region (default: AWS_REGION/AWS_DEFAULT_REGION, then the "
                             "profile's configured region, then us-east-1)")
    parser.add_argument("--review-start", help="YYYY-MM-DD")
    parser.add_argument("--review-end", help="YYYY-MM-DD")
    parser.add_argument("--s3-bucket", action="append", default=[])
    parser.add_argument("--rds-instance", action="append", default=[])
    parser.add_argument("--imperva-dir", type=Path)
    parser.add_argument("--imperva-host", action="append", default=[],
                        help="Only analyze Imperva records whose host/site contains this text")
    parser.add_argument("--watch-cidr", action="append", default=[],
                        help="Extract all Imperva requests from this CIDR")
    parser.add_argument("--ecs-cluster", help="ECS cluster running the public app")
    parser.add_argument("--ecs-service", action="append", default=[],
                        help="ECS service whose CloudWatch logs to search; repeatable")
    parser.add_argument("--ecs-log-group", action="append", default=[],
                        help="Extra CloudWatch log group to search; repeatable")
    parser.add_argument("--cloudtrail-dir", type=Path,
                        help="Exported CloudTrail logs (.json/.json.gz/.jsonl) with S3 data events")
    parser.add_argument("--okta-csv", type=Path)
    parser.add_argument("--wiz-record", type=Path)
    parser.add_argument("--skip-aws", action="store_true",
                        help="Only process the supplied exports; make no AWS calls")
    args = parser.parse_args()

    args.profile = args.profile or os.environ.get("AWS_PROFILE")
    args.region = args.region or os.environ.get("AWS_REGION") or \
        os.environ.get("AWS_DEFAULT_REGION") or profile_region(args.profile) or "us-east-1"
    for value in (args.review_start, args.review_end):
        if value:
            date.fromisoformat(value)
    networks = [ipaddress.ip_network(c, strict=False) for c in args.watch_cidr]
    if args.ecs_service and not args.ecs_cluster:
        parser.error("--ecs-service needs --ecs-cluster")

    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)

    account, buckets, rds, ecs = None, {}, {}, None
    if not args.skip_aws:
        if shutil.which("aws") is None:
            sys.exit("AWS CLI is required (or pass --skip-aws)")
        aws = Aws(args.region, out, args.profile)
        print("Collecting account-level AWS evidence")
        account = collect_account(aws)
        identity = account["identity"]
        if is_error(identity):
            sys.exit(
                "AWS credentials check failed (profile: %s, region: %s):\n  %s\n\n"
                "Every AWS call would fail, so nothing was collected. Check with:\n"
                "  aws sts get-caller-identity%s\n"
                "On CloudShell or an EC2/WorkSpaces role, leave out --profile and "
                "unset AWS_PROFILE." % (
                    args.profile or "default", args.region, short(identity["error"], 400),
                    " --profile " + args.profile if args.profile else ""))
        print("Using AWS identity %s" % identity.get("Arn"))
        for bucket in args.s3_bucket:
            print("Collecting S3 evidence: %s" % bucket)
            data = collect_bucket(aws, bucket)
            public, notes = assess_bucket(bucket, data, account["account_pab"])
            buckets[bucket] = (public, notes, trails_with_s3_data_events(account, bucket))
        for instance in args.rds_instance:
            print("Collecting RDS evidence: %s" % instance)
            rds[instance] = assess_rds(instance, collect_rds(aws, instance), args.review_start)
        if args.ecs_service or args.ecs_log_group:
            print("Searching ECS application logs")
            ecs = collect_ecs(aws, args.ecs_cluster, args.ecs_service, args.ecs_log_group,
                              args.review_start, args.review_end)

    cloudtrail = None
    if args.cloudtrail_dir:
        account_id = account["identity"].get("Account") if account else None
        cloudtrail = analyze_cloudtrail(args.cloudtrail_dir, out / "cloudtrail",
                                        args.review_start, args.review_end, account_id,
                                        networks)
        print("Analyzed %d S3 CloudTrail events" % cloudtrail["total"])

    imperva = None
    if args.imperva_dir:
        raw = out / "imperva" / "raw"
        shutil.copytree(args.imperva_dir, raw, dirs_exist_ok=True)
        imperva = analyze_imperva(raw, out / "imperva", args.review_start, args.review_end,
                                  args.imperva_host, networks)
        print("Analyzed %d of %d Imperva records" % (imperva["analyzed"], imperva["total"]))

    okta = None
    if args.okta_csv:
        (out / "okta").mkdir(exist_ok=True)
        shutil.copy2(args.okta_csv, out / "okta" / "okta_system_log.csv")
        okta = count_okta_failures(args.okta_csv)

    wiz = None
    if args.wiz_record:
        (out / "wiz").mkdir(exist_ok=True)
        shutil.copy2(args.wiz_record, out / "wiz" / args.wiz_record.name)
        wiz = args.wiz_record.name

    manifest = {
        "collected_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "profile": args.profile, "region": args.region, "review_start": args.review_start,
        "review_end": args.review_end, "aws_queried": not args.skip_aws,
        "s3_buckets": args.s3_bucket, "rds_instances": args.rds_instance,
        "imperva_dir": str(args.imperva_dir) if args.imperva_dir else None,
        "imperva_host_filter": args.imperva_host, "watched_cidrs": args.watch_cidr,
        "okta_csv": str(args.okta_csv) if args.okta_csv else None,
        "wiz_record": str(args.wiz_record) if args.wiz_record else None,
        "ecs_cluster": args.ecs_cluster, "ecs_services": args.ecs_service,
        "ecs_log_groups": args.ecs_log_group,
        "cloudtrail_dir": str(args.cloudtrail_dir) if args.cloudtrail_dir else None,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    write_summary(out, args, account, buckets, rds, imperva, okta, wiz, ecs, cloudtrail)
    print("Evidence collected in %s (see summary.md)" % out)


if __name__ == "__main__":
    main()

