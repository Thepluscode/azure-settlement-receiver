// Azure Settlement Receiver — Phase 1 infrastructure skeleton.
//
// Creates the resources the function app needs, and nothing else:
// a Storage account (deployment packages + the Phase 2 evidence log),
// a Flex Consumption hosting plan, the Python Function App itself, and
// Application Insights (backed by a Log Analytics workspace).
//
// Target scope is the resource group: the group is assumed to exist
// (created with `az group create` — see README.md). The template never
// creates the resource group, so `az group delete` removes everything
// this file creates, in one command.
//
// No secret values are committed in this file: the optional alert webhook
// URL is a @secure() parameter supplied at deploy time, and the Logic App
// trigger's signed callback URL is resolved at deploy time and never output.
// The function app authenticates to
// Storage with a user-assigned managed identity; Application Insights
// is reached with a connection string resolved from the resource at
// deploy time (see docs/BUILD_NOTES.md for why, and the open question
// about moving to managed-identity telemetry auth later).
//
// Phase 4: exception alerts. A log search alert over the receiver's own
// telemetry (Application Insights traces) fires an action group, which calls
// a Consumption Logic App that summarises the alert and posts it to an
// optional webhook. Aggregated per 15-minute window, so a flood of junk
// requests to the anonymous endpoints yields one alert, not one run each.
//
// Phase 2: the app receives ACN signed settlement instructions and records
// them in the evidence table (src/function_app.py). It executes nothing.
// Synthetic data only. No real money. Not TrustLedger. No production
// claims. See README.md.

targetScope = 'resourceGroup'

@description('Primary region for all Azure resources. Defaults to the resource group location; deploy with uksouth (see infra/main.bicepparam).')
@minLength(1)
param location string = resourceGroup().location

@description('Language runtime used by the function app.')
@allowed(['python'])
param functionAppRuntime string = 'python'

@description('Target language version used by the function app.')
@allowed(['3.10', '3.11'])
param functionAppRuntimeVersion string = '3.11'

@description('The maximum scale-out instance count limit for the app.')
@minValue(40)
@maxValue(1000)
param maximumInstanceCount int = 100

@description('The memory size of instances used by the app. Flex Consumption allows 512, 2048 or 4096 MB.')
@allowed([512, 2048, 4096])
param instanceMemoryMB int = 2048

@description('A unique token used for resource name generation. Derived from the resource group ID, so it is stable for a given resource group and a delete-and-redeploy recreates the same names.')
@minLength(3)
param resourceToken string = toLower(uniqueString(resourceGroup().id))

@description('A globally unique name for the deployed function app.')
param appName string = 'func-${resourceToken}'

@description('ACN public key registry, JSON {"version": 1, "keys": {"ed25519:<id>": "<PEM>"}}. Public keys, not secrets. Empty means the receiver refuses every instruction (fails closed, HTTP 503).')
param acnTrustedKeys string = ''

@description('Optional chat webhook (for example a Slack incoming webhook) that exception alerts are posted to as {"text": ...}. It embeds a secret: pass it at deploy time, never commit it. Empty: alerts are kept in the Logic App run history only.')
@secure()
param alertWebhookUrl string = ''

@description('Turns the exception alert rule on. It is the only resource here with a fixed monthly charge (see README, Cost); a disabled rule is not billed.')
param enableExceptionAlerts bool = true

@description('Optional email address the action group also notifies. Pass it at deploy time rather than committing it.')
param alertEmail string = ''

// Generates a unique container name for deployment packages.
var deploymentStorageContainerName = 'app-package-${take(appName, 32)}-${take(resourceToken, 7)}'

// Built-in role definition IDs (fixed GUIDs published by Microsoft).
var storageBlobDataOwnerRoleId = 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'
var storageBlobDataContributorRoleId = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
var storageQueueDataContributorRoleId = '974c5e8b-45b9-4653-ba55-5f855dd0fb88'
var storageTableDataContributorRoleId = '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3'
var monitoringMetricsPublisherRoleId = '3913510d-42f4-4e42-8a64-420c390055eb'

