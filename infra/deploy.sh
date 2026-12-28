#!/usr/bin/env bash
# Deploy the Model Events web app to Azure App Service.
#
#   az login                       # once
#   ./infra/deploy.sh              # create or update everything, then upload the code
#   ./infra/deploy.sh --code-only  # just upload the code again
#
# Settings (environment variables, all optional):
#   SUBSCRIPTION    Azure subscription name or ID to deploy to (default: az's current one)
#   RESOURCE_GROUP  resource group to use or create
#                   (default: the group the app is already in, else rg-<APP_NAME>;
#                   theshop-events-rg when APP_NAME isn't set either)
#   LOCATION        Azure region for a new resource group   (default: westus2)
#   APP_NAME        web app name, <name>.azurewebsites.net  (default: theshop-events-<hash>)
#   NETWORK         how the app reaches Key Vault (default: private):
#                     private          private endpoint in the VNet; vault has no public access
#                     serviceEndpoint  vault firewall allows only the app's subnet
#                     public           no VNet; only the app's identity can read the secret
#   SKU             App Service plan size: F1, B1, B2, S1, P0v3
#                   (default: F1 with NETWORK=public, else B1; F1 works only with public)
#   TIME_ZONE       IANA time zone for "today"              (default: America/Chicago)
#   KEY_VAULT_NAME  Key Vault name, unique across Azure, 3-24 characters
#                   (default: the vault already in the resource group, else kv-<APP_NAME>
#                   when that fits, else a generated kv-<hash>)
#   AUTH            1 = require Microsoft Entra sign-in, 0 = no sign-in  (default: 1)
#   ALLOWED_IPS     comma-separated IPs/CIDRs allowed in; empty = any    (default: empty)
#   WA_API_KEY      Wild Apricot API key, stored in Key Vault (default: read from .env)
set -euo pipefail

cd "$(dirname "$0")/.."

RESOURCE_GROUP="${RESOURCE_GROUP:-}"
if [[ -n "${APP_NAME:-}" && ! "$APP_NAME" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,58}[A-Za-z0-9])?$ ]]; then
  echo "APP_NAME '$APP_NAME' isn't valid: 2-60 letters, digits and hyphens, not starting or ending with a hyphen." >&2
  exit 1
fi
# Resource group naming rules: 1-90 letters, digits, _ - . ( ), not ending with "."
if [[ -n "$RESOURCE_GROUP" ]] && { [[ ! "$RESOURCE_GROUP" =~ ^[A-Za-z0-9_.()-]{1,90}$ ]] || [[ "$RESOURCE_GROUP" == *. ]]; }; then
  echo "RESOURCE_GROUP '$RESOURCE_GROUP' isn't valid: 1-90 letters, digits, _ - . ( ), not ending with '.'." >&2
  exit 1
fi
LOCATION="${LOCATION:-westus2}"
NETWORK="${NETWORK:-private}"
case "$NETWORK" in
  private|serviceEndpoint|public) ;;
  *) echo "NETWORK must be private, serviceEndpoint or public (got '$NETWORK')." >&2; exit 1 ;;
esac
if [[ "$NETWORK" == "public" ]]; then SKU="${SKU:-F1}"; else SKU="${SKU:-B1}"; fi
if [[ "$SKU" == "F1" && "$NETWORK" != "public" ]]; then
  echo "F1 has no VNet integration, so it cannot use NETWORK=$NETWORK. Use NETWORK=public or SKU=B1." >&2
  exit 1
fi
TIME_ZONE="${TIME_ZONE:-America/Chicago}"
KEY_VAULT_NAME="${KEY_VAULT_NAME:-}"

# Key Vault naming rules: 3-24 letters, digits and hyphens; starts with a letter; ends with
# a letter or digit; no "--".
valid_vault_name() {
  [[ "$1" =~ ^[A-Za-z][A-Za-z0-9-]{1,22}[A-Za-z0-9]$ && "$1" != *--* ]]
}
if [[ -n "$KEY_VAULT_NAME" ]] && ! valid_vault_name "$KEY_VAULT_NAME"; then
  echo "KEY_VAULT_NAME '$KEY_VAULT_NAME' isn't a valid vault name: 3-24 letters, digits and" >&2
  echo "hyphens, starting with a letter, ending with a letter or digit, no '--'." >&2
  exit 1
fi
AUTH="${AUTH:-1}"
ALLOWED_IPS="${ALLOWED_IPS:-}"
CODE_ONLY=0
[[ "${1:-}" == "--code-only" ]] && CODE_ONLY=1

command -v az >/dev/null || { echo "Install the Azure CLI first: brew install azure-cli" >&2; exit 1; }
command -v zip >/dev/null || { echo "The zip command is needed." >&2; exit 1; }
CURRENT_TENANT="$(az account show --query tenantId -o tsv 2>/dev/null)" \
  || { echo "Sign in first: az login" >&2; exit 1; }
