// =============================================================================
// main.bicep  -  Subscription-scope entry point for `azd up`.
//
// Creates one resource group and provisions the full PoC:
//   - Monitoring (Log Analytics + Application Insights)
//   - Storage (blob containers for unstructured + structured demo data)
//   - Azure AI Search (Basic, semantic ranker, system-assigned MI)
//   - Azure OpenAI (gpt-4o-mini + gpt-4o + text-embedding-3-large)
//   - Azure AI Document Intelligence (for synthetic scanned PDFs)
//   - Key Vault (RBAC mode, no secrets stored - best-practice placeholder)
//   - Azure Functions (Flex Consumption) hosting the REST /ask API
//   - Least-privilege RBAC role assignments (all service-to-service auth is MI)
//
// SECURITY: No API keys are emitted or stored. Every identity is granted the
// minimum role it needs. Local key auth is disabled where the platform allows.
// =============================================================================
targetScope = 'subscription'

// ---------------------------------------------------------------------------
// Parameters (azd injects environmentName / location / principalId)
// ---------------------------------------------------------------------------
@minLength(1)
@maxLength(64)
@description('Name of the azd environment. Used to derive resource names.')
param environmentName string

@minLength(1)
@description('Primary Azure region for all resources.')
param location string

@description('Object ID of the deploying user/service principal. Granted data-plane roles so the postprovision ingestion can build the index. azd sets this automatically.')
param principalId string

@allowed([ 'User', 'ServicePrincipal' ])
@description('Type of the deploying principal. Use ServicePrincipal in CI/CD.')
param principalType string = 'User'

// --- SKUs / models (parameterized for cost control; see main.parameters.json) ---
@description('Azure AI Search SKU. Basic is the lowest tier that supports semantic ranker.')
@allowed([ 'basic', 'standard' ])
param searchSku string = 'basic'

@description('Region for Azure AI Search. Defaults to the main location; override if that region is out of Search capacity.')
param searchLocation string = ''

@description('Cheap/default chat model deployment (cost-conscious route).')
param chatMiniModelName string = 'gpt-4o-mini'
param chatMiniModelVersion string = '2024-07-18'

@description('Escalation chat model deployment (complex queries).')
param chatModelName string = 'gpt-4o'
param chatModelVersion string = '2024-11-20'

@description('Embedding model deployment used by both the skillset vectorizer and CSV push path.')
param embeddingModelName string = 'text-embedding-3-large'
param embeddingModelVersion string = '1'

@description('Embedding dimensions. 3072 for -3-large, 1536 for -3-small. Must match the index vector field.')
param embeddingDimensions int = 3072

@description('Per-deployment capacity (thousands of tokens/min). Keep low for demo cost.')
param openAiCapacity int = 20

@description('Deploy Azure AI Document Intelligence (for synthetic scanned PDFs).')
param deployDocumentIntelligence bool = true

@description('Deploy Azure AI Foundry (account + project + connections) for the managed-agent consumption pattern (Capability 1). The agent itself is created by the postdeploy hook.')
param deployFoundry bool = true

// ---------------------------------------------------------------------------
// Naming
// ---------------------------------------------------------------------------
var resourceToken = toLower(uniqueString(subscription().id, environmentName, location))
var prefix = 'sc' // supply-chain
var tags = {
  'azd-env-name': environmentName
  project: 'messy-supplychain-ai'
  purpose: 'demo'
  dataClassification: 'synthetic'
}

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-${environmentName}'
  location: location
  tags: tags
}

// ---------------------------------------------------------------------------
// Modules
// ---------------------------------------------------------------------------
module monitoring 'modules/monitoring.bicep' = {
  name: 'monitoring'
  scope: rg
  params: {
    location: location
    tags: tags
    logAnalyticsName: 'log-${prefix}-${resourceToken}'
    appInsightsName: 'appi-${prefix}-${resourceToken}'
  }
}

module storage 'modules/storage.bicep' = {
  name: 'storage'
  scope: rg
  params: {
    location: location
    tags: tags
    storageAccountName: 'st${prefix}${resourceToken}'
  }
}

