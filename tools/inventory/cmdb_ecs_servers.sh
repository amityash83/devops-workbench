#!/usr/bin/env bash
# ECS cluster EC2 hosts as a ServiceNow CMDB upload CSV (one row per host).
#
#   tools/inventory/cmdb_ecs_servers.sh                         dev, staging, preprod, prod
#   tools/inventory/cmdb_ecs_servers.sh -e staging,prod > cmdb.csv
#   tools/inventory/cmdb_ecs_servers.sh -d ~/inventory/$(date +%F)  one CSV per environment
#
# Options:
#   -e env[,env...]   environments (default: ENVS in ~/.config/workbench/config.env)
#   -s state,...      instance states (default: running)
#   -o file           write to this file instead of stdout
#   -d dir            one file per environment: <dir>/ecs-cmdb-<env>.csv
#   -h                help
#
# Hosts come from the app's ECS cluster of each environment (ECS_CLUSTER_PATTERN, e.g.
# example-dev-app): the container instances registered with it, plus any instance in
# its Auto Scaling group (ECS_ASG_PATTERN) that is not registered (yet).
# Server Name = EC2 Name tag (falls back to the hostname when untagged). The Name tag is the same
# on every ASG host of an environment, so "Host Name" (EC2 private hostname) tells them apart.
# Operating System comes from the AMI name (e.g. "Amazon Linux 2023").
# Fixed CMDB values (owners, BA/LeanIX/AS numbers, ...) come from the CMDB_* keys in the config.
# Read-only (sts, ecs list/describe, ec2 describe-instances/describe-images).
set -uo pipefail
# shellcheck disable=SC1091
. "$(dirname "$(readlink -f "$0")")/../bin/_cfg.sh"
cfg_need AWS_PROFILE_PATTERN ECS_CLUSTER_PATTERN ECS_ASG_PATTERN \
  CMDB_DOMAIN CMDB_BUSINESS_OWNER CMDB_SERVICE_OWNER CMDB_BUSINESS_UNIT CMDB_COMPANY CMDB_SUPPORT_GROUP \
  CMDB_BA_NUMBER CMDB_LEANIX_ID

# ---- fixed CMDB values (config: CMDB_*; CMDB_AS_NUMBER_<env> per environment) ----------
SERVER_PLATFORM=${CMDB_SERVER_PLATFORM:-AWS EC2}
DOMAIN=$CMDB_DOMAIN
DOMAIN_OTHER=${CMDB_DOMAIN_OTHER:-NA}
BUSINESS_OWNER=$CMDB_BUSINESS_OWNER
SERVICE_OWNER=$CMDB_SERVICE_OWNER
APP_HOSTED=${CMDB_APP_HOSTED:-None}
BUSINESS_UNIT=$CMDB_BUSINESS_UNIT
COMPANY=$CMDB_COMPANY
SUPPORT_GROUP=$CMDB_SUPPORT_GROUP
SERVER_FUNCTION=${CMDB_SERVER_FUNCTION:-Tool}
BA_NUMBER=$CMDB_BA_NUMBER
LEANIX_ID=$CMDB_LEANIX_ID
as_number() { local k="CMDB_AS_NUMBER_$1"; echo "${!k:-}"; }
declare -A ENV_LABEL=([dev]=Dev [staging]=Staging [preprod]=Preprod [prod]=Prod)
# -----------------------------------------------------------------------------------------

usage() { sed -n '2,/^set -/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

ENV_LIST=$ENVS STATES="running" OUT="" DIR=""
while getopts "e:s:o:d:h" opt; do
  case "$opt" in
    e) ENV_LIST=${OPTARG//,/ } ;;
    s) STATES=$OPTARG ;;
    o) OUT=$OPTARG ;;
    d) DIR=$OPTARG ;;
    h) usage 0 ;;
    *) usage 2 ;;
  esac
done
for e in $ENV_LIST; do cfg_env_ok "$e"; done
REGION=$AWS_REGION
LOCATION="AWS ($REGION)"

# "Amazon Linux 2023" etc. from an AMI name/description; falls back to PlatformDetails.
os_of() {
  local s="$1 $2"
  case "$s" in
    *"Amazon Linux 2023"*) echo "Amazon Linux 2023" ;;
    *"Amazon Linux 2"*) echo "Amazon Linux 2" ;;
    *Bottlerocket*) echo "Bottlerocket" ;;
    *Windows_Server-2022* | *"Windows Server 2022"*) echo "Windows Server 2022" ;;
    *Windows_Server-2019* | *"Windows Server 2019"*) echo "Windows Server 2019" ;;
    *Ubuntu*) echo "Ubuntu" ;;
    *"Red Hat"* | *RHEL*) echo "Red Hat Enterprise Linux" ;;
    *) echo "${3:-Linux}" ;;
  esac
}

csv() {
  awk -F'\t' '{
    line = ""
    for (i = 1; i <= NF; i++) {
      v = $i
      if (v ~ /[",]/) { gsub(/"/, "\"\"", v); v = "\"" v "\"" }
      line = line (i > 1 ? "," : "") v
    }
    print line
  }'
}

