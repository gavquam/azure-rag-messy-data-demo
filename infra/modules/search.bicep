// Azure AI Search - Basic SKU (lowest tier supporting the semantic ranker).
// System-assigned Managed Identity lets the service pull from Storage and call
// Azure OpenAI for the integrated-vectorization skillset WITHOUT any keys.
// Local (API key) auth is disabled: data-plane access requires Entra ID + RBAC.
param location string
param tags object
param searchServiceName string

@allowed([ 'basic', 'standard' ])
param sku string

resource search 'Microsoft.Search/searchServices@2024-06-01-preview' = {
  name: searchServiceName
  location: location
  tags: tags
  sku: { name: sku }
  identity: { type: 'SystemAssigned' }
  properties: {
    replicaCount: 1
    partitionCount: 1
    hostingMode: 'default'
    // Zero-trust: force Entra ID (RBAC) for data-plane; disable API keys.
    disableLocalAuth: true
    authOptions: null
    semanticSearch: 'free' // free tier of the semantic ranker (cost-conscious)
    publicNetworkAccess: 'enabled'
  }
}

output searchServiceName string = search.name
output searchEndpoint string = 'https://${search.name}.search.windows.net'
output principalId string = search.identity.principalId
