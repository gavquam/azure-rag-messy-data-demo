// Storage account holding the synthetic demo data plus the Functions deployment
// package. Key-based access is DISABLED - all access is via Managed Identity + RBAC.
param location string
param tags object
param storageAccountName string

// Containers:
//   unstructured  -> synthetic emails (.txt/.eml) + scanned PDFs (AI Search indexer source)
//   structured    -> heterogeneous ERP CSVs (normalized + pushed by Python)
//   deployment    -> Flex Consumption deployment artifacts (used by the Function App)
var unstructuredContainerName = 'unstructured'
var structuredContainerName = 'structured'
var deploymentContainerName = 'deployments'

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageAccountName
  location: location
  tags: tags
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    // Zero-trust: disable shared key auth so only Entra ID (MI/RBAC) works.
    allowSharedKeyAccess: false
    publicNetworkAccess: 'Enabled'
    networkAcls: {
      defaultAction: 'Allow'
      bypass: 'AzureServices'
    }
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource unstructured 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: unstructuredContainerName
  properties: { publicAccess: 'None' }
}

resource structured 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: structuredContainerName
  properties: { publicAccess: 'None' }
}

resource deployments 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: deploymentContainerName
  properties: { publicAccess: 'None' }
}

output storageAccountName string = storage.name
output storageAccountId string = storage.id
output blobEndpoint string = storage.properties.primaryEndpoints.blob
output unstructuredContainerName string = unstructuredContainerName
output structuredContainerName string = structuredContainerName
output deploymentContainerName string = deploymentContainerName
