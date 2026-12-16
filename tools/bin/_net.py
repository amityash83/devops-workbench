"""Shared AWS helpers for the workbench Python scripts (traffic-report, db-activity, app-attacks, logs-csv).

    from _net import eni_labels, run_query, is_private
"""
import ipaddress
import time

from botocore.exceptions import BotoCoreError, ClientError

from _cfg import cfg

PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")]


def is_private(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in n for n in PRIVATE)


def eni_labels(s):
    """private IP -> what it is (load balancer, RDS, NAT, VPC endpoint, ECS host …), from the network interfaces."""
    ec2 = s.client("ec2")
    names, out = {}, {}
    try:
        for page in ec2.get_paginator("describe_instances").paginate():
            for res in page["Reservations"]:
                for i in res["Instances"]:
                    names[i["InstanceId"]] = next((t["Value"] for t in i.get("Tags", []) if t["Key"] == "Name"),
                                                  i["InstanceId"])
        for page in ec2.get_paginator("describe_network_interfaces").paginate():
            for n in page["NetworkInterfaces"]:
                d = n.get("Description", "")
                if d.startswith("ELB app/"):
                    nm = d.split("/")[1]
                    lab = "load balancer " + nm[max(nm.lower().find(cfg.name_filter), 0):]
                elif d.startswith("RDSNetworkInterface"):
                    lab = "RDS database"
                elif "NAT Gateway" in d:
                    lab = "NAT gateway"
                elif d.startswith("VPC Endpoint Interface"):
                    lab = "VPC endpoint " + d.split()[-1]
                elif n.get("Attachment", {}).get("InstanceId"):
                    iid = n["Attachment"]["InstanceId"]
                    nm = names.get(iid, iid)
                    lab = f"ECS host {iid[-6:]}" if "ecs" in nm.lower() else "EC2 " + nm
                elif n.get("InterfaceType") == "transit_gateway":
                    lab = "transit gateway"
                else:
                    lab = (d or n.get("InterfaceType", "interface"))[:40]
                for ip in n.get("PrivateIpAddresses", []):
                    out[ip["PrivateIpAddress"]] = lab
                    if ip.get("Association", {}).get("PublicIp"):
                        out[ip["Association"]["PublicIp"]] = lab
    except (BotoCoreError, ClientError):
        pass
    return out


def run_query(logs, groups, start, end, q):
    """Run a Logs Insights query and return rows as dicts (raises RuntimeError if it does not complete)."""
    qid = logs.start_query(logGroupNames=groups, startTime=int(start.timestamp()), endTime=int(end.timestamp()),
                           queryString=q)["queryId"]
    for _ in range(150):
        r = logs.get_query_results(queryId=qid)
        if r["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
            break
        time.sleep(2)
    if r["status"] != "Complete":
        raise RuntimeError(f"Logs Insights query {r['status']}")
    return [{c["field"]: c["value"] for c in row} for row in r["results"]]


def known_sources():
    """[(network, name)] from KNOWN_SOURCES_FILE (default ~/.config/workbench/known-sources.txt): '<CIDR> <name>' lines.
    Most specific network first. Missing file = empty list."""
    path = cfg.get("KNOWN_SOURCES_FILE", "~/.config/workbench/known-sources.txt")
    out = []
    try:
        for line in open(path):
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            cidr, _, name = line.partition(" ")
            try:
                out.append((ipaddress.ip_network(cidr.strip(), strict=False), name.strip() or cidr))
            except ValueError:
                pass
    except OSError:
        pass
    return sorted(out, key=lambda x: -x[0].prefixlen)


def known_name(ip, known):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ""
    return next((n for net, n in known if a in net), "")


def corporate_dns(name):
    """True if a reverse DNS name ends with one of CORPORATE_DNS_SUFFIXES (space separated; unset = none)."""
    sufs = cfg.get("CORPORATE_DNS_SUFFIXES", "").lower().split()
    return bool(name) and any(name.lower().rstrip(".").endswith(s) for s in sufs)
