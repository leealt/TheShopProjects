#!/usr/bin/env bash
# Set the deploy settings for infra/deploy.sh in your current terminal.
#
#   source infra/predeploy.sh     # asks for each setting; press Enter to keep the value shown
#   ./infra/deploy.sh             # then deploy (or ./infra/deploy.sh --code-only)
#
# It has to be sourced (". infra/predeploy.sh" works too): a script that is run normally
# cannot change its parent terminal's variables. Works in zsh and bash. Running it again
# offers the values you chose last time. Needs the Azure CLI, signed in (az login).

# Defaults, used when the variable isn't already set in this terminal. The subscription
# defaults to the Azure CLI's current one (az account show).
_predeploy_default_APP_NAME="theshop-events-prod"
_predeploy_default_NETWORK="public"
_predeploy_default_TIME_ZONE="America/Chicago"

_predeploy_sourced=0
if [ -n "${ZSH_VERSION:-}" ]; then
  case "${ZSH_EVAL_CONTEXT:-}" in *:file*) _predeploy_sourced=1 ;; esac
elif [ -n "${BASH_VERSION:-}" ] && [ "${BASH_SOURCE[0]}" != "$0" ]; then
  _predeploy_sourced=1
fi
if [ "$_predeploy_sourced" -ne 1 ]; then
  echo "Run this with: source infra/predeploy.sh" >&2
  echo "(Run normally, its settings would disappear as soon as it finished.)" >&2
  exit 1
fi

if ! command -v az >/dev/null 2>&1; then
  echo "Install the Azure CLI first: brew install azure-cli" >&2
  return 1
fi
_predeploy_default_SUBSCRIPTION="$(az account show --query id -o tsv 2>/dev/null)"
if [ -z "$_predeploy_default_SUBSCRIPTION" ]; then
  echo "Sign in first: az login" >&2
  unset _predeploy_default_SUBSCRIPTION _predeploy_sourced _predeploy_default_APP_NAME \
    _predeploy_default_NETWORK _predeploy_default_TIME_ZONE
  return 1
fi

# Is the value acceptable for this setting? Prints the reason when it isn't. A valid
# value may be tidied into _predeploy_tidy (a subscription name becomes its ID).
_predeploy_check() {
  _predeploy_tidy="$2"
  case "$1" in
    SUBSCRIPTION)
      _predeploy_tidy="$(az account show --subscription "$2" --query id -o tsv 2>/dev/null)"
      if [ -n "$_predeploy_tidy" ]; then return 0; fi
      echo "  No subscription '$2' for your sign-in. Yours:" >&2
      az account list --query "[].{Name:name, ID:id}" -o table 2>/dev/null | sed 's/^/    /' >&2
      return 1 ;;
    APP_NAME)
      if printf '%s' "$2" | grep -Eq '^[A-Za-z0-9]([A-Za-z0-9-]{0,58}[A-Za-z0-9])?$'; then return 0; fi
      echo "  2-60 letters, digits and hyphens, not starting or ending with a hyphen." >&2
      return 1 ;;
    NETWORK)
      case "$2" in private|serviceEndpoint|public) return 0 ;; esac
      echo "  Choose private, serviceEndpoint or public." >&2
      return 1 ;;
    TIME_ZONE)
      if [ -f "/usr/share/zoneinfo/$2" ]; then return 0; fi
      echo "  Not a time zone name. Examples: America/Chicago, America/New_York, America/Denver." >&2
      return 1 ;;
  esac
}

# Ask for one setting, offering its current value (or the default), and export the answer.
_predeploy_ask() {
  _predeploy_name="$1" _predeploy_hint="$2"
  eval "_predeploy_value=\"\${$_predeploy_name:-\$_predeploy_default_$_predeploy_name}\""
  while :; do
    printf '%s %s [%s]: ' "$_predeploy_name" "$_predeploy_hint" "$_predeploy_value"
    if ! IFS= read -r _predeploy_answer; then echo; break; fi  # end of input: keep the value
    _predeploy_answer="$(printf '%s' "$_predeploy_answer" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
    [ -z "$_predeploy_answer" ] && _predeploy_answer="$_predeploy_value"
    if _predeploy_check "$_predeploy_name" "$_predeploy_answer"; then
      _predeploy_value="$_predeploy_tidy"
      break
    fi
  done
  export "$_predeploy_name=$_predeploy_value"
}

echo "Deploy settings (press Enter to keep the value in brackets):"
_predeploy_ask SUBSCRIPTION "(name or ID)"
_predeploy_ask APP_NAME "(site: <name>.azurewebsites.net)"
_predeploy_ask NETWORK "(private, serviceEndpoint or public)"
_predeploy_ask TIME_ZONE "(IANA time zone)"

echo
echo "Set in this terminal:"
echo "  SUBSCRIPTION=$SUBSCRIPTION   ($(az account show --subscription "$SUBSCRIPTION" --query name -o tsv 2>/dev/null))"
echo "  APP_NAME=$APP_NAME   ->  https://$APP_NAME.azurewebsites.net"
echo "  NETWORK=$NETWORK"
echo "  TIME_ZONE=$TIME_ZONE"
if [ "$NETWORK" = "public" ]; then
  echo "  (plan: F1, free, unless you also set SKU)"
else
  echo "  (plan: B1, unless you also set SKU; F1 cannot use NETWORK=$NETWORK)"
fi
echo "Next: ./infra/deploy.sh   (or ./infra/deploy.sh --code-only)"

unset -f _predeploy_check _predeploy_ask
unset _predeploy_sourced _predeploy_name _predeploy_hint _predeploy_value _predeploy_answer \
  _predeploy_tidy _predeploy_default_SUBSCRIPTION _predeploy_default_APP_NAME _predeploy_default_NETWORK _predeploy_default_TIME_ZONE
