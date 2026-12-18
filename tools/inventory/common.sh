# Shared by the inventory scripts; source it, don't run it.
#
# Options every script accepts:
#   -p <profile[,profile...]>  AWS profiles to query (default: every account in
#                              .github/terraform-accounts.conf of the infra repo,
#                              IAC_REPO in ~/.config/workbench/config.env)
#   -r <region>                region (default: us-east-1)
#   -f table|csv               output format (default: table)
#   -h                         help
#
# Read-only: only describe/list calls. An account that fails (expired SSO
# session, no access) is reported on stderr and skipped; the others still run.

# The account list lives in the infra repo (IAC_REPO in the workbench config).
# shellcheck disable=SC1091
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../bin/_cfg.sh"
cfg_need IAC_REPO
ACCOUNTS_CONF="$(cfg_path "$IAC_REPO")/.github/terraform-accounts.conf"

PROFILES=()
REGION="us-east-1"
FORMAT="table"

usage() {
  sed -n '2,/^set -/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
  exit "${1:-0}"
}

parse_args() {
  local opt
  while getopts "p:r:f:h" opt; do
    case "$opt" in
      p) IFS=, read -r -a PROFILES <<< "$OPTARG" ;;
      r) REGION="$OPTARG" ;;
      f) FORMAT="$OPTARG" ;;
      h) usage 0 ;;
      *) usage 2 ;;
    esac
  done
  case "$FORMAT" in table | csv) ;; *) echo "Unknown format: $FORMAT (table or csv)" >&2; exit 2 ;; esac
  if [ ${#PROFILES[@]} -eq 0 ]; then
    if [ ! -f "$ACCOUNTS_CONF" ]; then
      echo "No -p given and $ACCOUNTS_CONF not found" >&2
      exit 2
    fi
    mapfile -t PROFILES < <(awk '!/^#/ && NF >= 2 { print $2 }' "$ACCOUNTS_CONF")
  fi
}

# Environment label for a profile: the account name (first column) from the
# accounts file, else the profile itself.
env_of() {
  local e
  e=$(awk -v p="$1" '!/^#/ && $2 == p { print $1; exit }' "$ACCOUNTS_CONF" 2> /dev/null)
  echo "${e:-$1}"
}

# Account ID for a profile, or empty (with a warning) if the profile can't be used.
account_id() {
  local id
  if ! id=$(aws sts get-caller-identity --profile "$1" --query Account --output text 2>&1); then
    echo "WARN: $1: skipped ($(tail -1 <<< "$id"))" >&2
    return 1
  fi
  echo "$id"
}

# "vpc-id<TAB>Name" for every VPC in the profile's region ("-" when unnamed).
vpc_names() {
  aws ec2 describe-vpcs --profile "$1" --region "$REGION" \
    --query 'Vpcs[].[VpcId, Tags[?Key==`Name`]|[0].Value]' --output text |
    awk -F'\t' '{ print $1 "\t" (($2 == "" || $2 == "None") ? "-" : $2) }'
}

# "instance-id<TAB>cluster<TAB>agentConnected(yes/no)<TAB>runningTasks" for every
# EC2 instance registered to an ECS cluster in the profile's region.
ecs_instance_map() {
  local cluster_arn cluster cis i
  local aws_p=(--profile "$1" --region "$REGION")
  for cluster_arn in $(aws ecs list-clusters "${aws_p[@]}" --query 'clusterArns[]' --output text); do
    cluster=${cluster_arn##*/}
    mapfile -t cis < <(aws ecs list-container-instances "${aws_p[@]}" --cluster "$cluster" \
      --query 'containerInstanceArns[]' --output text | tr '\t' '\n' | sed '/^$/d')
    for ((i = 0; i < ${#cis[@]}; i += 100)); do
      aws ecs describe-container-instances "${aws_p[@]}" --cluster "$cluster" \
        --container-instances "${cis[@]:i:100}" \
        --query 'containerInstances[].[ec2InstanceId, agentConnected, runningTasksCount]' --output text |
        awk -F'\t' -v c="$cluster" '{ print $1 "\t" c "\t" ($2 == "True" ? "yes" : "no") "\t" $3 }'
    done
  done
}

# Reads tab-separated rows (first row = header) and prints them in $FORMAT.
emit() {
  if [ "$FORMAT" = csv ]; then
    awk -F'\t' '{
      line = ""
      for (i = 1; i <= NF; i++) {
        v = $i
        if (v ~ /[",]/) { gsub(/"/, "\"\"", v); v = "\"" v "\"" }
        line = line (i > 1 ? "," : "") v
      }
      print line
    }'
  else
    column -t -s $'\t'
  fi
}
