// Azure Functions on the Flex Consumption plan (FC1) - lowest-cost, scale-to-zero
// host for the REST /ask API (Capability 2). System-assigned Managed Identity is
// used for ALL connections: deployment storage, AzureWebJobsStorage, Azure AI
// Search, and Azure OpenAI. No connection strings or keys in app settings.
param location string
param tags object
param planName string
param functionAppName string
param storageAccountName string
param deploymentContainerName string
param appInsightsConnectionString string

// Runtime configuration passed to the API (endpoints + deployment names only).
param searchEndpoint string
param searchIndexName string
param openAiEndpoint string
param chatMiniDeployment string
param chatDeployment string
param embeddingDeployment string
param embeddingDimensions int

// Foundry agents (Capability 1 + UI). Empty endpoint = Foundry not deployed; the
// agent endpoints stay dormant and only the keyless /ask API is active.
param aiProjectEndpoint string = ''
param singleAgentName string = 'supply-chain-assistant'
param orchestratorAgentName string = 'supply-chain-orchestrator'

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}

resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: planName
  location: location
  tags: tags
  sku: { tier: 'FlexConsumption', name: 'FC1' }
  kind: 'functionapp'
  properties: { reserved: true }
}

resource functionApp 'Microsoft.Web/sites@2023-12-01' = {
  name: functionAppName
  location: location
  // azd matches the service in azure.yaml to this resource via this tag.
  tags: union(tags, { 'azd-service-name': 'api' })
  kind: 'functionapp,linux'
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${storage.properties.primaryEndpoints.blob}${deploymentContainerName}'
          authentication: {
            // Deployment artifacts read via Managed Identity (no SAS/keys).
            type: 'SystemAssignedIdentity'
          }
        }
      }
      scaleAndConcurrency: {
        maximumInstanceCount: 40
        instanceMemoryMB: 2048
      }
      runtime: {
        name: 'python'
        version: '3.11'
      }
    }
    siteConfig: {
      minTlsVersion: '1.2'
      appSettings: [
        // Identity-based AzureWebJobsStorage (no connection string).
        { name: 'AzureWebJobsStorage__accountName', value: storageAccountName }
        { name: 'AzureWebJobsStorage__credential', value: 'managedidentity' }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsightsConnectionString }
        // App configuration - endpoints + deployment names only (no secrets).
        { name: 'AZURE_SEARCH_ENDPOINT', value: searchEndpoint }
        { name: 'AZURE_SEARCH_INDEX_NAME', value: searchIndexName }
        { name: 'AZURE_OPENAI_ENDPOINT', value: openAiEndpoint }
        { name: 'AZURE_OPENAI_CHAT_MINI_DEPLOYMENT', value: chatMiniDeployment }
        { name: 'AZURE_OPENAI_CHAT_DEPLOYMENT', value: chatDeployment }
        { name: 'AZURE_OPENAI_EMBEDDING_DEPLOYMENT', value: embeddingDeployment }
        { name: 'AZURE_OPENAI_EMBEDDING_DIMENSIONS', value: string(embeddingDimensions) }
        // Foundry agents invoked server-side by the UI backend (Managed Identity).
        { name: 'AZURE_AI_PROJECT_ENDPOINT', value: aiProjectEndpoint }
        { name: 'FOUNDRY_AGENT_NAME', value: singleAgentName }
        { name: 'FOUNDRY_ORCHESTRATOR_NAME', value: orchestratorAgentName }
      ]
    }
  }
}

output functionAppName string = functionApp.name
output principalId string = functionApp.identity.principalId
output defaultHostName string = 'https://${functionApp.properties.defaultHostName}'
