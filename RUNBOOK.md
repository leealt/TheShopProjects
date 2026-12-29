# Model Events app: runbook

How to run, deploy and look after the Model Events web app. It lists The Shop's "(Model Event)" templates from Wild Apricot, works out the dates of the next classes, and builds the JSON (or an Excel file) needed to create those events.

**The app never creates anything in Wild Apricot.** It only reads model events and shows the JSON bodies; someone still has to create the events.

---

## 1. At a glance

| | |
|---|---|
| Code | `github.com/leealt/TheShopProjects` (branch `main`) |
| Web app | `getWildApricotEventsWeb.py` (Flask, run by gunicorn) |
| Command-line version | `getWildApricotEvents.py` |
| Shared code | `wildApricotCommon.py`, `recurrencePatterns.py` |
| Recurrence patterns | `recurrence_patterns.json` (checked against `recurrence_schema.json`) |
| Azure template and deploy scripts | `infra/main.bicep`, `infra/deploy.sh`, `infra/predeploy.sh` (sets the deploy settings) |
| Azure resource group | `rg-<APP_NAME>` for new deployments (older ones: `theshop-events-rg`), region **West US 2** |
| Azure web app | `theshop-events-<hash>`, at `https://theshop-events-<hash>.azurewebsites.net` (the deploy script prints the exact address) |
| API key, locally | `WA_API_KEY` in `.env` (never committed) |
| API key, on Azure | Key Vault secret `wa-api-key`, in the vault named by `KEY_VAULT_NAME` |

---

## 2. Using the page

1. Open the page. Locally that's `http://127.0.0.1:5000`; on Azure it's the site address, after signing in with Microsoft.
2. Every model event appears as one row, sorted by name and then start time. The "(Model Event)" prefix isn't shown.
3. Each row's **Pattern** comes from a tag on the model event in Wild Apricot:

   | Tag on the model event | Pattern shown | Row starts checked? |
   |---|---|---|
   | `recurrence:<pattern-name>` that matches a pattern | that pattern | Yes |
   | `recurrence:<name>` that matches nothing | **INVALID** (red) | No |
   | `recurrence:manual`, or no recurrence tag | Manual | No, until valid dates are typed |

4. **Recurring Dates** is an editable box for every choice except **None**. A pattern fills it with its next dates, and you can then add, remove or change dates. For **Manual** and **INVALID** it starts empty. Type dates as `MM-DD-YYYY` (or `MM/DD/YYYY`, with single digits allowed), separated by commas, for example `1-15-2027, 2/19/2027`. Mistakes show in red under the box; an extra comma, an impossible date and a repeated date are all caught.
5. **Dates to list** sets how many dates a pattern fills in. Changing it, or picking another pattern, refills the box and replaces any edits. Switching to Manual keeps whatever is in the box.
6. The **Start date** box sets the first day patterns count from. The default is today.
7. Check the rows you want, then use one of these buttons. Both use only the checked rows:
   - **Create Events** opens the JSON bodies in a new tab, with a Copy button.
   - **Download Excel** saves one spreadsheet row per new event, containing every field in the JSON.
8. **Refresh** re-reads Wild Apricot. Otherwise events are cached for 10 minutes.

**What a new event gets from its model event:**
- The name, without "(Model Event)".
- The same start and end times on the new date. The time zone offset follows daylight saving on that date.
- The model's tags, **except** any `recurrence:` tag.
- Fields that Wild Apricot fills in itself (IDs, URLs, counts) are removed.

### Adding a recurrence pattern

Add an entry to `recurrence_patterns.json`, for example:

```json
"first-and-third-thursday": {
  "description": "First and third Thursday of each month",
  "weekdays": ["thursday"],
  "weeks": [1, 3]
}
```

`weekdays` takes 1 to 7 day names, and `weeks` takes 1 to 4 (the "nth" week of the month). Then tag the model event in Wild Apricot `recurrence:first-and-third-thursday`, restart the app and refresh the page.