run() {
  printf '%s\t' "Server Name" "Host Name" "Instance ID" "Private IP" "State" \
    "Server Platform" "Domain" "Domain (Other)" "Operating System" "Environment" \
    "Business owner" "Service owner" "Application Hosted on Server" "Business Unit" "Company" \
    "Support Group" "Server Function" "Location" "BA Number" "LeanIX ID" "AS Number" \
    "AWS Account ID" "ECS Cluster"
  printf '\n'

  for env in $ENV_LIST; do
    local profile cluster asg acct ids cis ami_ids
    profile=$(cfg_pat AWS_PROFILE_PATTERN "$env")
    cluster=$(cfg_pat ECS_CLUSTER_PATTERN "$env")
    asg=$(cfg_pat ECS_ASG_PATTERN "$env")
    local aws_p=(--profile "$profile" --region "$REGION")

    if ! acct=$(aws sts get-caller-identity "${aws_p[@]}" --query Account --output text 2>&1); then
      echo "WARN: $env ($profile): skipped ($(tail -1 <<< "$acct"))" >&2
      continue
    fi

    # Registered container instances + ASG members.
    mapfile -t cis < <(aws ecs list-container-instances "${aws_p[@]}" --cluster "$cluster" \
      --query 'containerInstanceArns[]' --output text 2> /dev/null | tr '\t' '\n' | sed '/^$/d')
    ids=""
    for ((i = 0; i < ${#cis[@]}; i += 100)); do
      ids+=" $(aws ecs describe-container-instances "${aws_p[@]}" --cluster "$cluster" \
        --container-instances "${cis[@]:i:100}" --query 'containerInstances[].ec2InstanceId' --output text)"
    done
    ids+=" $(aws ec2 describe-instances "${aws_p[@]}" \
      --filters "Name=tag:aws:autoscaling:groupName,Values=$asg" "Name=instance-state-name,Values=$STATES" \
      --query 'Reservations[].Instances[].InstanceId' --output text)"
    ids=$(tr ' \t' '\n\n' <<< "$ids" | sed '/^$/d' | sort -u | tr '\n' ' ')
    if [ -z "${ids// /}" ]; then
      echo "WARN: $env: no hosts found in cluster $cluster / ASG $asg" >&2
      continue
    fi

    local ec2
    # shellcheck disable=SC2086
    ec2=$(aws ec2 describe-instances "${aws_p[@]}" --instance-ids $ids \
      --filters "Name=instance-state-name,Values=$STATES" \
      --query 'Reservations[].Instances[].[Tags[?Key==`Name`]|[0].Value, PrivateDnsName, InstanceId, PrivateIpAddress, InstanceType, State.Name, ImageId, PlatformDetails]' \
      --output text)
    [ -z "$ec2" ] && { echo "WARN: $env: no hosts in state $STATES" >&2; continue; }

    # AMI -> operating system (AMIs no longer available fall back to PlatformDetails).
    declare -A os=()
    ami_ids=$(cut -f7 <<< "$ec2" | sort -u | tr '\n' ' ')
    while IFS=$'\t' read -r id name desc; do
      [ -n "$id" ] && os[$id]=$(os_of "$name" "$desc")
    done < <(aws ec2 describe-images "${aws_p[@]}" --image-ids $ami_ids \
      --query 'Images[].[ImageId, Name, Description]' --output text 2> /dev/null)

    while IFS=$'\t' read -r name host iid ip itype state ami platform; do
      host=${host%%.*}
      [ "$name" = None ] && name=""
      printf '%s\t' "${name:-${host:-$iid}}" "${host:-$iid}" "$iid" "$ip" "$state" \
        "$SERVER_PLATFORM" "$DOMAIN" "$DOMAIN_OTHER" "${os[$ami]:-$(os_of "" "" "$platform")}" "${ENV_LABEL[$env]:-$env}" \
        "$BUSINESS_OWNER" "$SERVICE_OWNER" "$APP_HOSTED" "$BUSINESS_UNIT" "$COMPANY" \
        "$SUPPORT_GROUP" "$SERVER_FUNCTION" "$LOCATION" "$BA_NUMBER" "$LEANIX_ID" "$(as_number "$env")" \
        "$acct" "$cluster"
      printf '\n'
    done < <(sort -t$'\t' -k4,4V <<< "$ec2")
    unset os
    echo "$env: $(wc -l <<< "$ec2") host(s)" >&2
  done
}

if [ -n "$DIR" ]; then
  mkdir -p "$DIR" || exit 2
  for e in $ENV_LIST; do
    f="$DIR/ecs-cmdb-$e.csv"
    ENV_LIST=$e run | sed 's/\t$//' | csv > "$f"
    n=$(($(wc -l < "$f") - 1))
    if [ "$n" -gt 0 ]; then echo "wrote $f ($n rows)" >&2; else rm -f "$f"; echo "WARN: $e: no rows, no file written" >&2; fi
  done
elif [ -n "$OUT" ]; then
  run | sed 's/\t$//' | csv > "$OUT"
  echo "wrote $OUT ($(($(wc -l < "$OUT") - 1)) rows)" >&2
else
  run | sed 's/\t$//' | csv
fi
