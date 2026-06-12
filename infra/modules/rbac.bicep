// =============================================================================
// rbac.bicep  -  Centralized least-privilege role assignments.
//
// Three identities receive ONLY the roles they need:
//   1. Function App MI  -> read the index + call OpenAI at runtime; own its
//                          deployment/runtime storage.
//   2. Search MI        -> pull blobs, call OpenAI (vectorizer/embeddings),
//                          call Document Intelligence (skillset OCR).
//   3. Operator (you)   -> build the index/skillset/indexer, upload blobs,
//                          embed + extract entities during ingestion.
//
// Every grant below is scoped to a single resource (not the resource group),
// which is the auditable, zero-trust default this customer asked for.
// =============================================================================
param storageAccountName string
param searchServiceName string
param openAiAccountName string
param docIntelAccountName string
param deployDocumentIntelligence bool

param functionPrincipalId string
param searchPrincipalId string
param operatorPrincipalId string
param operatorPrincipalType string

@description('Managed-identity principal of the Foundry project. Empty when Foundry is not deployed; grants are then skipped. The project-scoped operator grant lives in foundry.bicep with the project resource.')
param foundryProjectPrincipalId string = ''

@description('Foundry account (AIServices) name. Empty when Foundry is not deployed.')
param foundryAccountName string = ''

@description('Foundry project name. Empty when Foundry is not deployed.')
param foundryProjectName string = ''

// --- Built-in role definition IDs ---
var roles = {
  storageBlobDataOwner: 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'
  storageBlobDataReader: '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1'
  storageBlobDataContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  cognitiveServicesOpenAIUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  cognitiveServicesUser: 'a97b65f3-24c7-4388-baec-2e87135dc908'
  searchIndexDataReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  searchIndexDataContributor: '8ebe5a00-799e-43f5-93ac-243d3dce84a7'
  searchServiceContributor: '7ca78c08-252a-4471-8644-bb5ff32d4ba0'
  azureAiUser: '53ca6127-db72-4b80-b1b0-d745d6d5456d'
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}
resource search 'Microsoft.Search/searchServices@2024-06-01-preview' existing = {
  name: searchServiceName
}
resource openai 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = {
  name: openAiAccountName
}
resource docintel 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = if (deployDocumentIntelligence) {
  name: docIntelAccountName
}

// --------------------------- Storage ---------------------------------------
// Function MI: own its runtime + deployment blobs (Flex Consumption requirement).
resource fnStorageOwner 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, functionPrincipalId, roles.storageBlobDataOwner)
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataOwner)
    principalId: functionPrincipalId
    principalType: 'ServicePrincipal'
  }
}
// Search MI: read-only pull of source blobs for the indexer.
resource searchStorageReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, searchPrincipalId, roles.storageBlobDataReader)
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataReader)
    principalId: searchPrincipalId
    principalType: 'ServicePrincipal'
  }
}
// Operator: upload the synthetic demo data.
resource operatorStorageContributor 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, operatorPrincipalId, roles.storageBlobDataContributor)
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataContributor)
    principalId: operatorPrincipalId
    principalType: operatorPrincipalType
  }
}

// --------------------------- Azure OpenAI ----------------------------------
resource fnOpenAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(openai.id, functionPrincipalId, roles.cognitiveServicesOpenAIUser)
  scope: openai
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.cognitiveServicesOpenAIUser)
    principalId: functionPrincipalId
    principalType: 'ServicePrincipal'
  }
}
resource searchOpenAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(openai.id, searchPrincipalId, roles.cognitiveServicesOpenAIUser)
  scope: openai
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.cognitiveServicesOpenAIUser)
    principalId: searchPrincipalId
    principalType: 'ServicePrincipal'
  }
}
resource operatorOpenAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(openai.id, operatorPrincipalId, roles.cognitiveServicesOpenAIUser)
  scope: openai
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.cognitiveServicesOpenAIUser)
    principalId: operatorPrincipalId
    principalType: operatorPrincipalType
  }
}

// ---------------------- Document Intelligence ------------------------------
// Only the Search MI needs this - the skillset OCR step calls DI keylessly.
resource searchDocIntelUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployDocumentIntelligence) {
  name: guid(docintel.id, searchPrincipalId, roles.cognitiveServicesUser)
  scope: docintel
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.cognitiveServicesUser)
    principalId: searchPrincipalId
    principalType: 'ServicePrincipal'
  }
}

// --------------------------- Azure AI Search -------------------------------
// Function MI: read documents at query time only.
resource fnSearchReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(search.id, functionPrincipalId, roles.searchIndexDataReader)
  scope: search
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchIndexDataReader)
    principalId: functionPrincipalId
    principalType: 'ServicePrincipal'
  }
}
// Operator: create index/skillset/indexer/datasource (control plane)...
resource operatorSearchContributor 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(search.id, operatorPrincipalId, roles.searchServiceContributor)
  scope: search
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchServiceContributor)
    principalId: operatorPrincipalId
    principalType: operatorPrincipalType
  }
}
// ...and push normalized CSV documents (data plane).
resource operatorSearchDataContributor 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(search.id, operatorPrincipalId, roles.searchIndexDataContributor)
  scope: search
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchIndexDataContributor)
    principalId: operatorPrincipalId
    principalType: operatorPrincipalType
  }
}

// --------------------------- Azure AI Foundry ------------------------------
// The Foundry PROJECT managed identity grounds the agent on the shared
// resources. Built-in AI Search tool needs to read the index (Index Data
// Reader) and resolve the index schema/connection (Service Contributor); the
// AzureOpenAI connection needs OpenAI User to invoke the deployed models.
// (The operator -> project "Azure AI Developer" grant lives in foundry.bicep.)
var hasFoundry = !empty(foundryProjectPrincipalId)

resource foundrySearchReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (hasFoundry) {
  name: guid(search.id, foundryProjectPrincipalId, roles.searchIndexDataReader)
  scope: search
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchIndexDataReader)
    principalId: foundryProjectPrincipalId
    principalType: 'ServicePrincipal'
  }
}
resource foundrySearchContributor 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (hasFoundry) {
  name: guid(search.id, foundryProjectPrincipalId, roles.searchServiceContributor)
  scope: search
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchServiceContributor)
    principalId: foundryProjectPrincipalId
    principalType: 'ServicePrincipal'
  }
}
resource foundryOpenAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (hasFoundry) {
  name: guid(openai.id, foundryProjectPrincipalId, roles.cognitiveServicesOpenAIUser)
  scope: openai
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.cognitiveServicesOpenAIUser)
    principalId: foundryProjectPrincipalId
    principalType: 'ServicePrincipal'
  }
}

// The Function MI invokes the agents server-side (the UI backend). "Azure AI
// User" on the project is the data-plane role for creating threads/runs.
resource foundryAccount 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = if (hasFoundry) {
  name: empty(foundryAccountName) ? 'placeholder' : foundryAccountName
}
resource foundryProject 'Microsoft.CognitiveServices/accounts/projects@2025-04-01-preview' existing = if (hasFoundry) {
  parent: foundryAccount
  name: empty(foundryProjectName) ? 'placeholder' : foundryProjectName
}
resource fnAzureAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (hasFoundry) {
  name: guid(foundryProject.id, functionPrincipalId, roles.azureAiUser)
  scope: foundryProject
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.azureAiUser)
    principalId: functionPrincipalId
    principalType: 'ServicePrincipal'
  }
}