Current patterns: first-tuesday, first-and-third-thursday, second-saturday, first-weekend, second-thursday, third-thursday, second-tuesday, third-tuesday, third-saturday.

---

## 3. Running it on your own computer

**One-time setup:**
```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
echo 'WA_API_KEY=<your Wild Apricot API key>' > .env
```
The key comes from Wild Apricot → Settings → Authorized applications. `.env` is in `.gitignore`; **never commit it.**

**Start:**
```sh
./start.sh              # http://127.0.0.1:5000
./start.sh --reload     # restarts by itself when you edit a file
PORT=5001 ./start.sh    # another port
```
It listens on this computer only (`127.0.0.1`), because the page shows member data. On a Mac, use `127.0.0.1` and not `localhost`: AirPlay also uses port 5000.

**Command-line version:** `.venv/bin/python getWildApricotEvents.py` (add `--xlsx events.xlsx` or `--out events.json` to save the output).

**Package versions are pinned.** `requirements.txt` lists exact versions, including the packages they depend on, so Azure installs exactly what you tested. To upgrade:
1. See what's newer: `.venv/bin/pip list --outdated`.
2. Change the versions in `requirements.txt`, then run `.venv/bin/pip install -r requirements.txt`.
3. Test locally with `./start.sh`.
4. Deploy with `./infra/deploy.sh --code-only`.

---

## 4. Azure: how it's built

```
Browser ──HTTPS + Microsoft sign-in──▶ Web app (App Service, Linux, Python 3.13)
                                         │  managed identity
                                         ▼
                                   Key Vault (secret: wa-api-key)
```

- **Sign-in:** App Service Authentication with a Microsoft Entra app registration. Only accounts in your directory, including invited guests, can open the page.
- **The API key:**
  - It lives only in Key Vault.
  - The app reads it with its own Azure identity, which holds only the **Key Vault Secrets User** role (read secret values, nothing else) on that one vault.
  - The app setting `KEY_VAULT_URL` tells the code where the vault is.
  - The key is read once per app start.
- **Other hardening:**
  - HTTPS only, TLS 1.2 or later.
  - FTP and password-based publishing are turned off, so code uploads use your Azure sign-in.
- **The network** depends on `NETWORK` (section 5).

### Network modes (`NETWORK=`)

| Mode | How the app reaches Key Vault | Plan | Cost per month (approx.) |
|---|---|---|---|
| `private` (default) | Private endpoint in a virtual network; the vault has **no public access** | B1 or larger | ~$21 (B1 $13, private endpoint $7.30, private DNS $0.50) |
| `serviceEndpoint` | The vault's firewall allows only the app's subnet | B1 or larger | ~$13 |

- The **virtual network** is `10.20.0.0/16`:
  - `snet-app` (`10.20.1.0/26`) is the subnet the web app connects through.
  - `snet-private-endpoints` (`10.20.2.0/27`) exists in `private` mode only. Its firewall rules only let `snet-app` in, on port 443.
- **Routing:** only private (10.x) traffic and Key Vault service-endpoint traffic go through the virtual network. Calls to Wild Apricot go straight to the internet, so the network needs no NAT gateway.
- **Both modes need B1 or larger,** because the free F1 plan can't join a virtual network. The script refuses `SKU=F1`.
- **`public` mode was removed.** It let the vault accept any network, protected only by the app's identity. An app deployed that way earlier needs redeploying in one of these modes (section 7).

---

## 5. Deploying to Azure

### Prerequisites

- The Azure CLI (`brew install azure-cli`), signed in with `az login`.
- **Owner** (or User Access Administrator) on the subscription. The template creates a role assignment.
- Permission to create app registrations in Microsoft Entra, for sign-in. Without it, use `AUTH=0` together with `ALLOWED_IPS` (below).
- `WA_API_KEY` in `.env`, or set in your shell.
- If you have several subscriptions, set `SUBSCRIPTION` (the predeploy script asks for it). With sign-in on (`AUTH=1`), it must belong to the Microsoft Entra directory you're signed in to, because the sign-in app registration is created there. If it doesn't, the script says so and tells you to run `az account set --subscription <id>`.

