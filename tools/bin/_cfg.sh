# Shared config loader for the workbench bash scripts. Source it:
#   . "$(dirname "$(readlink -f "$0")")/_cfg.sh"
# Reads ~/.config/workbench/config.env (or $WORKBENCH_CONFIG) — KEY=value lines, also read by the
# Python scripts — and provides:
#   cfg_env_ok <env>          exit 2 with the list if <env> is not in ENVS
#   cfg_pat <PATTERN_KEY> <env>   value of the key with {env} filled in   (e.g. cfg_pat AWS_PROFILE_PATTERN dev)
#   cfg_env <KEY> <env>       value of KEY_<env>                      (e.g. cfg_env ACCOUNT prod)
#   cfg_path <value>          ~ / $HOME expanded
WORKBENCH_CONFIG=${WORKBENCH_CONFIG:-$HOME/.config/workbench/config.env}
_cfg_example="$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")/config.example.env"
if [ ! -r "$WORKBENCH_CONFIG" ]; then
  echo "workbench config: $WORKBENCH_CONFIG not found." >&2
  echo "  Create it from the example:" >&2
  echo "    mkdir -p ~/.config/workbench && cp $_cfg_example ~/.config/workbench/config.env" >&2
  echo "  then fill in the real values (or set WORKBENCH_CONFIG to another file)." >&2
  exit 2
fi
if grep -vE '^[[:space:]]*#' "$WORKBENCH_CONFIG" | grep -qE '\$\(|`'; then
  echo "workbench config: commands are not allowed in $WORKBENCH_CONFIG" >&2; exit 2
fi
# shellcheck disable=SC1090
. "$WORKBENCH_CONFIG"

cfg_need() { local k; for k in "$@"; do [ -n "${!k:-}" ] || { echo "workbench config: $k is missing in $WORKBENCH_CONFIG (see $_cfg_example)" >&2; exit 2; }; done; }
cfg_path() { local v=$1; v=${v/#\~/$HOME}; echo "${v//\$HOME/$HOME}"; }
cfg_pat() { cfg_need "$1"; local v=${!1}; echo "${v//\{env\}/$2}"; }
cfg_env() { local k="$1_$2"; cfg_need "$k"; cfg_path "${!k}"; }
cfg_env_ok() {
  local e; for e in $ENVS; do [ "$e" = "$1" ] && return 0; done
  echo "unknown environment '$1' (ENVS in $WORKBENCH_CONFIG: $ENVS)" >&2; exit 2
}
cfg_need ENVS AWS_REGION