module search 'modules/search.bicep' = {
  name: 'search'
  scope: rg
  params: {
    location: empty(searchLocation) ? location : searchLocation
    tags: tags
    searchServiceName: 'srch-${prefix}-${resourceToken}'
    sku: searchSku
  }
}

module openai 'modules/openai.bicep' = {
  name: 'openai'
  scope: rg
  params: {
    location: location
    tags: tags
    accountName: 'oai-${prefix}-${resourceToken}'
    chatMiniModelName: chatMiniModelName
    chatMiniModelVersion: chatMiniModelVersion
    chatModelName: chatModelName
    chatModelVersion: chatModelVersion
    embeddingModelName: embeddingModelName
    embeddingModelVersion: embeddingModelVersion
    capacity: openAiCapacity
  }
}

module docintel 'modules/docintel.bicep' = if (deployDocumentIntelligence) {
  name: 'docintel'
  scope: rg
  params: {
    location: empty(searchLocation) ? location : searchLocation
    tags: tags
    accountName: 'di-${prefix}-${resourceToken}'
  }
}

// Azure AI Foundry: account + project + AAD connections to the EXISTING Search
// and OpenAI resources, plus a local chat-mini deployment for the agents.
module foundry 'modules/foundry.bicep' = if (deployFoundry) {
  name: 'foundry'
  scope: rg
  params: {
    location: location
    tags: tags
    accountName: 'aif-${prefix}-${resourceToken}'
    projectName: 'proj-${prefix}-${resourceToken}'
    searchServiceName: search.outputs.searchServiceName
    searchEndpoint: search.outputs.searchEndpoint
    openAiAccountName: openai.outputs.accountName
    openAiEndpoint: openai.outputs.endpoint
    chatMiniDeploymentName: openai.outputs.chatMiniDeploymentName
    chatMiniModelName: chatMiniModelName
    chatMiniModelVersion: chatMiniModelVersion
    chatMiniCapacity: openAiCapacity
    operatorPrincipalId: principalId
    operatorPrincipalType: principalType
  }
}

module keyvault 'modules/keyvault.bicep' = {
  name: 'keyvault'
  scope: rg
  params: {
    location: location
    tags: tags
    keyVaultName: 'kv-${prefix}-${resourceToken}'
    principalId: principalId
    principalType: principalType
  }
}

module functionApp 'modules/function.bicep' = {
  name: 'function'
  scope: rg
  params: {
    location: location
    tags: tags
    planName: 'plan-${prefix}-${resourceToken}'
    functionAppName: 'func-${prefix}-${resourceToken}'
    storageAccountName: storage.outputs.storageAccountName
    deploymentContainerName: storage.outputs.deploymentContainerName
    appInsightsConnectionString: monitoring.outputs.appInsightsConnectionString
    searchEndpoint: search.outputs.searchEndpoint
    searchIndexName: indexName
    openAiEndpoint: openai.outputs.endpoint
    chatMiniDeployment: openai.outputs.chatMiniDeploymentName
    chatDeployment: openai.outputs.chatDeploymentName
    embeddingDeployment: openai.outputs.embeddingDeploymentName
    embeddingDimensions: embeddingDimensions
    // Foundry agents for the UI backend (empty endpoint when Foundry not deployed).
    aiProjectEndpoint: deployFoundry ? foundry!.outputs.projectEndpoint : ''
    singleAgentName: 'supply-chain-assistant'
    orchestratorAgentName: 'supply-chain-orchestrator'
  }
}