### Set the deploy settings: `predeploy.sh`

Start each terminal session with:

```sh
source infra/predeploy.sh
```

It asks for each setting and exports it in that terminal, so every later `deploy.sh` run, including `--code-only`, uses the same values:

```
Deploy settings (press Enter to keep the value in brackets):
SUBSCRIPTION (name or ID) [<your current subscription's ID>]:
APP_NAME (site: <name>.azurewebsites.net) [theshop-events-prod]:
RESOURCE_GROUP (existing or new) [rg-theshop-events-prod]:
KEY_VAULT_NAME (or: generated) [kv-theshop-events-prod]:
NETWORK (private or serviceEndpoint) [private]:
TIME_ZONE (IANA time zone) [America/Chicago]:
```

- **Defaults:**
  - `SUBSCRIPTION`: the Azure CLI's current subscription. You can type a subscription's name or ID; it's checked against your sign-in and exported as the ID. If it isn't found, it lists your subscriptions.
  - `RESOURCE_GROUP`: the group the app is already in, so an existing app stays where it is; otherwise `rg-<APP_NAME>`, for example `rg-theshop-events-prod`. Resource groups can't be renamed; see "Move to a new resource group".
  - `KEY_VAULT_NAME`:
    - the vault the resource group already has, so an existing app keeps its vault
    - otherwise `kv-<APP_NAME>` when that fits in 24 characters, for example `kv-theshop-events-prod`

    The prompt checks the name follows the rules and is free across Azure. If it's one of your own deleted vaults, it tells you the purge command. Type `generated` to let the template make a `kv-<hash>` name.
  - `APP_NAME=theshop-events-prod`, `NETWORK=private`, `TIME_ZONE=America/Chicago`. A `NETWORK=public` left in the terminal from an earlier run is dropped.

  Press Enter to keep the value shown, or type a new one.
- **Remembers your choices:** if a variable is already set in the terminal, that value is offered instead, so running it again shows what you chose last time.
- **Checks answers** and asks again until a value is valid: the name must follow the Azure naming rules, the network must be one of the two modes, and the time zone must be one your computer knows.
- **Afterwards** it prints the site address and which plan the deploy will pick.
- **Use `source`** (or `. infra/predeploy.sh`). Run as `./infra/predeploy.sh`, it stops with an error, because a script run normally can't change its terminal's variables.
- **Other settings:** `SKU`, `LOCATION`, `AUTH` and the rest aren't prompted for. Set them yourself if needed (see Settings below).

> **Match what's deployed.** If the values differ from the existing deployment, `deploy.sh` builds a **second** set of resources rather than changing the first (see "Choosing the app name"). To keep updating an existing app, enter its current name and network mode at the prompts.

### First deploy, or after changing the infrastructure

```sh
source infra/predeploy.sh                  # once per terminal session (above)
./infra/deploy.sh
```

Or set the values for a single run:

```sh
./infra/deploy.sh                          # private mode, B1
NETWORK=serviceEndpoint ./infra/deploy.sh  # cheaper, still network-restricted
```

The script:
1. Creates the resource group, in `westus2` unless you set `LOCATION`.
2. Creates or reuses the sign-in app registration, and gives it a new client secret.
3. Deploys `infra/main.bicep`. The API key is passed through a temporary private file, never on the command line, and is stored in Key Vault.
4. Zips **only** the app's 6 files (`*.py`, the two JSON files, `requirements.txt`) and uploads them. `.env`, `.venv` and spreadsheets are never uploaded. The server installs `requirements.txt` itself, which takes a few minutes.

### Code changes only

```sh
source infra/predeploy.sh     # if this terminal doesn't have the settings yet
./infra/deploy.sh --code-only
```

