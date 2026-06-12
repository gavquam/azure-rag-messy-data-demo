// Azure AI multi-service account (Cognitive Services kind=AIServices).
// Used by the AI Search skillset (DocumentIntelligenceLayoutSkill / OCR) to crack
// the synthetic scanned PDFs in the unstructured container. The Document Layout
// skill REQUIRES a multi-service AIServices resource (a single-service
// FormRecognizer resource fails with InvalidApiType) and it must sit in the same
// region as the Azure AI Search service for skill billing. Key auth disabled -
// Search MI and the operator call it via Entra ID + RBAC.
param location string
param tags object
param accountName string

resource docIntel 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: accountName
  location: location
  tags: tags
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: accountName
    publicNetworkAccess: 'Enabled'
    disableLocalAuth: true
    networkAcls: {
      defaultAction: 'Allow'
    }
  }
}

output accountName string = docIntel.name
output endpoint string = docIntel.properties.endpoint
