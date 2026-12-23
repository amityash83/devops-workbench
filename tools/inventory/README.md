# Inventory scripts

Scripts that list what runs in your AWS accounts, for a
regular inventory (VPCs, ECS instances, every EC2 instance). The inventory scripts don't
change anything. They live in the workbench, not in the infra repo; the
default account list is read from the infra repo's
`.github/terraform-accounts.conf` (`IAC_REPO` in `~/.config/workbench/config.env`).

| Script | Lists | Use it for |
|---|---|---|
| `vpc_inventory.sh` | Each VPC: name, ID, CIDR, default VPC or not | Which networks exist in which account |
| `ecs_instance_inventory.sh` | EC2 instances registered to an ECS cluster: cluster, name, private IP, VPC, agent connected, running tasks | ECS capacity per cluster |
| `cmdb_ecs_servers.sh` | ECS cluster hosts in the ServiceNow CMDB upload format (fixed CMDB values from the `CMDB_*` config keys) | CMDB server records |
| `ec2_inventory.sh` | **Every** EC2 instance, any state, with what it is used for (ECS, EKS, ASG or Standalone), its IaC tags, and for ECS instances the cluster, agent status and running tasks | The full picture, including instances made by hand or by other repos. **Includes everything `ecs_instance_inventory.sh` shows** |

For a regular inventory, `vpc_inventory.sh` + `ec2_inventory.sh` are enough; `ecs_instance_inventory.sh` is a shorter view of only the ECS instances (filter `ec2_inventory.sh` on `UsedBy = ECS` for the same rows).

`common.sh` holds the shared code (options, account list, output); source it, don't run it.

## Replacing ECS instances (`replace_ecs_instances.sh`)

Unlike the inventory scripts, this one **changes things**: it drains and
terminates ECS instances so the Auto Scaling group replaces them (e.g. after a
launch template change such as a new AMI or the CloudWatch agent). It runs one
instance at a time and refuses to start unless it's safe.

```bash
# Always dry-run first: checks + the list, changes nothing
tools/inventory/replace_ecs_instances.sh -p <profile> -c <cluster> -n
# Then for real (asks before each instance; -y to skip the questions)
tools/inventory/replace_ecs_instances.sh -p <profile> -c <cluster>
```

- **Picks** instances not on the launch template's current AMI (or `-a ami-…`,
  or exactly `-i id,id`), least busy first.
- **Stops before starting** if any service is mid-deployment or below its
  desired count, an instance is not ACTIVE or its agent is disconnected, the
  ASG's desired count doesn't match the cluster, or the other instances lack
  the memory for a drained instance's tasks.
- **Per instance:** drain → wait for 0 tasks and services to settle →
  terminate *without* lowering desired capacity → wait for the replacement to
  register and every service to be back at full strength. Stops if any step
  takes longer than `-t` minutes (default 20).
- **Never changes desired/min/max.** Lowering desired makes the ASG terminate
  instances with their tasks still running.

## Prerequisites

- AWS CLI v2, with a profile per account listed in the accounts file, and a valid session for each
  (log in first if you use SSO).
- bash, awk and `column`. No jq needed.
- Read access: `ec2:DescribeVpcs`, `ec2:DescribeInstances`, `ecs:List*`,
  `ecs:DescribeContainerInstances`, `sts:GetCallerIdentity`. `ReadOnlyAccess` is enough.

## Usage

Run from the workbench root (or put `tools/inventory` on your PATH). Without `-p`, the account list comes from `$IAC_REPO/.github/terraform-accounts.conf`.

```bash
tools/inventory/vpc_inventory.sh                       # every account, as a table
tools/inventory/ecs_instance_inventory.sh -f csv > ecs.csv
tools/inventory/ec2_inventory.sh -p <profile> -s running,stopped
```

| Option | Meaning | Default |
|---|---|---|
| `-p a,b` | AWS profiles to query | every account in `.github/terraform-accounts.conf` |
| `-r region` | Region | `us-east-1` |
| `-f table\|csv` | Output format | `table` |
| `-s state,...` | `ec2_inventory.sh` only: instance states, e.g. `running,stopped` | all states |
| `-h` | Help (also lists the columns) | |

Runtime: about 20–30 seconds for a handful of accounts; accounts with many
clusters and instances take longest.

## Regular inventory

Keep each run in a dated folder, so runs can be compared:

```bash
D=~/inventory/$(date +%F); mkdir -p "$D"
tools/inventory/vpc_inventory.sh -f csv          > "$D/vpcs.csv"
tools/inventory/ec2_inventory.sh -f csv -s running,stopped > "$D/ec2.csv"

# What changed since the previous run (instances added or removed):
diff <(cut -d, -f4 ~/inventory/<previous-date>/ec2.csv | sort) <(cut -d, -f4 "$D/ec2.csv" | sort)
```

**Check every run for `WARN:` lines.** An account that fails (expired session,
missing profile) is skipped with a warning and the others still run, so a CSV
can be silently incomplete. Every account should appear in the `Environment`
column.

## Reading the results

- **`UsedBy` (`ec2_inventory.sh`):**
  - `ECS`: registered to the ECS cluster in `Group`.
  - `EKS`: tagged with an EKS cluster.
  - `ASG`: in the Auto Scaling group in `Group`, but not ECS or EKS.
  - `Standalone`: none of these (launched by hand, by Terraform as a single instance, ...).
- **`ManagedBy` / `IacRepository`**: from the `ManagedBy` and `IAC_Repository`
  (or `Repository`) tags. `-` usually means the resource was made by hand, so
  no repository owns it.
- **A shared account can hold more than your product** (hub VPCs, older
  environments, other teams' clusters). Use the `IacRepository` and
  `ManagedBy` columns to tell which resources your infra repo owns.
- Counts change between runs: some ECS clusters scale automatically.
- Terminated instances stay visible for about an hour and cost nothing; leave
  them out with `-s running,stopped`.

## Limits

- **EC2 only** (plus VPCs). Fargate tasks, Lambda, RDS, load balancers, S3 and
  so on aren't covered. Each would be another small script in the same style.
- **One region per run** (`-r`). Default `us-east-1`.
- **"ECS" means registered with ECS right now.** An instance meant for ECS
  whose agent is stopped or never registered shows as `ASG` or `Standalone`.
  An ECS-optimized AMI, an Auto Scaling group or an ECS instance profile on a
  `Standalone` instance is the sign to look for.
- A new account is picked up when it's added to `.github/terraform-accounts.conf`
  (or pass it with `-p`).

## Handling the output

The CSVs contain account IDs, private IPs, instance names and VPC layout. That's
internal information: keep it on internal storage, and don't paste it into
public places or tickets visible outside the team.