Without the right `APP_NAME`, the code goes to the wrong app, or the upload fails.

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `SUBSCRIPTION` | the Azure CLI's current one (`az account show`) | Subscription to deploy to, by name or ID |
| `RESOURCE_GROUP` | the group the app is already in, else `rg-<APP_NAME>` (`theshop-events-rg` when `APP_NAME` isn't set either) | Resource group: 1–90 letters, digits, `_ - . ( )`, not ending with `.` |
| `LOCATION` | `westus2` | Region for a new resource group (see 8.1) |
| `APP_NAME` | `theshop-events-<hash>` | Site name, `<name>.azurewebsites.net` (see "Choosing the app name") |
| `NETWORK` | `private` | `private` or `serviceEndpoint` |
| `SKU` | `B1` | Plan size: B1, B2, S1, P0v3 |
| `TIME_ZONE` | `America/Chicago` | Time zone for "today" |
| `KEY_VAULT_NAME` | the resource group's existing vault, else `kv-<APP_NAME>` if it fits, else generated `kv-<hash>` | Key Vault name: 3–24 letters, digits and hyphens, unique across Azure (see "Rename the Key Vault") |
| `AUTH` | `1` | `1` = require Microsoft sign-in, `0` = none |
| `ALLOWED_IPS` | empty (any) | Comma-separated IP addresses or ranges allowed to open the site |
| `WA_API_KEY` | read from `.env` | Wild Apricot API key |

Example: `NETWORK=serviceEndpoint TIME_ZONE=America/Chicago ./infra/deploy.sh`

The defaults in this table are `deploy.sh`'s own. `predeploy.sh` offers a different starting value for `APP_NAME` (`theshop-events-prod`), and whatever it exports takes precedence.

### Choosing the app name

Set `APP_NAME` to pick the site's address instead of the generated `theshop-events-<hash>`:

```sh
APP_NAME=shop-events ./infra/deploy.sh      # https://shop-events.azurewebsites.net
```

**Rules for the name:**
- 2 to 60 characters: letters, digits and hyphens, not starting or ending with a hyphen.
- It must be unique across all of Azure, because it becomes the web address. To check whether one is free (look for `"nameAvailable": true`):
  ```sh
  az rest --method post \
    --url "https://management.azure.com/subscriptions/${SUBSCRIPTION:?run: source infra/predeploy.sh}/providers/Microsoft.Web/checknameavailability?api-version=2022-03-01" \
    --body '{"name":"shop-events","type":"Microsoft.Web/sites"}'
  ```

**Use the same name on every run, including `--code-only`.** Without `APP_NAME`, the script falls back to the generated name, so a code upload would go to the wrong app, or fail because that app doesn't exist. Set it once per terminal session:

```sh
export APP_NAME=shop-events
./infra/deploy.sh
./infra/deploy.sh --code-only
```

**Changing the name of an existing deployment creates a second copy; it doesn't rename the first.** Everything is named after `APP_NAME`: the web app, plan, network, firewall rules, sign-in app registration and Key Vault. A new name builds a complete second set, and the old one keeps running and costing money. To switch cleanly, start over (section 7), then run `APP_NAME=<new name> ./infra/deploy.sh`. Afterwards, delete the old app registration under **Entra ID → App registrations**.

You can also keep the generated name and add a friendlier address later with a custom domain.

### Check it worked

1. Open the site address and sign in. The page should list the model events.
2. If it shows an error, see section 8.

---

## 6. Routine tasks

> **Before running the commands in sections 6–8,** run `source infra/predeploy.sh` in the same terminal. The commands use the `$SUBSCRIPTION`, `$RESOURCE_GROUP` and `$APP_NAME` it sets, written as `"${SUBSCRIPTION:?run: source infra/predeploy.sh}"`. That form makes the shell **refuse to run the command** when the variable isn't set. (A plain `--subscription ""` would quietly fall back to the Azure CLI's current subscription, which might be the wrong one.)

### Change the Wild Apricot API key

