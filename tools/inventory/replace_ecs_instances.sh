#!/usr/bin/env bash
# Replace the EC2 instances of an ECS cluster one at a time, safely: drain,
# wait for 0 tasks, terminate WITHOUT lowering desired capacity (the ASG
# launches the replacement), wait for the cluster and every service to be
# back to full strength, then the next one.
#
#   tools/inventory/replace_ecs_instances.sh -p <profile> -c <cluster>
#   tools/inventory/replace_ecs_instances.sh -p <profile> -c <cluster> -a ami-0123456789abcdef0
#   tools/inventory/replace_ecs_instances.sh ... -n          dry run: checks and list only
#   tools/inventory/replace_ecs_instances.sh ... -y          no confirmation per instance
#
# Options:
#   -p profile       AWS profile (required)
#   -c cluster       ECS cluster name (required)
#   -a ami-id        replace only instances NOT on this AMI (default: the AMI of
#                    the ASG's launch template $Latest, i.e. "replace the old ones")
#   -i id[,id...]    replace exactly these instances instead
#   -r region        default us-east-1
#   -n               dry run: run the checks, print the plan, change nothing
#   -y               don't ask before each instance
#   -t minutes       give up waiting after this long per step (default 20)
#
# Stops BEFORE touching anything if:
#   - a service is mid-deployment (rolloutState != COMPLETED) or below its
#     desired count: replacing instances then kills the old tasks still
#     serving (this has caused an outage before)
#   - an instance isn't ACTIVE or its ECS agent is disconnected
#   - the other instances don't have the memory to take the drained
#     instance's tasks
# Stops AFTER an instance if the cluster or a service doesn't recover in time.
#
# Never changes the ASG's desired/min/max (lowering desired terminates
# instances with their tasks still running).
set -uo pipefail

PROFILE="" CLUSTER="" AMI="" IDS="" REGION="us-east-1" DRY=0 YES=0 TIMEOUT_MIN=20
usage() { sed -n '2,/^set -/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
while getopts "p:c:a:i:r:nyt:h" o; do
  case "$o" in
    p) PROFILE=$OPTARG ;; c) CLUSTER=$OPTARG ;; a) AMI=$OPTARG ;; i) IDS=$OPTARG ;;
    r) REGION=$OPTARG ;; n) DRY=1 ;; y) YES=1 ;; t) TIMEOUT_MIN=$OPTARG ;; h) usage 0 ;; *) usage 2 ;;
  esac
done
[ -n "$PROFILE" ] && [ -n "$CLUSTER" ] || usage 2
A=(--profile "$PROFILE" --region "$REGION")

log() { echo "$(date -u +%H:%M:%S) $*"; }
die() { log "STOP: $*"; exit 1; }
wait_for() { # wait_for <description> <command that succeeds when done>
  local what=$1; shift
  local deadline=$(( $(date +%s) + TIMEOUT_MIN * 60 ))
  until "$@"; do
    [ "$(date +%s)" -ge "$deadline" ] && die "timed out after ${TIMEOUT_MIN} min waiting for: $what"
    timeout 20 tail -f /dev/null 2> /dev/null || true # 20 s pause
  done
}