//********************************************
// Azure resources required by the function app.
//********************************************

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2025-07-01' = {
  name: 'log-${resourceToken}'
  location: location
  properties: {
    retentionInDays: 30
    features: {
      searchVersion: 1
    }
    sku: {
      name: 'PerGB2018'
    }
  }
}

resource applicationInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${resourceToken}'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalytics.id
  }
}

resource storage 'Microsoft.Storage/storageAccounts@2025-01-01' = {
  name: 'st${resourceToken}'
  location: location
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    dnsEndpointType: 'Standard'
    minimumTlsVersion: 'TLS1_2'
    networkAcls: {
      bypass: 'AzureServices'
      defaultAction: 'Allow'
    }
    publicNetworkAccess: 'Enabled'
  }

  resource blobServices 'blobServices' = {
    name: 'default'
    properties: {
      deleteRetentionPolicy: {}
    }

    resource deploymentContainer 'containers' = {
      name: deploymentStorageContainerName
      properties: {
        publicAccess: 'None'
      }
    }
  }

  // Table service for the append-only evidence log the Phase 2 receiver
  // writes to (src/evidence_store.py). Nothing is ever updated or deleted.
  resource tableServices 'tableServices' = {
    name: 'default'

    resource evidenceTable 'tables' = {
      name: 'evidence'
    }
  }
}

resource userAssignedIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: 'uai-${resourceToken}'
  location: location
}

resource roleAssignmentBlobDataOwner 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(subscription().id, storage.id, userAssignedIdentity.id, 'Storage Blob Data Owner')
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataOwnerRoleId)
    principalId: userAssignedIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource roleAssignmentBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(subscription().id, storage.id, userAssignedIdentity.id, 'Storage Blob Data Contributor')
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataContributorRoleId)
    principalId: userAssignedIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource roleAssignmentQueueStorage 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(subscription().id, storage.id, userAssignedIdentity.id, 'Storage Queue Data Contributor')
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageQueueDataContributorRoleId)
    principalId: userAssignedIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource roleAssignmentTableStorage 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(subscription().id, storage.id, userAssignedIdentity.id, 'Storage Table Data Contributor')
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageTableDataContributorRoleId)
    principalId: userAssignedIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource roleAssignmentAppInsights 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(subscription().id, applicationInsights.id, userAssignedIdentity.id, 'Monitoring Metrics Publisher')
  scope: applicationInsights
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', monitoringMetricsPublisherRoleId)
    principalId: userAssignedIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

//********************************************
// Function app and Flex Consumption plan definitions
//********************************************

resource appServicePlan 'Microsoft.Web/serverfarms@2025-03-01' = {
  name: 'plan-${resourceToken}'
  location: location
  kind: 'functionapp'
  sku: {
    tier: 'FlexConsumption'
    name: 'FC1'
  }
  properties: {
    reserved: true
  }
}

resource functionApp 'Microsoft.Web/sites@2025-03-01' = {
  name: appName
  location: location
  kind: 'functionapp,linux'
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${userAssignedIdentity.id}': {}
    }
  }
  properties: {
    serverFarmId: appServicePlan.id
    httpsOnly: true
    siteConfig: {
      minTlsVersion: '1.2'
    }
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${storage.properties.primaryEndpoints.blob}${deploymentStorageContainerName}'
          authentication: {
            type: 'UserAssignedIdentity'
            userAssignedIdentityResourceId: userAssignedIdentity.id
          }
        }
      }
      scaleAndConcurrency: {
        maximumInstanceCount: maximumInstanceCount
        instanceMemoryMB: instanceMemoryMB
      }
      runtime: {
        name: functionAppRuntime
        version: functionAppRuntimeVersion
      }
    }
  }

  resource configAppSettings 'config' = {
    name: 'appsettings'
    properties: {
      AzureWebJobsStorage__accountName: storage.name
      AzureWebJobsStorage__credential: 'managedidentity'
      AzureWebJobsStorage__clientId: userAssignedIdentity.properties.clientId
      APPLICATIONINSIGHTS_CONNECTION_STRING: applicationInsights.properties.ConnectionString
      // Phase 2 receiver: evidence table reached with the user-assigned identity.
      EVIDENCE_TABLE_ENDPOINT: storage.properties.primaryEndpoints.table
      EVIDENCE_TABLE_NAME: storage::tableServices::evidenceTable.name
      AZURE_CLIENT_ID: userAssignedIdentity.properties.clientId
      ACN_TRUSTED_KEYS: acnTrustedKeys
    }
  }
}

