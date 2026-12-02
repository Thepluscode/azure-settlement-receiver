using './main.bicep'

// Phase 1 pinned decisions: UK South, Python 3.11 on Flex Consumption.
// resourceToken and appName are intentionally not set here — they default
// from the resource group ID, so a delete-and-redeploy recreates the
// same resource names.
param location = 'uksouth'
param functionAppRuntime = 'python'
param functionAppRuntimeVersion = '3.11'
param maximumInstanceCount = 100
param instanceMemoryMB = 2048

// Phase 2: ACN's public key registry JSON, passed as a string (public keys
// only). Left empty here, so a fresh deploy fails closed (HTTP 503) until it
// is set at deploy time.
param acnTrustedKeys = ''

// Phase 4. The alert webhook URL is a secret: pass it at deploy time
// (--parameters alertWebhookUrl=...), never here. Same for alertEmail.
param enableExceptionAlerts = true
