// Azure App Service (Linux, Python) for the Model Events web app, with the Wild Apricot
// API key in Key Vault. The web app signs in to the vault with its own managed identity
// (no password anywhere), and only that identity may read the secret.
//
// networkMode picks how the vault is reached:
//
//   private (default)  The vault has no public access. The app reaches it through VNet
//                      integration (snet-app) and a private endpoint in
//                      snet-private-endpoints. Needs B1 or larger.
//
//                        Web app ──VNet integration──▶ snet-app ┐ vnet 10.20.0.0/16
//                        Key Vault ◀──private endpoint── snet-private-endpoints ┘
//
//   serviceEndpoint    The vault's firewall allows only snet-app, through a Key Vault
//                      service endpoint on that subnet. No private endpoint or private
//                      DNS (cheaper). Needs B1 or larger.
//
//   public             No virtual network. The vault accepts any network; only the app's
//                      identity can read the secret. Works on the free F1 tier.
//
// Deploy with infra/deploy.sh, which creates the resource group, runs this template,
// and uploads the code. To run the template by hand:
//   az deployment group create -g <group> -f infra/main.bicep \
//     -p appName=<globally-unique-name> waApiKey=<key> networkMode=private

@description('Name of the web app. It becomes <appName>.azurewebsites.net, so it must be unique across Azure.')
@minLength(2)
@maxLength(60)
param appName string

@description('Azure region for every resource. Defaults to the resource group\'s region.')
param location string = resourceGroup().location

@description('How the web app reaches Key Vault: private (private endpoint), serviceEndpoint (subnet firewall rule) or public (identity only). See the top of this file.')
@allowed([
  'private'
  'serviceEndpoint'
  'public'
])
param networkMode string = 'private'

@description('App Service plan size. F1 (free) has no VNet integration, so it works only with networkMode public.')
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

@description('Wild Apricot API key. Stored only as a Key Vault secret; the app reads it from there.')
@secure()
param waApiKey string

@description('Key Vault name (3-24 letters, digits and hyphens, unique across Azure). Leave blank for a generated name.')
@maxLength(24)
param keyVaultName string = ''

@description('Address space of the virtual network.')
param vnetAddressPrefix string = '10.20.0.0/16'

@description('Subnet the web app connects through (VNet integration). Used by private and serviceEndpoint.')
param appSubnetPrefix string = '10.20.1.0/26'

@description('Subnet holding the Key Vault private endpoint. Used by private only.')
param privateEndpointSubnetPrefix string = '10.20.2.0/27'

@description('Client (application) ID of a Microsoft Entra app registration. When set, everyone must sign in with a Microsoft account from your tenant before seeing the page. Leave blank to skip sign-in (not recommended: the page shows your Wild Apricot data).')
param authClientId string = ''

@description('Client secret for that app registration.')
@secure()
param authClientSecret string = ''

@description('Optional public IP addresses or CIDR ranges allowed to reach the site, e.g. [\'203.0.113.7/32\']. Empty allows any address.')
param allowedIpRanges array = []

var useVnet = networkMode != 'public'
var usePrivateEndpoint = networkMode == 'private'
var vnetName = '${appName}-vnet'
var appSubnetName = 'snet-app'
var privateEndpointSubnetName = 'snet-private-endpoints'
var appSubnetId = resourceId('Microsoft.Network/virtualNetworks/subnets', vnetName, appSubnetName)
var privateEndpointSubnetId = resourceId('Microsoft.Network/virtualNetworks/subnets', vnetName, privateEndpointSubnetName)

var vaultName = empty(keyVaultName) ? 'kv-${uniqueString(resourceGroup().id, appName)}' : keyVaultName
var secretName = 'wa-api-key'
// Built-in role "Key Vault Secrets User": read secret values, nothing else.
var keyVaultSecretsUserRoleId = '4633458b-17de-408a-b874-0445c86b69e6'
var useAuth = !empty(authClientId)
var authSecretSetting = 'MICROSOFT_PROVIDER_AUTHENTICATION_SECRET'