// ---------------------------------------------------------------------------
// RBAC - least-privilege role assignments. Centralized so every grant is
// auditable in one place. Covers: Function MI, Search MI, and the operator.
// ---------------------------------------------------------------------------
module rbac 'modules/rbac.bicep' = {
  name: 'rbac'
  scope: rg
  params: {
    storageAccountName: storage.outputs.storageAccountName
    searchServiceName: search.outputs.searchServiceName
    openAiAccountName: openai.outputs.accountName
    docIntelAccountName: deployDocumentIntelligence ? docintel!.outputs.accountName : ''
    deployDocumentIntelligence: deployDocumentIntelligence
    functionPrincipalId: functionApp.outputs.principalId
    searchPrincipalId: search.outputs.principalId
    operatorPrincipalId: principalId
    operatorPrincipalType: principalType
    // Foundry project MI (empty when Foundry is not deployed -> grants skipped).
    foundryProjectPrincipalId: deployFoundry ? foundry!.outputs.projectPrincipalId : ''
    // Foundry account + project names so the Function MI can be granted Azure AI
    // User on the project (lets it invoke the agents server-side).
    foundryAccountName: deployFoundry ? foundry!.outputs.accountName : ''
    foundryProjectName: deployFoundry ? foundry!.outputs.projectName : ''
  }
}

// Fixed index name so infra outputs and ingestion code agree.
var indexName = 'supplychain-index'

// ---------------------------------------------------------------------------
// Outputs - consumed by the ingestion scripts (as env vars in azd hooks) and
// by the Function App. No secrets are output.
// ---------------------------------------------------------------------------
output AZURE_LOCATION string = location
output AZURE_TENANT_ID string = tenant().tenantId
output AZURE_RESOURCE_GROUP string = rg.name

output AZURE_SEARCH_ENDPOINT string = search.outputs.searchEndpoint
output AZURE_SEARCH_SERVICE string = search.outputs.searchServiceName
output AZURE_SEARCH_INDEX_NAME string = indexName

output AZURE_OPENAI_ENDPOINT string = openai.outputs.endpoint
output AZURE_OPENAI_CHAT_DEPLOYMENT string = openai.outputs.chatDeploymentName
output AZURE_OPENAI_CHAT_MINI_DEPLOYMENT string = openai.outputs.chatMiniDeploymentName
output AZURE_OPENAI_EMBEDDING_DEPLOYMENT string = openai.outputs.embeddingDeploymentName
output AZURE_OPENAI_EMBEDDING_MODEL_NAME string = openai.outputs.embeddingModelName
output AZURE_OPENAI_EMBEDDING_DIMENSIONS int = embeddingDimensions

output AZURE_DOCINTEL_ENDPOINT string = deployDocumentIntelligence ? docintel!.outputs.endpoint : ''
output AZURE_DOCINTEL_DEPLOYED bool = deployDocumentIntelligence

output AZURE_STORAGE_ACCOUNT string = storage.outputs.storageAccountName
output AZURE_STORAGE_ACCOUNT_ID string = storage.outputs.storageAccountId
output AZURE_STORAGE_BLOB_ENDPOINT string = storage.outputs.blobEndpoint
output STORAGE_CONTAINER_UNSTRUCTURED string = storage.outputs.unstructuredContainerName
output STORAGE_CONTAINER_STRUCTURED string = storage.outputs.structuredContainerName

output AZURE_KEY_VAULT_ENDPOINT string = keyvault.outputs.vaultUri
output SERVICE_API_ENDPOINT string = functionApp.outputs.defaultHostName

// --- Azure AI Foundry (managed-agent consumption pattern, Capability 1) ------
output AZURE_AI_FOUNDRY_DEPLOYED bool = deployFoundry
output AZURE_AI_PROJECT_ENDPOINT string = deployFoundry ? foundry!.outputs.projectEndpoint : ''
output AZURE_AI_FOUNDRY_ACCOUNT string = deployFoundry ? foundry!.outputs.accountName : ''
output AZURE_AI_PROJECT_NAME string = deployFoundry ? foundry!.outputs.projectName : ''
output AZURE_AI_SEARCH_CONNECTION_NAME string = deployFoundry ? foundry!.outputs.searchConnectionName : ''
output AZURE_AI_OPENAI_CONNECTION_NAME string = deployFoundry ? foundry!.outputs.openAiConnectionName : ''
output FOUNDRY_AGENT_NAME string = 'supply-chain-assistant'
output FOUNDRY_ORCHESTRATOR_NAME string = 'supply-chain-orchestrator'
