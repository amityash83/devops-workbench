#!/usr/bin/env bash
# EC2 instances registered to ECS clusters in each account: name, private IP
# and the VPC they are in.
#
#   tools/inventory/ecs_instance_inventory.sh                    every account, as a table
#   tools/inventory/ecs_instance_inventory.sh -f csv > ecs.csv   as CSV
#   tools/inventory/ecs_instance_inventory.sh -p <profile>
#
# Options: -p <profile[,profile...]>  -r <region>  -f table|csv  -h
# Columns: Environment, AccountId, Cluster, InstanceName, InstanceId, PrivateIp,
#          VpcName, VpcId, InstanceType, State, AgentConnected, RunningTasks
# Instances come from ECS (container instances of every cluster), so Fargate
# tasks and instances that never registered with a cluster are not listed.
# Read-only (sts, ecs list/describe, ec2 describe-instances/describe-vpcs).
set -uo pipefail
source "$(dirname "$0")/common.sh"
parse_args "$@"

{
  printf 'Environment\tAccountId\tCluster\tInstanceName\tInstanceId\tPrivateIp\tVpcName\tVpcId\tInstanceType\tState\tAgentConnected\tRunningTasks\n'
  for profile in "${PROFILES[@]}"; do
    acct=$(account_id "$profile") || continue
    env=$(env_of "$profile")
    aws_p=(--profile "$profile" --region "$REGION")

    vpcs=$(vpc_names "$profile")
    if ! clusters=$(aws ecs list-clusters "${aws_p[@]}" --query 'clusterArns[]' --output text 2>&1); then
      echo "WARN: $profile: list-clusters failed ($(tail -1 <<< "$clusters"))" >&2
      continue
    fi

    for cluster_arn in $clusters; do
      cluster=${cluster_arn##*/}
      mapfile -t cis < <(aws ecs list-container-instances "${aws_p[@]}" --cluster "$cluster" \
        --query 'containerInstanceArns[]' --output text | tr '\t' '\n' | sed '/^$/d')
      [ ${#cis[@]} -eq 0 ] && continue

      # ECS side: instance ID, agent connected, running tasks (100 per call).
      ecs_rows=""
      for ((i = 0; i < ${#cis[@]}; i += 100)); do
        ecs_rows+=$(aws ecs describe-container-instances "${aws_p[@]}" --cluster "$cluster" \
          --container-instances "${cis[@]:i:100}" \
          --query 'containerInstances[].[ec2InstanceId, agentConnected, runningTasksCount]' --output text)$'\n'
      done
      ids=$(cut -f1 <<< "$ecs_rows" | sed '/^$/d' | tr '\n' ' ')

      # EC2 side: name, private IP, VPC, type, state.
      ec2_rows=$(aws ec2 describe-instances "${aws_p[@]}" --instance-ids $ids \
        --query 'Reservations[].Instances[].[InstanceId, Tags[?Key==`Name`]|[0].Value, PrivateIpAddress, VpcId, InstanceType, State.Name]' \
        --output text)

      awk -F'\t' -v env="$env" -v acct="$acct" -v cluster="$cluster" '
        FILENAME == "/dev/fd/3" { vpc[$1] = $2; next }
        FILENAME == "/dev/fd/4" { agent[$1] = ($2 == "True" ? "yes" : "no"); tasks[$1] = $3; next }
        {
          name = ($2 == "" || $2 == "None") ? "-" : $2
          ip   = ($3 == "" || $3 == "None") ? "-" : $3
          v    = ($4 in vpc) ? vpc[$4] : "-"
          print env "\t" acct "\t" cluster "\t" name "\t" $1 "\t" ip "\t" v "\t" $4 "\t" $5 "\t" $6 "\t" agent[$1] "\t" tasks[$1]
        }
      ' /dev/fd/3 /dev/fd/4 /dev/stdin 3<<< "$vpcs" 4<<< "$ecs_rows" <<< "$ec2_rows" | sort -t$'\t' -k4,4 -k6,6
    done
  done
} | emit
