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
    RESOURCE_GROUP)
      if printf '%s' "$2" | grep -Eq '^[A-Za-z0-9_.()-]{1,90}$' && [ "${2%.}" = "$2" ]; then return 0; fi
      echo "  1-90 letters, digits, _ - . ( ), not ending with '.'." >&2
      return 1 ;;
    KEY_VAULT_NAME)
      if [ "$2" = "generated" ]; then _predeploy_tidy=""; return 0; fi
      if ! printf '%s' "$2" | grep -Eq '^[A-Za-z][A-Za-z0-9-]{1,22}[A-Za-z0-9]$' \
          || printf '%s' "$2" | grep -q -- '--'; then
        echo "  3-24 letters, digits and hyphens, starting with a letter, ending with a letter or" >&2
        echo "  digit, no '--'. Or type: generated" >&2
        return 1
      fi
      [ "$2" = "$_predeploy_existing_vault" ] && return 0  # the vault this app already has
      _predeploy_free="$(az rest --method post \
        --url "https://management.azure.com/subscriptions/$SUBSCRIPTION/providers/Microsoft.KeyVault/checkNameAvailability?api-version=2023-07-01" \
        --body "{\"name\":\"$2\",\"type\":\"Microsoft.KeyVault/vaults\"}" \
        --query "[nameAvailable, message]" -o tsv 2>/dev/null)"
      if [ "$(printf '%s\n' "$_predeploy_free" | head -n 1)" = "true" ]; then
        if [ -n "$_predeploy_existing_vault" ]; then
          echo "  Note: this creates a new vault; $_predeploy_existing_vault stays until you delete it." >&2
        fi
        return 0
      fi
      echo "  Can't use '$2': $(printf '%s\n' "$_predeploy_free" | sed -n 2p)" >&2
      if az keyvault show-deleted --subscription "$SUBSCRIPTION" --name "$2" >/dev/null 2>&1; then
        echo "  It's one of your deleted vaults: az keyvault purge --subscription \"\$SUBSCRIPTION\" -n $2" >&2
      fi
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
_predeploy_previous_app="${APP_NAME:-}"
_predeploy_ask APP_NAME "(site: <name>.azurewebsites.net)"
# The resource group and vault defaults come from the app name. Values left in this terminal
# by an earlier run belong to the app chosen then, so set them aside if the app changed.
if [ -n "$_predeploy_previous_app" ] && [ "$_predeploy_previous_app" != "$APP_NAME" ]; then
  unset RESOURCE_GROUP KEY_VAULT_NAME
fi
# The resource group: the one the app is already in (groups can't be renamed), else rg-<app name>.
_predeploy_default_RESOURCE_GROUP="$(az webapp list --subscription "$SUBSCRIPTION" \
  --query "[?name=='$APP_NAME'].resourceGroup | [0]" -o tsv 2>/dev/null)"
[ -n "$_predeploy_default_RESOURCE_GROUP" ] || _predeploy_default_RESOURCE_GROUP="rg-$APP_NAME"
_predeploy_ask RESOURCE_GROUP "(existing or new)"
# The vault: keep the one the resource group already has; otherwise kv-<app name> if it fits.
_predeploy_existing_vault="$(az keyvault list --subscription "$SUBSCRIPTION" \
  --resource-group "$RESOURCE_GROUP" --query '[0].name' -o tsv 2>/dev/null)"
if [ -n "$_predeploy_existing_vault" ]; then
  _predeploy_default_KEY_VAULT_NAME="$_predeploy_existing_vault"
elif printf '%s' "kv-$APP_NAME" | grep -Eq '^[A-Za-z][A-Za-z0-9-]{1,22}[A-Za-z0-9]$' \
    && ! printf '%s' "kv-$APP_NAME" | grep -q -- '--'; then
  # Offered even if the name is taken; accepting it runs the full check, which explains
  # what to do (for one of your own deleted vaults, the purge command).
  _predeploy_default_KEY_VAULT_NAME="kv-$APP_NAME"
else
  _predeploy_default_KEY_VAULT_NAME="generated"
fi
_predeploy_ask KEY_VAULT_NAME "(or: generated)"
_predeploy_ask NETWORK "(private, serviceEndpoint or public)"
_predeploy_ask TIME_ZONE "(IANA time zone)"

echo
echo "Set in this terminal:"
echo "  SUBSCRIPTION=$SUBSCRIPTION   ($(az account show --subscription "$SUBSCRIPTION" --query name -o tsv 2>/dev/null))"
echo "  APP_NAME=$APP_NAME   ->  https://$APP_NAME.azurewebsites.net"
echo "  RESOURCE_GROUP=$RESOURCE_GROUP"
echo "  KEY_VAULT_NAME=${KEY_VAULT_NAME:-(generated by the template)}"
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
  _predeploy_tidy _predeploy_free _predeploy_previous_app _predeploy_existing_vault _predeploy_default_KEY_VAULT_NAME _predeploy_default_RESOURCE_GROUP \
  _predeploy_default_SUBSCRIPTION _predeploy_default_APP_NAME _predeploy_default_NETWORK _predeploy_default_TIME_ZONE