output functionAppName string = functionApp.name
output functionAppUrl string = 'https://${functionApp.properties.defaultHostName}'
output storageAccountName string = storage.name
output applicationInsightsName string = applicationInsights.name

//********************************************
// Phase 4: exception alerts
//********************************************

// Event names are the function's log prefixes (src/function_app.py);
// tests/test_alerting.py pins both sides. Anchored on the prefix and on the
// trailing "found=False" because the lookup line carries a caller-chosen key.
var exceptionQuery = '''
union
  (traces
    | where message startswith "settlement."
    | extend event = extract(@"^settlement\.([a-z_]+)", 1, message)
    | extend event = iff(event == "lookup" and message endswith " found=False", "lookup_missing", event)
    | where event in ("rejected", "conflict", "unavailable", "lookup", "lookup_missing")),
  (exceptions | extend event = "exception")
| summarize events = count() by event
'''

resource alertWorkflow 'Microsoft.Logic/workflows@2019-05-01' = {
  name: 'logic-${resourceToken}'
  location: location
  properties: {
    state: 'Enabled'
    definition: loadJsonContent('alert-workflow.json')
    parameters: {
      webhookUrl: {
        value: alertWebhookUrl
      }
    }
  }
}

resource alertActionGroup 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: 'ag-${resourceToken}'
  location: 'global'
  properties: {
    groupShortName: 'settlement'
    enabled: true
    logicAppReceivers: [
      {
        name: 'exception-workflow'
        resourceId: alertWorkflow.id
        callbackUrl: listCallbackUrl('${alertWorkflow.id}/triggers/manual', '2019-05-01').value
        useCommonAlertSchema: true
      }
    ]
    emailReceivers: empty(alertEmail) ? [] : [
      {
        name: 'operator'
        emailAddress: alertEmail
        useCommonAlertSchema: true
      }
    ]
  }
}

// ponytail: one rule, split by event. 15-minute frequency is the cheapest
// tier; tighten to PT5M if alerts need to be faster.
resource exceptionAlert 'Microsoft.Insights/scheduledQueryRules@2023-12-01' = {
  name: 'alert-settlement-exceptions-${resourceToken}'
  location: location
  kind: 'LogAlert'
  properties: {
    displayName: 'Settlement receiver exceptions'
    description: 'Refused or conflicting instructions, misconfiguration, sender recovery lookups (delivery unknown) and unhandled exceptions. Synthetic data only.'
    severity: 2
    enabled: enableExceptionAlerts
    scopes: [
      applicationInsights.id
    ]
    evaluationFrequency: 'PT15M'
    windowSize: 'PT15M'
    criteria: {
      allOf: [
        {
          query: exceptionQuery
          timeAggregation: 'Total'
          metricMeasureColumn: 'events'
          dimensions: [
            {
              name: 'event'
              operator: 'Include'
              values: [
                '*'
              ]
            }
          ]
          operator: 'GreaterThan'
          threshold: 0
          failingPeriods: {
            numberOfEvaluationPeriods: 1
            minFailingPeriodsToAlert: 1
          }
        }
      ]
    }
    autoMitigate: true
    actions: {
      actionGroups: [
        alertActionGroup.id
      ]
    }
  }
}

output alertWorkflowName string = alertWorkflow.name