# The subscription: SUBSCRIPTION (a name or an ID), else the Azure CLI's current one.
if [[ -n "${SUBSCRIPTION:-}" ]]; then
  SUB_INFO="$(az account show --subscription "$SUBSCRIPTION" --query "[id, tenantId, name]" -o tsv 2>/dev/null)" \
    || { echo "Subscription '$SUBSCRIPTION' not found. List yours with: az account list -o table" >&2; exit 1; }
else
  SUB_INFO="$(az account show --query "[id, tenantId, name]" -o tsv)"
fi
{ read -r SUBSCRIPTION_ID; read -r SUBSCRIPTION_TENANT; read -r SUBSCRIPTION_NAME; } <<<"$SUB_INFO"
echo "Subscription: $SUBSCRIPTION_NAME ($SUBSCRIPTION_ID)"
# Sign-in app registrations are made in the Azure CLI's current directory, which must be
# the one the subscription belongs to.
if [[ "${AUTH:-1}" == "1" && "$SUBSCRIPTION_TENANT" != "$CURRENT_TENANT" ]]; then
  echo "Subscription '$SUBSCRIPTION_NAME' is in another Microsoft Entra directory than the" >&2
  echo "one you're using now. Switch first: az account set --subscription $SUBSCRIPTION_ID" >&2
  exit 1
fi

# The resource group. Groups can't be renamed, so an app that already exists stays in its
# group; a new app gets rg-<APP_NAME>. (Without APP_NAME, keep the original group name,
# which the generated app name below is based on.)
if [[ -z "$RESOURCE_GROUP" ]]; then
  if [[ -n "${APP_NAME:-}" ]]; then
    EXISTING_APP_GROUP="$(az webapp list --subscription "$SUBSCRIPTION_ID" \
      --query "[?name=='$APP_NAME'].resourceGroup | [0]" -o tsv 2>/dev/null || true)"
    RESOURCE_GROUP="${EXISTING_APP_GROUP:-rg-$APP_NAME}"
  else
    RESOURCE_GROUP="theshop-events-rg"
  fi
fi

# A stable default name, unique to this subscription and resource group.
if [[ -z "${APP_NAME:-}" ]]; then
  APP_NAME="theshop-events-$(printf '%s' "$SUBSCRIPTION_ID/$RESOURCE_GROUP" | shasum | cut -c1-8)"
