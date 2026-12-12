# Terraform plugin cache: stop `.terraform` folders filling the disk

*Learned: 10 Dec 2026 · Applies to: any machine where many Terraform stacks are planned locally (e.g. an infra repo with one folder per stack)*

## Symptom

- `terraform init` or `terraform plan` fails with:
  ```
  Error: Failed to install provider
  Error while installing hashicorp/aws v6.56.0: mkdir .terraform/providers/...
  ```
  or `Error: Required plugins are not installed`.
- `df -h /home` shows the disk almost full (it was **96 % full, 4.4 GB free** on a 98 GB disk).

## Cause

Every Terraform stack (each folder with its own backend) has its own `.terraform/` folder, and by default
`terraform init` downloads a **full copy of every provider** into it. The AWS provider is about **880 MB**.

In the infra repo I hit this with there are ~100 stack folders, so:

| Provider | Copies | Space |
|---|---|---|
| `terraform-provider-aws_v6.56.0` | 93 | **81.7 GB** |
| postgresql, random, cloudinit, tls | 23 | 0.5 GB |

`.terraform` folders took **79 GB of the 98 GB disk**.

To measure it:
```bash
cd ~/code/<infra-repo>/<stacks-root>
find . -type d -name .terraform -prune | wc -l                                   # how many
find . -type d -name .terraform -prune -print0 | du -csh --files0-from=- | tail -1 # how big
```

## Fix

### 1. Turn on the shared plugin cache (once per machine)

```bash
mkdir -p ~/.terraform.d/plugin-cache
cat >> ~/.terraformrc <<'EOF'
plugin_cache_dir = "$HOME/.terraform.d/plugin-cache"
EOF
```
(Alternative: `export TF_PLUGIN_CACHE_DIR=$HOME/.terraform.d/plugin-cache` in `~/.bashrc`.)

From then on `terraform init` downloads each provider version **once** into the cache and only **links**
to it from each stack's `.terraform/`.

### 2. Remove the old copies

```bash
cd ~/code/<infra-repo>/<stacks-root>
find . -type d -name .terraform -prune -exec rm -rf {} +
df -h /home
```
Safe because `.terraform/` only holds downloaded providers/modules and the backend settings — all
rebuilt by `terraform init`. **State is in S3**, and `.terraform.lock.hcl` (the provider versions) is a
separate file that stays.

Do step 1 **before** step 2, or the next inits fill the disk again.

## Result

| | Before | After |
|---|---|---|
| `/home` used | 96 % (94 GB) | **16 % (16 GB)** |
| AWS provider per stack | ~880 MB copy | **76 KB** (link to the cache) |
| Plugin cache | — | 855 MB (one copy of each provider version) |

Check that a stack uses the cache (the provider folder is a symlink):
```bash
ls -l .terraform/providers/registry.terraform.io/hashicorp/aws/*/   # -> ~/.terraform.d/plugin-cache/...
```

## Good to know

- After deleting `.terraform/`, the first `terraform init` in each stack takes a few seconds (links only).
  `plan-service` (in `~/.local/bin`) runs `init` itself when the folder is missing.
- Stacks that use **pinned modules from GitHub** (`git::https://github.com/...?ref=...`) still need GitHub
  access at init, e.g. over SSH:
  ```bash
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=url.git@github.com:.insteadOf GIT_CONFIG_VALUE_0=https://github.com/ terraform init
  ```
- The cache grows by ~880 MB per **new provider version** (e.g. when the repo moves from 6.56 to 6.57).
  Old versions can be removed from `~/.terraform.d/plugin-cache/registry.terraform.io/hashicorp/aws/`
  once no stack's `.terraform.lock.hcl` uses them.
- To plan a stack without touching its own `.terraform/` (e.g. for a quick read-only check), use a
  separate data folder: `TF_DATA_DIR=/tmp/somewhere terraform init && TF_DATA_DIR=/tmp/somewhere terraform plan`.
- CI is not affected: runners start clean each time.

## References

- Terraform CLI configuration, `plugin_cache_dir`:
  https://developer.hashicorp.com/terraform/cli/config/config-file#provider-plugin-cache