var baseSettings = [
  {
    // The app reads the API key from this vault (wildApricotCommon.get_api_key).
    name: 'KEY_VAULT_URL'
    value: keyVault.properties.vaultUri
  }
  {
    name: 'WA_API_KEY_SECRET_NAME'
    value: secretName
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
var dnsSettings = usePrivateEndpoint
  ? [
      {
        // Look names up with Azure DNS, which knows the vault's private address.
        name: 'WEBSITE_DNS_SERVER'
        value: '168.63.129.16'
      }
    ]
  : []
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

// ---------- Network

resource nsgApp 'Microsoft.Network/networkSecurityGroups@2023-11-01' = if (useVnet) {
  name: '${appName}-snet-app-nsg'
  location: location
}

resource nsgPrivateEndpoints 'Microsoft.Network/networkSecurityGroups@2023-11-01' = if (usePrivateEndpoint) {
  name: '${appName}-snet-pe-nsg'
  location: location
  properties: {
    securityRules: [
      {
        // Only the web app's subnet may reach the vault's private endpoint.
        name: 'allow-app-subnet-https'
        properties: {
          priority: 100
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: appSubnetPrefix
          sourcePortRange: '*'
          destinationAddressPrefix: privateEndpointSubnetPrefix
          destinationPortRange: '443'
        }
      }
      {
        name: 'deny-vnet-inbound'
        properties: {
          priority: 4000
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourceAddressPrefix: 'VirtualNetwork'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
    ]
  }
}

var appSubnet = {
  name: appSubnetName
  properties: {
    addressPrefix: appSubnetPrefix
    networkSecurityGroup: {
      id: nsgApp.id
    }
    delegations: [
      {
        name: 'app-service'
        properties: {
          serviceName: 'Microsoft.Web/serverFarms'
        }
      }
    ]
    // serviceEndpoint mode: traffic to Key Vault leaves this subnet tagged with its identity.
    serviceEndpoints: networkMode == 'serviceEndpoint'
      ? [
          {
            service: 'Microsoft.KeyVault'
          }
        ]
      : []
  }
}
var privateEndpointSubnet = {
  name: privateEndpointSubnetName
  properties: {
    addressPrefix: privateEndpointSubnetPrefix
    networkSecurityGroup: {
      id: usePrivateEndpoint ? nsgPrivateEndpoints.id : ''
    }
    // Apply the subnet's NSG rules to private endpoint traffic too.
    privateEndpointNetworkPolicies: 'Enabled'
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2023-11-01' = if (useVnet) {
  name: vnetName
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: [
        vnetAddressPrefix
      ]
    }
    subnets: usePrivateEndpoint ? [appSubnet, privateEndpointSubnet] : [appSubnet]
  }
}

// ---------- Key Vault

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: vaultName
  location: location
  properties: {
    tenantId: tenant().tenantId
    sku: {
      family: 'A'
      name: 'standard'
    }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
    publicNetworkAccess: usePrivateEndpoint ? 'Disabled' : 'Enabled'
    networkAcls: {
      // public: any network (the secret is still readable only by the app's identity).
      defaultAction: networkMode == 'public' ? 'Allow' : 'Deny'
      bypass: 'None'
      virtualNetworkRules: networkMode == 'serviceEndpoint'
        ? [
            {
              id: appSubnetId
              ignoreMissingVnetServiceEndpoint: false
            }
          ]
        : []
    }
  }
  // The subnet (and its service endpoint) must exist before the vault's rule names it.
  dependsOn: [
    vnet
  ]
}

// Written through Azure Resource Manager, so it works even when the vault is private.
resource apiKeySecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: secretName
  properties: {
    value: waApiKey
    contentType: 'Wild Apricot API key'
  }
}

// ---------- Private endpoint (networkMode private only)

resource privateDnsZone 'Microsoft.Network/privateDnsZones@2020-06-01' = if (usePrivateEndpoint) {
  name: 'privatelink.vaultcore.azure.net'
  location: 'global'
}

resource privateDnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = if (usePrivateEndpoint) {
  parent: privateDnsZone
  name: '${appName}-vnet-link'
  location: 'global'
  properties: {
    registrationEnabled: false
    virtualNetwork: {
      id: vnet.id
    }
  }
}

resource keyVaultEndpoint 'Microsoft.Network/privateEndpoints@2023-11-01' = if (usePrivateEndpoint) {
  name: '${vaultName}-pe'
  location: location
  dependsOn: [
    vnet
  ]
  properties: {
    subnet: {
      id: privateEndpointSubnetId
    }
    privateLinkServiceConnections: [
      {
        name: 'key-vault'
        properties: {
          privateLinkServiceId: keyVault.id
          groupIds: [
            'vault'
          ]
        }
      }
    ]
  }
}

// <vault>.vault.azure.net resolves to the endpoint's private address inside the VNet.
resource keyVaultDns 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2023-11-01' = if (usePrivateEndpoint) {
  parent: keyVaultEndpoint
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [
      {
        name: 'vaultcore'
        properties: {
          privateDnsZoneId: privateDnsZone.id
        }
      }
    ]
  }
}

// ---------- App Service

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
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    clientAffinityEnabled: false
    virtualNetworkSubnetId: useVnet ? appSubnetId : null
    // Only private (10.x) traffic and service-endpoint traffic (the Key Vault) go through
    // the VNet; calls to Wild Apricot go straight out to the internet.
    vnetRouteAllEnabled: false
    siteConfig: {
      linuxFxVersion: 'PYTHON|${pythonVersion}'
      appCommandLine: 'gunicorn --bind=0.0.0.0:8000 --timeout 120 getWildApricotEventsWeb:app'
      alwaysOn: skuName != 'F1' // not available on the free tier
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      http20Enabled: true
      appSettings: concat(baseSettings, dnsSettings, authSettings)
      ipSecurityRestrictions: ipRules
      ipSecurityRestrictionsDefaultAction: empty(allowedIpRanges) ? 'Allow' : 'Deny'
      // Leave the deployment (scm) site reachable so zip deploy still works from anywhere.
      scmIpSecurityRestrictionsUseMain: false
    }
  }
  dependsOn: [
    vnet
    keyVaultDns
    privateDnsLink
  ]
}

// Let the web app's managed identity read the vault's secrets.
resource secretsUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: keyVault
  name: guid(keyVault.id, site.id, keyVaultSecretsUserRoleId)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUserRoleId)
    principalId: site.identity.principalId
    principalType: 'ServicePrincipal'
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

// Keep the app's output (gunicorn and its error log) so problems can be read with
// "az webapp log tail" or in LogFiles. The pages show only a short message; details go here.
resource logs 'Microsoft.Web/sites/config@2023-12-01' = {
  parent: site
  name: 'logs'
  properties: {
    httpLogs: {
      fileSystem: {
        enabled: true
        retentionInDays: 3
        retentionInMb: 35
      }
    }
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
output keyVaultName string = keyVault.name
output networkMode string = networkMode