fi
HOST="$APP_NAME.azurewebsites.net"
[[ $CODE_ONLY -eq 1 ]] && echo "App: $APP_NAME in resource group $RESOURCE_GROUP"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if [[ $CODE_ONLY -eq 0 ]]; then
  # The API key: from the environment, else from .env (never printed).
  if [[ -z "${WA_API_KEY:-}" && -f .env ]]; then
    WA_API_KEY="$(sed -n 's/^[[:space:]]*WA_API_KEY[[:space:]]*=[[:space:]]*//p' .env | tail -n 1 \
      | sed -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/")"
  fi
  [[ -n "${WA_API_KEY:-}" ]] || { echo "Set WA_API_KEY or put it in .env." >&2; exit 1; }

  echo "Resource group: $RESOURCE_GROUP ($LOCATION)"
  EXISTING_LOCATION="$(az group show --subscription "$SUBSCRIPTION_ID" --name "$RESOURCE_GROUP" --query location -o tsv 2>/dev/null || true)"
  if [[ -n "$EXISTING_LOCATION" && "$EXISTING_LOCATION" != "$LOCATION" ]]; then
    echo "Resource group $RESOURCE_GROUP already exists in $EXISTING_LOCATION, not $LOCATION." >&2
    echo "Delete it (az group delete --subscription $SUBSCRIPTION_ID -n $RESOURCE_GROUP) or run with LOCATION=$EXISTING_LOCATION." >&2
    exit 1
  fi
  az group create --subscription "$SUBSCRIPTION_ID" --name "$RESOURCE_GROUP" --location "$LOCATION" --output none

  # The Key Vault's name. An existing vault is kept unless KEY_VAULT_NAME names another one,
  # because a new name creates a new vault rather than renaming the old.
  EXISTING_VAULT="$(az keyvault list --subscription "$SUBSCRIPTION_ID" --resource-group "$RESOURCE_GROUP" \
    --query '[0].name' -o tsv 2>/dev/null || true)"
  if [[ -z "$KEY_VAULT_NAME" ]]; then
    if [[ -n "$EXISTING_VAULT" ]]; then
      KEY_VAULT_NAME="$EXISTING_VAULT"
    elif valid_vault_name "kv-$APP_NAME"; then
      KEY_VAULT_NAME="kv-$APP_NAME"
    fi  # else leave it blank: the template generates kv-<hash>
  fi
  if [[ -n "$KEY_VAULT_NAME" && "$KEY_VAULT_NAME" != "$EXISTING_VAULT" ]]; then
    # A new vault: the name must be free across Azure (a deleted vault holds it for 7 days).
    NAME_CHECK="$(az rest --method post \
      --url "https://management.azure.com/subscriptions/$SUBSCRIPTION_ID/providers/Microsoft.KeyVault/checkNameAvailability?api-version=2023-07-01" \
      --body "{\"name\":\"$KEY_VAULT_NAME\",\"type\":\"Microsoft.KeyVault/vaults\"}" \
      --query "[nameAvailable, message]" -o tsv 2>/dev/null || true)"
    if [[ "$(head -n 1 <<<"$NAME_CHECK")" != "true" ]]; then
      echo "Key Vault name '$KEY_VAULT_NAME' can't be used: $(sed -n 2p <<<"$NAME_CHECK")" >&2
      if az keyvault show-deleted --subscription "$SUBSCRIPTION_ID" --name "$KEY_VAULT_NAME" >/dev/null 2>&1; then
        echo "It's one of your deleted vaults. Free it with:" >&2
        echo "  az keyvault purge --subscription $SUBSCRIPTION_ID -n $KEY_VAULT_NAME" >&2
      else
        echo "Pick another with KEY_VAULT_NAME=<name>." >&2
      fi
      exit 1
    fi
    if [[ -n "$EXISTING_VAULT" ]]; then
      echo "Note: creating Key Vault $KEY_VAULT_NAME; the existing vault $EXISTING_VAULT is left as it is." >&2
      echo "Once the app works, delete and purge it (RUNBOOK.md: \"Rename the Key Vault\")." >&2
    fi
  fi
  echo "Key Vault: ${KEY_VAULT_NAME:-generated name}"

  AUTH_CLIENT_ID=""
  AUTH_CLIENT_SECRET=""
  if [[ "$AUTH" == "1" ]]; then
    # An app registration in your tenant for sign-in; reused on later runs.
    REDIRECT="https://$HOST/.auth/login/aad/callback"
    AUTH_CLIENT_ID="$(az ad app list --display-name "$APP_NAME" --query '[0].appId' -o tsv)"
    if [[ -z "$AUTH_CLIENT_ID" ]]; then
      echo "Creating app registration $APP_NAME for sign-in"
      AUTH_CLIENT_ID="$(az ad app create --display-name "$APP_NAME" \
        --sign-in-audience AzureADMyOrg \
        --web-redirect-uris "$REDIRECT" \
        --enable-id-token-issuance true \
        --query appId -o tsv)"
    else
      echo "Using app registration $APP_NAME ($AUTH_CLIENT_ID)"
      az ad app update --id "$AUTH_CLIENT_ID" --web-redirect-uris "$REDIRECT" --enable-id-token-issuance true
    fi
    # A fresh secret each run; this replaces the registration's older secrets.
    AUTH_CLIENT_SECRET="$(az ad app credential reset --id "$AUTH_CLIENT_ID" \
      --display-name "app-service-auth" --years 1 --query password -o tsv 2>/dev/null)"
  fi

  # Secrets go through a private parameters file, not the command line.
  PARAMS="$WORK/params.json"
  ( umask 077
    WA_API_KEY="$WA_API_KEY" AUTH_CLIENT_SECRET="$AUTH_CLIENT_SECRET" \
    APP_NAME="$APP_NAME" SKU="$SKU" NETWORK="$NETWORK" TIME_ZONE="$TIME_ZONE" \
    KEY_VAULT_NAME="$KEY_VAULT_NAME" \
    AUTH_CLIENT_ID="$AUTH_CLIENT_ID" ALLOWED_IPS="$ALLOWED_IPS" \
    python3 - "$PARAMS" <<'PY'
import json, os, sys
e = os.environ
ips = [ip.strip() for ip in e["ALLOWED_IPS"].split(",") if ip.strip()]
values = {
    "appName": e["APP_NAME"],
    "skuName": e["SKU"],
    "networkMode": e["NETWORK"],
    "timeZone": e["TIME_ZONE"],
    "keyVaultName": e["KEY_VAULT_NAME"],
    "waApiKey": e["WA_API_KEY"],
    "authClientId": e["AUTH_CLIENT_ID"],
    "authClientSecret": e["AUTH_CLIENT_SECRET"],
    "allowedIpRanges": ips,
}
with open(sys.argv[1], "w") as f:
    json.dump({
        "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
        "contentVersion": "1.0.0.0",
        "parameters": {k: {"value": v} for k, v in values.items()},
    }, f)
PY
  )

  echo "Deploying infrastructure for $APP_NAME ($SKU, Key Vault network: $NETWORK)"
  az deployment group create \
    --subscription "$SUBSCRIPTION_ID" \
    --resource-group "$RESOURCE_GROUP" \
    --name "model-events" \
    --template-file infra/main.bicep \
    --parameters "@$PARAMS" \
    --output none
  rm -f "$PARAMS"
fi

# Only the files the app needs: never .env, .venv, or downloaded spreadsheets.
echo "Packaging code"
zip -q "$WORK/app.zip" \
  getWildApricotEventsWeb.py wildApricotCommon.py recurrencePatterns.py \
  recurrence_patterns.json recurrence_schema.json requirements.txt

echo "Uploading code (the server installs requirements.txt; this takes a few minutes)"
az webapp deploy \
  --subscription "$SUBSCRIPTION_ID" \
  --resource-group "$RESOURCE_GROUP" \
  --name "$APP_NAME" \
  --src-path "$WORK/app.zip" \
  --type zip \
  --output none

echo "Done: https://$HOST"
