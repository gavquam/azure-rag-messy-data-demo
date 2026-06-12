// =============================================================================
// foundry.bicep  -  Azure AI Foundry account + project for the MANAGED-AGENT
// consumption pattern (Capability 1, the no-Copilot-Studio-license path).
//
// This provisions a "Basic" Foundry Agent Service setup:
//   - A Foundry resource (Cognitive Services kind=AIServices, project mgmt on).
//   - A Foundry project (where the agent + threads live; threads are
//     Microsoft-managed in Basic setup, so no Cosmos DB is required).
//   - A project CONNECTION to the EXISTING Azure AI Search service so the
//     agent's built-in Azure AI Search tool can ground on `supplychain-index`.
//   - A project CONNECTION to the EXISTING Azure OpenAI account (so other tools
//     can reuse it), PLUS a cheap chat-model deployment ON the Foundry account
//     itself — the Agent Service resolves an agent's model against the account's
//     own deployments, not a connected AOAI account, so the agents need a local
//     deployment of the mini model (one small deployment).
//
// All connections use AAD (Entra) auth via the project's managed identity, so
// the keyless story is preserved. The only inbound credential anywhere in the
// PoC remains the Function key (used by the agent's /ask OpenAPI tool, wired in
// the postdeploy hook - see scripts/setup-foundry-agent.*).
//
// The OPERATOR is granted Azure AI Developer + Foundry User on the project here
// (project-scope assignments live with the project resource); the project
// managed-identity grants on the shared Search + OpenAI resources live in
// rbac.bicep alongside every other shared-resource grant.
// =============================================================================
param location string
param tags object
param accountName string
param projectName string
param projectDisplayName string = 'Supply Chain Foundry Project'

@description('Existing Azure AI Search service name (connection target for the AI Search tool).')
param searchServiceName string
@description('Existing Azure AI Search endpoint (https://...).')
param searchEndpoint string

@description('Existing Azure OpenAI account name (connection target so the agent reuses deployed models).')
param openAiAccountName string
@description('Existing Azure OpenAI endpoint (https://...).')
param openAiEndpoint string

@description('Deployment NAME the agents reference as their model. Must exist ON the Foundry account (the Agent Service resolves models against the account, not connected AOAI), so it is deployed here too.')
param chatMiniDeploymentName string
@description('Cheap chat model name for the agents (mirrors the Azure OpenAI deployment).')
param chatMiniModelName string
@description('Cheap chat model version.')
param chatMiniModelVersion string
@description('Capacity (K TPM) for the Foundry-account chat-mini deployment.')
param chatMiniCapacity int = 20

@description('Object ID of the deploying operator. Granted Azure AI Developer + Foundry User on the project so the postdeploy hook can read connections and create the agents + function-key connection.')
param operatorPrincipalId string
@allowed([ 'User', 'ServicePrincipal' ])
param operatorPrincipalType string = 'User'

// --- Existing shared resources (for connection metadata / resource IDs) ------
resource search 'Microsoft.Search/searchServices@2024-06-01-preview' existing = {
  name: searchServiceName
}
resource openai 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = {
  name: openAiAccountName
}

// --- Foundry resource (AIServices, multi-service, project management on) -----
resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' = {
  name: accountName
  location: location
  tags: tags
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    // Required for the unified Foundry project + Agent Service experience.
    allowProjectManagement: true
    customSubDomainName: accountName
    publicNetworkAccess: 'Enabled'
    // Keyless: agent/data-plane callers use Entra ID + RBAC, not account keys.
    disableLocalAuth: true
    networkAcls: {
      defaultAction: 'Allow'
    }
  }
}

// --- Chat model deployment ON the Foundry account ----------------------------
// The Agent Service resolves an agent's model against the account's OWN
// deployments, NOT a connected Azure OpenAI account. So the cheap chat model the
// agents use must be deployed here too (mirrors the Azure OpenAI deployment).
resource chatMiniDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = {
  parent: account
  name: chatMiniDeploymentName
  sku: {
    name: 'Standard'
    capacity: chatMiniCapacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: chatMiniModelName
      version: chatMiniModelVersion
    }
  }
}

// --- Foundry project ---------------------------------------------------------
resource project 'Microsoft.CognitiveServices/accounts/projects@2025-04-01-preview' = {
  parent: account
  name: projectName
  location: location
  tags: tags
  identity: { type: 'SystemAssigned' }
  properties: {
    displayName: projectDisplayName
    description: 'Managed agent grounded on the shared supplychain-index (same index the API uses).'
  }
}

// --- Connection: Azure AI Search (AAD) ---------------------------------------
// Lets the agent's built-in Azure AI Search tool query the existing index.
resource searchConnection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-04-01-preview' = {
  parent: project
  name: '${searchServiceName}-conn'
  properties: {
    category: 'CognitiveSearch'
    target: searchEndpoint
    authType: 'AAD'
    isSharedToAll: true
    metadata: {
      ApiType: 'Azure'
      ResourceId: search.id
      Location: search.location
    }
  }
}

// --- Connection: Azure OpenAI (AAD) ------------------------------------------
// Reuses the already-deployed gpt-4.1 / gpt-4.1-mini models -> no new quota.
resource openAiConnection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-04-01-preview' = {
  parent: project
  name: '${openAiAccountName}-conn'
  properties: {
    category: 'AzureOpenAI'
    target: openAiEndpoint
    authType: 'AAD'
    isSharedToAll: true
    metadata: {
      ApiType: 'Azure'
      ResourceId: openai.id
      Location: openai.location
    }
  }
}

// --- Operator RBAC on the project (project-scope assignment) ------------------
// Azure AI Developer: create/update agents post-deploy.
var azureAiDeveloperRoleId = '64702f94-c441-49e6-a78b-ef80e0188fee'
resource operatorAiDeveloper 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(project.id, operatorPrincipalId, azureAiDeveloperRoleId)
  scope: project
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', azureAiDeveloperRoleId)
    principalId: operatorPrincipalId
    principalType: operatorPrincipalType
  }
}

// Foundry User (formerly "Azure AI User"): grants the data action
// `Microsoft.CognitiveServices/accounts/AIServices/connections/read` that the
// postdeploy hook (setup_agent.py) needs to resolve the Search/OpenAI connections
// before building the agents. Azure AI Developer alone does NOT include this, so
// without this grant the agent-creation step fails with PermissionDenied. The
// connections data action lives in the account namespace, so this must be granted
// at the ACCOUNT scope (it inherits down to the project).
var foundryUserRoleId = '53ca6127-db72-4b80-b1b0-d745d6d5456d'
resource operatorFoundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(account.id, operatorPrincipalId, foundryUserRoleId)
  scope: account
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', foundryUserRoleId)
    principalId: operatorPrincipalId
    principalType: operatorPrincipalType
  }
}

output accountName string = account.name
output projectName string = project.name
output projectPrincipalId string = project.identity.principalId
// Data-plane endpoint used by the Agents SDK (azure-ai-projects / azure-ai-agents).
output projectEndpoint string = 'https://${account.name}.services.ai.azure.com/api/projects/${project.name}'
output searchConnectionName string = searchConnection.name
output openAiConnectionName string = openAiConnection.name