1. Put the new key in `.env`.
2. Run `./infra/deploy.sh`, the full run, which writes the new key to Key Vault.
3. Restart the app so it reads the new key:
   ```sh
   az webapp restart --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -g "${RESOURCE_GROUP:?run: source infra/predeploy.sh}" -n "${APP_NAME:?run: source infra/predeploy.sh}"
   ```

In `private` mode you can't open the vault from your laptop; that's intended. Change the key through the deploy script.

### Let someone sign in

- **Someone in your organization's directory** can already sign in.
- **Someone outside it** (Gmail, Outlook.com, another organization): invite them as a guest.
  - Portal: **Microsoft Entra ID → Users → New user → Invite external user.**
  - Command line:
    ```sh
    az rest --method post --url https://graph.microsoft.com/v1.0/invitations \
      --body '{"invitedUserEmailAddress":"person@example.com","inviteRedirectUrl":"https://<app name>.azurewebsites.net","sendInvitationMessage":true}'
    ```
  - They accept the invitation email, then sign in with their own account. People without a Microsoft account get a one-time code by email.

### Only allow specific people (optional)

1. Go to **Entra ID → Enterprise applications → `<app name>` → Properties**, set **Assignment required?** to **Yes** and save.
2. Under **Users and groups → Add user/group**, add each person, yourself included.

### Remove someone

Delete the guest under **Entra ID → Users**, or remove them from the app's **Users and groups**.

### Rename the Key Vault

Vault names can't be changed. A new `KEY_VAULT_NAME` makes the deploy create a **new** vault, store the key in it and point the app at it. The old vault stays until you remove it.

1. Deploy with the new name. The deploy prints a note naming the old vault.
   ```sh
   source infra/predeploy.sh     # type the new name at the KEY_VAULT_NAME prompt
   ./infra/deploy.sh             # the full run, not --code-only
   ```
2. Open the site and check it loads events. The app restarts by itself when its settings change, and then reads from the new vault.
3. Delete the old vault, then purge it so its name is freed now instead of in 7 days:
   ```sh
   az keyvault delete --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -n <old vault name>
   az keyvault purge  --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -n <old vault name>
   ```

### The sign-in secret expires yearly

The client secret lasts 1 year. Run `./infra/deploy.sh` (the full run) before then; it creates a new one.

### View the app's logs

```sh
az webapp log tail --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -g "${RESOURCE_GROUP:?run: source infra/predeploy.sh}" -n "${APP_NAME:?run: source infra/predeploy.sh}"

# status 4 = upload succeeded, 3 = failed
az webapp log deployment list --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -g "${RESOURCE_GROUP:?run: source infra/predeploy.sh}" -n "${APP_NAME:?run: source infra/predeploy.sh}"
```

- **The page shows only a short message when something fails,** such as "Could not reach Wild Apricot or the API key. The details are in the app's log." The full error is in the app's log, which `az webapp log tail` streams live.
- **The log is kept for 3 days or 35 MB.** It's in the app's `LogFiles` folder, which you can browse in the portal under **Advanced Tools (Kudu) → Log stream**.
- **Code uploads that time out:** a 504 during `deploy.sh --code-only` usually means your terminal stopped waiting, not that the upload failed. Check `az webapp log deployment list`; status 4 means it worked.

---

## 7. Changing network mode or tearing down

The template only adds or updates resources; it doesn't remove ones a mode no longer uses. Switching modes on an existing deployment can fail; for example, a private endpoint still sits in the subnet that `serviceEndpoint` mode wants to remove. Start over instead. This also applies to an app deployed earlier in the removed `public` mode, which is on the F1 plan with no virtual network:

```sh
az group delete --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -n "${RESOURCE_GROUP:?run: source infra/predeploy.sh}" --yes

# find the vault's name (kv-...)
az keyvault list-deleted --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -o table

# a deleted vault keeps its name for 7 days
az keyvault purge --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -n <vault name>

source infra/predeploy.sh                  # pick the new NETWORK (and APP_NAME, if changing it)
./infra/deploy.sh
```