# ---------------------------------------------------------------- state helpers
ci_arns() { aws ecs list-container-instances "${A[@]}" --cluster "$CLUSTER" --status ACTIVE --query 'containerInstanceArns[]' --output text; }
active_count() { aws ecs list-container-instances "${A[@]}" --cluster "$CLUSTER" --status ACTIVE --query 'length(containerInstanceArns)' --output text; }
# ec2Id status agentConnected runningTasks freeMemory registeredMemory ciArn
ci_table() {
  local arns; arns=$(ci_arns)
  [ -z "$arns" ] && return
  # shellcheck disable=SC2086
  aws ecs describe-container-instances "${A[@]}" --cluster "$CLUSTER" --container-instances $arns \
    --query 'containerInstances[].[ec2InstanceId,status,agentConnected,runningTasksCount,remainingResources[?name==`MEMORY`]|[0].integerValue,registeredResources[?name==`MEMORY`]|[0].integerValue,containerInstanceArn]' --output text
}
services() { aws ecs list-services "${A[@]}" --cluster "$CLUSTER" --query 'serviceArns[]' --output text; }
# name running desired rolloutState deployments
service_table() {
  local s all=() out=""
  read -r -a all <<< "$(services)"
  for ((i = 0; i < ${#all[@]}; i += 10)); do
    out+=$(aws ecs describe-services "${A[@]}" --cluster "$CLUSTER" --services "${all[@]:i:10}" \
      --query 'services[].[serviceName,runningCount,desiredCount,deployments[0].rolloutState,length(deployments)]' --output text)$'\n'
  done
  sed '/^$/d' <<< "$out"
}
services_healthy() { [ -z "$(service_table | awk -F'\t' '$2 != $3 || $4 != "COMPLETED" || $5 != 1')" ]; }

# ---------------------------------------------------------------- pre-checks
log "Cluster $CLUSTER ($PROFILE)"
CI=$(ci_table)
[ -n "$CI" ] || die "no ACTIVE container instances in $CLUSTER"
TARGET_ACTIVE=$(wc -l <<< "$CI")

bad_svc=$(service_table | awk -F'\t' '$2 != $3 || $4 != "COMPLETED" || $5 != 1')
if [ -n "$bad_svc" ]; then
  echo "$bad_svc" | awk -F'\t' '{ printf "  %-28s running %s/%s  rollout %s  deployments %s\n", $1, $2, $3, $4, $5 }'
  die "services above are mid-deployment or below desired count; fix them first"
fi
log "All $(service_table | wc -l) services at desired count, rollout COMPLETED"

bad_ci=$(awk -F'\t' '$2 != "ACTIVE" || $3 != "True"' <<< "$CI")
[ -z "$bad_ci" ] || die "instances not ACTIVE / agent disconnected: $(cut -f1 <<< "$bad_ci" | tr '\n' ' ')"

ids=$(cut -f1 <<< "$CI" | tr '\n' ' ')
ASG=$(aws ec2 describe-instances "${A[@]}" --instance-ids $ids \
  --query 'Reservations[].Instances[].Tags[?Key==`aws:autoscaling:groupName`].Value[]' --output text | tr '\t' '\n' | sort -u)
[ "$(wc -l <<< "$ASG")" = 1 ] && [ -n "$ASG" ] || die "instances must all be in one Auto Scaling group (found: ${ASG:-none})"
read -r DESIRED LT_ID LT_VER <<< "$(aws autoscaling describe-auto-scaling-groups "${A[@]}" --auto-scaling-group-names "$ASG" \
  --query 'AutoScalingGroups[0].[DesiredCapacity,LaunchTemplate.LaunchTemplateId,LaunchTemplate.Version]' --output text)"
[ "$DESIRED" = "$TARGET_ACTIVE" ] || die "ASG $ASG desired=$DESIRED but $TARGET_ACTIVE ACTIVE container instances; settle that first"
NEW_AMI=$(aws ec2 describe-launch-template-versions "${A[@]}" --launch-template-id "$LT_ID" --versions "${LT_VER:-\$Latest}" \
  --query 'LaunchTemplateVersions[0].LaunchTemplateData.ImageId' --output text)
log "ASG $ASG: desired $DESIRED; new instances get $NEW_AMI ($LT_ID $LT_VER)"
[ -n "$AMI" ] || AMI=$NEW_AMI

# Instances to replace, least busy first.
if [ -n "$IDS" ]; then
  TODO=$(tr ',' '\n' <<< "$IDS")
else
  TODO=$(aws ec2 describe-instances "${A[@]}" --instance-ids $ids --query 'Reservations[].Instances[].[InstanceId,ImageId]' --output text |
    awk -F'\t' -v ami="$AMI" '$2 != ami { print $1 }')
fi
TODO=$(for id in $TODO; do awk -F'\t' -v id="$id" '$1 == id { print $4 "\t" $1 }' <<< "$CI"; done | sort -n | cut -f2)
[ -n "$TODO" ] || { log "Nothing to replace: every instance is on $AMI"; exit 0; }

echo
printf '  %-21s %-6s %-10s %s\n' INSTANCE TASKS FREE_MEM AMI
for id in $(cut -f1 <<< "$CI"); do
  row=$(awk -F'\t' -v id="$id" '$1 == id' <<< "$CI")
  ami=$(aws ec2 describe-instances "${A[@]}" --instance-ids "$id" --query 'Reservations[0].Instances[0].ImageId' --output text)
  mark=$(grep -qx "$id" <<< "$TODO" && echo "  <- replace" || true)
  printf '  %-21s %-6s %-10s %s%s\n' "$id" "$(cut -f4 <<< "$row")" "$(cut -f5 <<< "$row")" "$ami" "$mark"
done
echo

# Capacity: the busiest instance to replace must fit in what the others have free.
for id in $TODO; do
  used=$(awk -F'\t' -v id="$id" '$1 == id { print $6 - $5 }' <<< "$CI")
  free_others=$(awk -F'\t' -v id="$id" '$1 != id { s += $5 } END { print s + 0 }' <<< "$CI")
  [ "$used" -le "$free_others" ] || die "$id has ${used} MiB reserved; the other instances have only ${free_others} MiB free"
done
log "Capacity OK: each instance's tasks fit on the others"
log "Order (least busy first): $(echo $TODO)"

[ "$DRY" = 1 ] && { log "Dry run: would replace $(wc -l <<< "$TODO") instance(s) in that order; nothing changed"; exit 0; }

# ---------------------------------------------------------------- replace
n=0; total=$(wc -l <<< "$TODO")
for id in $TODO; do
  n=$((n + 1))
  echo; log "[$n/$total] $id"
  if [ "$YES" != 1 ]; then
    read -r -p "  Drain and replace $id? [y/N] " ans < /dev/tty
    [ "$ans" = y ] || [ "$ans" = Y ] || die "stopped by user before $id (nothing changed for it)"
  fi
  services_healthy || die "a service is not at full strength any more; check before continuing"

  ci=$(aws ecs list-container-instances "${A[@]}" --cluster "$CLUSTER" --filter "ec2InstanceId==$id" --query 'containerInstanceArns[0]' --output text)
  [ "$ci" != "None" ] || die "$id is not registered to $CLUSTER"
  aws ecs update-container-instances-state "${A[@]}" --cluster "$CLUSTER" --container-instances "$ci" --status DRAINING > /dev/null || die "could not drain $id"
  log "  draining"
  tasks_zero() { [ "$(aws ecs describe-container-instances "${A[@]}" --cluster "$CLUSTER" --container-instances "$ci" --query 'containerInstances[0].runningTasksCount' --output text)" = 0 ]; }
  wait_for "$id to run 0 tasks" tasks_zero
  log "  0 tasks; waiting for services to settle on the other instances"
  wait_for "services back at desired count after draining $id" services_healthy

  aws autoscaling terminate-instance-in-auto-scaling-group "${A[@]}" --instance-id "$id" --no-should-decrement-desired-capacity > /dev/null || die "could not terminate $id"
  log "  terminated (desired capacity unchanged); waiting for the replacement"
  gone_and_back() { [ "$(active_count)" = "$TARGET_ACTIVE" ] && ! ci_table | cut -f1 | grep -qx "$id"; }
  wait_for "$TARGET_ACTIVE ACTIVE instances again" gone_and_back
  new=$(ci_table | cut -f1 | grep -vxF -f <(cut -f1 <<< "$CI") | tr '\n' ' ')
  log "  replacement registered: ${new:-?}"
  wait_for "every service at desired count with rollout COMPLETED" services_healthy
  log "  services healthy"
  CI=$(ci_table) # the next capacity check uses the current instances
done

echo; log "Done: replaced $total instance(s)."
ci_table | awk -F'\t' '{ printf "  %s  %s  agent=%s  tasks=%s\n", $1, $2, $3, $4 }'
