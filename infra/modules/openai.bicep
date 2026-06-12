// Azure OpenAI (Cognitive Services kind=OpenAI) with three model deployments:
//   - gpt-4o-mini            cheap/default chat route (cost-conscious)
//   - gpt-4o                 escalation route for complex queries
//   - text-embedding-3-large embeddings for vector search (skillset + CSV push)
//
// Key auth is disabled: callers (Search MI, Function MI, operator) use Entra ID.
// Model deployments are chained (dependsOn) because Azure OpenAI processes
// deployment writes to one account serially.
param location string
param tags object
param accountName string
param chatMiniModelName string
param chatMiniModelVersion string
param chatModelName string
param chatModelVersion string
param embeddingModelName string
param embeddingModelVersion string
param capacity int

resource account 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: accountName
  location: location
  tags: tags
  kind: 'OpenAI'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: accountName
    publicNetworkAccess: 'Enabled'
    // Zero-trust: disable key auth; require Entra ID + RBAC.
    disableLocalAuth: true
    networkAcls: {
      defaultAction: 'Allow'
    }
  }
}

resource chatMiniDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: account
  name: chatMiniModelName
  sku: { name: 'Standard', capacity: capacity }
  properties: {
    model: { format: 'OpenAI', name: chatMiniModelName, version: chatMiniModelVersion }
    versionUpgradeOption: 'OnceNewDefaultVersionAvailable'
  }
}

resource chatDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: account
  name: chatModelName
  sku: { name: 'Standard', capacity: capacity }
  properties: {
    model: { format: 'OpenAI', name: chatModelName, version: chatModelVersion }
    versionUpgradeOption: 'OnceNewDefaultVersionAvailable'
  }
  dependsOn: [ chatMiniDeployment ]
}

resource embeddingDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: account
  name: embeddingModelName
  sku: { name: 'Standard', capacity: capacity }
  properties: {
    model: { format: 'OpenAI', name: embeddingModelName, version: embeddingModelVersion }
    versionUpgradeOption: 'OnceNewDefaultVersionAvailable'
  }
  dependsOn: [ chatDeployment ]
}

output accountName string = account.name
output endpoint string = account.properties.endpoint
output chatMiniDeploymentName string = chatMiniDeployment.name
output chatDeploymentName string = chatDeployment.name
output embeddingDeploymentName string = embeddingDeployment.name
output embeddingModelName string = embeddingModelName
