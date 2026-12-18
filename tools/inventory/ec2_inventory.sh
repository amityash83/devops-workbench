#!/usr/bin/env bash
# Every EC2 instance in each account, whatever created it, and what it is used for.
#
#   tools/inventory/ec2_inventory.sh                     every account, as a table
#   tools/inventory/ec2_inventory.sh -f csv > ec2.csv    as CSV
#   tools/inventory/ec2_inventory.sh -p <profile> -s running
#
# Options: -p <profile[,profile...]>  -r <region>  -f table|csv  -h
#          -s <state[,state...]>  only these states (e.g. running,stopped); default all
#                                 (terminated instances stay visible for about an hour)
# Columns: Environment, AccountId, InstanceName, InstanceId, State, PrivateIp,
#          PublicIp, VpcName, VpcId, InstanceType, Launched, UsedBy, Group,
#          ManagedBy, IacRepository, AgentConnected, RunningTasks
#   UsedBy  ECS         registered to the ECS cluster in Group
#           EKS         tagged with an EKS cluster (Group)
#           ASG         in the Auto Scaling group in Group, not ECS/EKS
#           Standalone  none of the above (launched by hand, Terraform ec2, ...)
#   ManagedBy / IacRepository  from the ManagedBy and IAC_Repository (or
#           Repository) tags; "-" when untagged, often a sign it was made by hand
#   AgentConnected / RunningTasks  ECS instances only ("-" for the others)
# Read-only (sts, ec2 describe-instances/describe-vpcs, ecs list/describe).
set -uo pipefail

# -s is extra to the shared options: take it out before common.sh parses the rest.
STATES=""
args=()
while [ $# -gt 0 ]; do
  if [ "$1" = "-s" ]; then STATES="${2:?-s needs a state list}"; shift 2; else args+=("$1"); shift; fi
done
source "$(dirname "$0")/common.sh"
parse_args "${args[@]+"${args[@]}"}"

filter=()
[ -n "$STATES" ] && filter=(--filters "Name=instance-state-name,Values=$STATES")

{
  printf 'Environment\tAccountId\tInstanceName\tInstanceId\tState\tPrivateIp\tPublicIp\tVpcName\tVpcId\tInstanceType\tLaunched\tUsedBy\tGroup\tManagedBy\tIacRepository\tAgentConnected\tRunningTasks\n'
  for profile in "${PROFILES[@]}"; do
    acct=$(account_id "$profile") || continue
    env=$(env_of "$profile")

    if ! ec2_rows=$(aws ec2 describe-instances --profile "$profile" --region "$REGION" "${filter[@]}" \
      --query 'Reservations[].Instances[].[InstanceId, Tags[?Key==`Name`]|[0].Value, State.Name, PrivateIpAddress, PublicIpAddress, VpcId, InstanceType, LaunchTime, Tags[?Key==`aws:autoscaling:groupName`]|[0].Value, Tags[?Key==`eks:cluster-name`]|[0].Value, Tags[?Key==`ManagedBy`]|[0].Value, Tags[?Key==`IAC_Repository`]|[0].Value, Tags[?Key==`Repository`]|[0].Value]' \
      --output text 2>&1); then
      echo "WARN: $profile: describe-instances failed ($(tail -1 <<< "$ec2_rows"))" >&2
      continue
    fi
    [ -z "$ec2_rows" ] && continue
    vpcs=$(vpc_names "$profile")
    ecs=$(ecs_instance_map "$profile" 2> /dev/null) || echo "WARN: $profile: ECS lookup failed; ECS instances shown as ASG/Standalone" >&2

    awk -F'\t' -v env="$env" -v acct="$acct" '
      function v(x) { return (x == "" || x == "None") ? "-" : x }
      FILENAME == "/dev/fd/3" { vpc[$1] = $2; next }
      FILENAME == "/dev/fd/4" { if ($1 != "") { ecs[$1] = $2; agent[$1] = $3; tasks[$1] = $4 }; next }
      {
        ag = "-"; tk = "-"
        if ($1 in ecs)          { used = "ECS"; grp = ecs[$1]; ag = agent[$1]; tk = tasks[$1] }
        else if (v($10) != "-") { used = "EKS"; grp = $10 }
        else if (v($9) != "-")  { used = "ASG"; grp = $9 }
        else                    { used = "Standalone"; grp = "-" }
        repo = (v($12) != "-") ? $12 : v($13)
        print env "\t" acct "\t" v($2) "\t" $1 "\t" $3 "\t" v($4) "\t" v($5) "\t" (($6 in vpc) ? vpc[$6] : "-") "\t" v($6) "\t" $7 "\t" substr($8, 1, 10) "\t" used "\t" grp "\t" v($11) "\t" repo "\t" ag "\t" tk
      }
    ' /dev/fd/3 /dev/fd/4 /dev/stdin 3<<< "$vpcs" 4<<< "$ecs" <<< "$ec2_rows" | sort -t$'\t' -k12,12 -k13,13 -k3,3
  done
} | emit
