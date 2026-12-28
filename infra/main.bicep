// Azure App Service (Linux, Python) for the Model Events web app.
//
// Deploy with infra/deploy.sh, which creates the resource group, runs this template,
// and uploads the code. To run the template by hand:
//   az deployment group create -g <group> -f infra/main.bicep \
//     -p appName=<globally-unique-name> waApiKey=<key>

@description('Name of the web app. It becomes <appName>.azurewebsites.net, so it must be unique across Azure.')
@minLength(2)
@maxLength(60)
param appName string

@description('Azure region for every resource. Defaults to the resource group\'s region.')
param location string = resourceGroup().location

@description('App Service plan size. B1 is the cheapest tier that stays always on; F1 is free but sleeps and has daily CPU limits.')
@allowed([
  'F1'
  'B1'
  'B2'
  'S1'
  'P0v3'
])
param skuName string = 'B1'

@description('Python version on the App Service Linux image.')
@allowed([
  '3.11'
  '3.12'
  '3.13'
])
param pythonVersion string = '3.13'

@description('Time zone the app runs in, so "today" (the default start date) matches yours. An IANA name such as America/Chicago.')
param timeZone string = 'America/Chicago'

@description('Wild Apricot API key. Stored as an app setting (encrypted at rest) and read by the app as WA_API_KEY.')
@secure()
param waApiKey string

@description('Client (application) ID of a Microsoft Entra app registration. When set, everyone must sign in with a Microsoft account from your tenant before seeing the page. Leave blank to skip sign-in (not recommended: the page shows your Wild Apricot data).')
param authClientId string = ''

@description('Client secret for that app registration.')
@secure()
param authClientSecret string = ''

@description('Optional public IP addresses or CIDR ranges allowed to reach the site, e.g. [\'203.0.113.7/32\']. Empty allows any address.')
param allowedIpRanges array = []

var useAuth = !empty(authClientId)
var authSecretSetting = 'MICROSOFT_PROVIDER_AUTHENTICATION_SECRET'

var baseSettings = [
  {
    name: 'WA_API_KEY'
    value: waApiKey
  }
  {
    // Install requirements.txt on the server during zip deploy.
    name: 'SCM_DO_BUILD_DURING_DEPLOYMENT'
    value: 'true'
  }
  {
    name: 'TZ'
    value: timeZone
  }
]
var authSettings = useAuth
  ? [
      {
        name: authSecretSetting
        value: authClientSecret
      }
    ]
  : []

var ipRules = [
  for (range, i) in allowedIpRanges: {
    name: 'allow-${i}'
    action: 'Allow'
    priority: 100 + i
    ipAddress: contains(range, '/') ? range : '${range}/32'
  }
]

resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: '${appName}-plan'
  location: location
  kind: 'linux'
  sku: {
    name: skuName
  }
  properties: {
    reserved: true // Linux
  }
}

resource site 'Microsoft.Web/sites@2023-12-01' = {
  name: appName
  location: location
  kind: 'app,linux'
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    clientAffinityEnabled: false
    siteConfig: {
      linuxFxVersion: 'PYTHON|${pythonVersion}'
      appCommandLine: 'gunicorn --bind=0.0.0.0:8000 --timeout 120 getWildApricotEventsWeb:app'
      alwaysOn: skuName != 'F1'
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      http20Enabled: true
      appSettings: concat(baseSettings, authSettings)
      ipSecurityRestrictions: ipRules
      ipSecurityRestrictionsDefaultAction: empty(allowedIpRanges) ? 'Allow' : 'Deny'
      // Leave the deployment (scm) site reachable so zip deploy still works from anywhere.
      scmIpSecurityRestrictionsUseMain: false
    }
  }
}

// Turn off basic (username/password) publishing; deploy.sh uses your Azure sign-in instead.
resource ftpCreds 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2023-12-01' = {
  parent: site
  name: 'ftp'
  properties: {
    allow: false
  }
}

resource scmCreds 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2023-12-01' = {
  parent: site
  name: 'scm'
  properties: {
    allow: false
  }
}

// App Service Authentication ("Easy Auth"): sign in with Microsoft Entra before any page loads.
resource auth 'Microsoft.Web/sites/config@2023-12-01' = if (useAuth) {
  parent: site
  name: 'authsettingsV2'
  properties: {
    platform: {
      enabled: true
    }
    globalValidation: {
      requireAuthentication: true
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureactivedirectory'
    }
    httpSettings: {
      requireHttps: true
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: authClientId
          clientSecretSettingName: authSecretSetting
          openIdIssuer: '${environment().authentication.loginEndpoint}${tenant().tenantId}/v2.0'
        }
        validation: {
          allowedAudiences: [
            'api://${authClientId}'
          ]
        }
      }
    }
    login: {
      tokenStore: {
        enabled: true
      }
    }
  }
}

output url string = 'https://${site.properties.defaultHostName}'
output hostName string = site.properties.defaultHostName
