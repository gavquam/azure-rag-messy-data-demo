// Key Vault in RBAC authorization mode. Provisioned as a best-practice
// placeholder: this PoC stores NO secrets (all auth is Managed Identity + RBAC),
// but a real deployment would put any unavoidable secret here. The operator is
// granted Key Vault Secrets Officer so the pattern is ready to use.
param location string
param tags object
param keyVaultName string
param principalId string
param principalType string

// Key Vault Secrets Officer - manage secret values (for future use only).
var keyVaultSecretsOfficer = 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7'

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: keyVaultName
  location: location
  tags: tags
  properties: {
    sku: { family: 'A', name: 'standard' }
    tenantId: tenant().tenantId
    // RBAC instead of access policies (modern, least-privilege model).
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
    publicNetworkAccess: 'Enabled'
    networkAcls: {
      defaultAction: 'Allow'
      bypass: 'AzureServices'
    }
  }
}

resource operatorSecretsOfficer 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(keyVault.id, principalId, keyVaultSecretsOfficer)
  scope: keyVault
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsOfficer)
    principalId: principalId
    principalType: principalType
  }
}

output vaultUri string = keyVault.properties.vaultUri
output keyVaultName string = keyVault.name