To remove everything for good, run the first three commands. Optionally also delete the app registration named after the app (`$APP_NAME`) under **Entra ID → App registrations**.

Check the subscription first: `az account show --subscription "$SUBSCRIPTION" --query name -o tsv` prints the name of the one you're about to delete from.

### Move to a new resource group

Resource groups can't be renamed. The deploy scripts keep an existing app in the group it's already in, so moving it to `rg-<APP_NAME>` means starting over in the new group. The app stores nothing besides the API key, and the deploy re-adds that, so you lose nothing.

```sh
source infra/predeploy.sh     # check the settings show the CURRENT group, and note the vault name

# 1. Remove the old group and free the vault's name
az group delete --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -n "${RESOURCE_GROUP:?run: source infra/predeploy.sh}" --yes
az keyvault purge --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -n "${KEY_VAULT_NAME:?run: source infra/predeploy.sh}"

# 2. Forget the old group, then pick the new one (the prompt now offers rg-<APP_NAME>)
unset RESOURCE_GROUP
source infra/predeploy.sh
./infra/deploy.sh
```

- The site is down from the delete until the new deploy finishes, usually 5–10 minutes.
- The app keeps its address, because the web app's name is freed once the old group is deleted.
- The sign-in app registration is reused, so people don't need to be invited again.
- `az resource move` isn't recommended here. Moving drops the vault's role assignment, and in `private` mode the network pieces have their own move restrictions.

---

## 8. Troubleshooting

### 8.1 "Operation cannot be completed without additional quota … Current Limit (B1/F1 App Service instances): 0"

The subscription has no App Service quota in that region. It's not a permissions problem, despite the word "Unauthorized".

When this was first set up, East US, East US 2, Central US, North Central US, South Central US and West US all had a limit of 0. **West US 2 and West US 3 allowed both F1 and B1**, which is why the default is `westus2`.

To check a region without creating anything:
```sh
az deployment group validate --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -g "${RESOURCE_GROUP:?run: source infra/predeploy.sh}" \
  -f infra/main.bicep -p appName=quota-probe-1 location=<region> skuName=B1 waApiKey=dummy
```

To get quota elsewhere: in the Azure portal, open **Quotas**, set the provider to **App Service**, and create a **New Quota Request**.

### 8.2 "Resource group … already exists in <region>, not <region>"

A resource group can't change region. Delete it (it must be empty, or you lose what's in it) or run with `LOCATION=<its region>`.

### 8.3 Code upload fails with "HTTP_503 … Kudu Status: 503"

The deployment service was restarting, usually right after the infrastructure deploy changed the plan or joined the network. The infrastructure is fine.

Wait a minute, then run `./infra/deploy.sh --code-only`. Confirm with the `az webapp log deployment list …` command in section 6: the newest entry should have status 4.

### 8.4 The page says "Could not load events: WA_API_KEY is not set in .env"

That message comes from **old code**, from before Key Vault was added. The last code upload didn't succeed (often 8.3). Run `./infra/deploy.sh --code-only`.

### 8.5 The page says "Could not reach Wild Apricot or the API key. The details are in the app's log."

The page shows only that sentence, so error details aren't shown to everyone who signs in. Read the log, for example with `az webapp log tail …` (section 6), then reload the page and look for the most recent error.

| The log says | Likely cause | Fix |
|---|---|---|
| "Could not read secret 'wa-api-key' …" with Forbidden / 403 | The role assignment hasn't taken effect yet, or is missing | Wait 5 minutes and restart the app. If it persists, run the full deploy again. |
| "Could not read secret …" with a name or connection error | The app can't reach the vault over the network | Check the mode's networking: in `private`, the app needs VNet integration, the private endpoint and the private DNS zone link; in `serviceEndpoint`, the vault rule needs the `snet-app` service endpoint. Re-running the full deploy usually fixes drift. |
| "…not installed" | The server didn't install `requirements.txt` | Run `./infra/deploy.sh --code-only` again and check the deployment log. |
| 401 or 403 from `wildapricot.org` | The Wild Apricot API key is wrong, expired or revoked | Put a working key in `.env` and run the full deploy, then restart the app (section 6). |

