#!/usr/bin/env bash
# VPC name and ID in each account.
#
#   tools/inventory/vpc_inventory.sh                    every account, as a table
#   tools/inventory/vpc_inventory.sh -f csv > vpcs.csv  as CSV
#   tools/inventory/vpc_inventory.sh -p <profile>
#
# Options: -p <profile[,profile...]>  -r <region>  -f table|csv  -h
# Columns: Environment, AccountId, Region, VpcName, VpcId, CIDR, Default, State
# Read-only (sts get-caller-identity, ec2 describe-vpcs).
set -uo pipefail
source "$(dirname "$0")/common.sh"
parse_args "$@"

{
  printf 'Environment\tAccountId\tRegion\tVpcName\tVpcId\tCIDR\tDefault\tState\n'
  for profile in "${PROFILES[@]}"; do
    acct=$(account_id "$profile") || continue
    env=$(env_of "$profile")
    if ! out=$(aws ec2 describe-vpcs --profile "$profile" --region "$REGION" \
      --query 'Vpcs[].[Tags[?Key==`Name`]|[0].Value, VpcId, CidrBlock, IsDefault, State]' \
      --output text 2>&1); then
      echo "WARN: $profile: describe-vpcs failed ($(tail -1 <<< "$out"))" >&2
      continue
    fi
    [ -z "$out" ] && continue
    awk -F'\t' -v env="$env" -v acct="$acct" -v region="$REGION" '{
      name = ($1 == "" || $1 == "None") ? "-" : $1
      print env "\t" acct "\t" region "\t" name "\t" $2 "\t" $3 "\t" ($4 == "True" ? "yes" : "no") "\t" $5
    }' <<< "$out" | sort -t$'\t' -k4,4
  done
} | emit