### 8.5a Create Events or Download Excel says the selection isn't allowed

These are the app's own limits, so one request can't trigger thousands of Wild Apricot calls:
- at most **50 events**, **10 dates per event** and **100 new events** per request (the "Dates to list" box also stops at 10)
- requests over 128 KB get a "413 Request Entity Too Large" error

Select fewer rows or dates and try again.

"Requests must come from this app's own pages" (403) means the request came from another website, or the browser sent no origin. Open the app's page and use its buttons.

### 8.6 Deploy fails creating the Key Vault: "already exists in deleted state"

A vault with that name was deleted less than 7 days ago. Purge it, then deploy again:
```sh
az keyvault purge --subscription "${SUBSCRIPTION:?run: source infra/predeploy.sh}" -n <vault name>
```

### 8.7 "F1 has no VNet integration …" or "NETWORK=public is no longer offered"

Both network modes need VNet integration, which F1 doesn't have. Use `SKU=B1` (the default) or larger, and `NETWORK=private` or `serviceEndpoint`. If `NETWORK=public` or `SKU=F1` is still set in your terminal, `unset NETWORK SKU` or run `source infra/predeploy.sh` again.

### 8.8 Sign-in errors

- **"AADSTS50105: … not assigned to a role"**: Assignment required is on and the person isn't added (section 6).
- **"AADSTS50020: … does not exist in tenant"**: the person isn't in your directory. Invite them as a guest.
- **"AADSTS7000215: invalid client secret"**: the secret expired or was replaced. Run the full deploy.

### 8.9 A row shows INVALID

The model event's `recurrence:` tag doesn't match any pattern name in `recurrence_patterns.json`. Fix the tag in Wild Apricot, or add the pattern (section 2), then click **Refresh**.

---

## 9. Security notes

- **The API key:**
  - Never commit `.env`. Before each commit, check the changes don't contain the key, for example `git diff | grep -cF "$KEY"` should print `0`.
  - On Azure, the key exists only in Key Vault. It isn't an app setting, so it doesn't show in the portal's configuration page.
- **Exposure:**
  - Keep sign-in on (`AUTH=1`), because the page shows Wild Apricot data.
  - Locally, keep the app on `127.0.0.1`.
- **What's still an app setting:** the sign-in client secret, `MICROSOFT_PROVIDER_AUTHENTICATION_SECRET`. It's encrypted at rest. Moving it into Key Vault too would need extra network routing.
- **Wild Apricot itself:** the app only reads from it. Creating the events from the generated JSON is a separate, deliberate step. Use a **read-only** Wild Apricot key if your account offers one, so a leaked key can't change your data.
- **Who can sign in:** everyone in your Microsoft Entra directory, including every guest. Turn on **Assignment required** to limit it to the people you list (section 6).

### Protections built into the app

| Protection | What it stops |
|---|---|
| Excel cells that start with `=`, `+`, `-`, `@`, a tab or a line break are stored as **text**, never formulas | Event text that turns into a formula when someone opens the download (formula injection) |
| Limits per request: 50 events, 10 dates each, 100 new events, 128 KB | One request triggering an unbounded number of Wild Apricot calls or a huge file |
| `Content-Security-Policy` with a fresh nonce per page; `X-Frame-Options: DENY`; `nosniff`; `Referrer-Policy`; HSTS on Azure; `Cache-Control: no-store` | Injected scripts, other sites embedding the page, browsers guessing content types, and member data left in browser caches |
| Form posts must come from the app's own pages (`Origin` or `Referer` check) | Another website making a signed-in browser trigger Create Events or Download Excel (CSRF) |
| Exact versions in `requirements.txt`, including dependencies | A new or compromised package release going live without being tested |
| The page shows a short message; details go to the app's log | Internal details (vault address, API errors) shown to everyone who signs in |
