################################################################################
# FinShield AI — Azure Terraform Outputs
################################################################################

output "resource_group_name" {
  description = "Name of the Azure Resource Group"
  value       = azurerm_resource_group.main.name
}

output "acr_login_server" {
  description = "Azure Container Registry login server URL"
  value       = azurerm_container_registry.main.login_server
}

output "acr_backend_image" {
  description = "Full backend image URL"
  value       = "${azurerm_container_registry.main.login_server}/finshield-backend:latest"
}

output "acr_frontend_image" {
  description = "Full frontend image URL"
  value       = "${azurerm_container_registry.main.login_server}/finshield-frontend:latest"
}

output "aks_cluster_name" {
  description = "AKS cluster name"
  value       = azurerm_kubernetes_cluster.main.name
}

output "aks_kube_config" {
  description = "AKS kubeconfig (sensitive)"
  value       = azurerm_kubernetes_cluster.main.kube_config_raw
  sensitive   = true
}

output "postgres_fqdn" {
  description = "PostgreSQL Flexible Server FQDN"
  value       = azurerm_postgresql_flexible_server.main.fqdn
}

output "postgres_server_name" {
  description = "PostgreSQL server name"
  value       = azurerm_postgresql_flexible_server.main.name
}

output "redis_hostname" {
  description = "Redis cache hostname"
  value       = azurerm_redis_cache.main.hostname
}

output "redis_ssl_port" {
  description = "Redis SSL port"
  value       = azurerm_redis_cache.main.ssl_port
}

output "redis_primary_access_key" {
  description = "Redis primary access key (sensitive)"
  value       = azurerm_redis_cache.main.primary_access_key
  sensitive   = true
}

output "key_vault_uri" {
  description = "Azure Key Vault URI"
  value       = azurerm_key_vault.main.vault_uri
}

output "storage_account_name" {
  description = "ML model artifacts storage account name"
  value       = azurerm_storage_account.ml_models.name
}

output "storage_connection_string" {
  description = "ML model artifacts storage connection string (sensitive)"
  value       = azurerm_storage_account.ml_models.primary_connection_string
  sensitive   = true
}

output "container_app_backend_url" {
  description = "Container Apps backend URL"
  value       = "https://${azurerm_container_app.backend.ingress[0].fqdn}"
}

output "app_insights_instrumentation_key" {
  description = "Application Insights instrumentation key (sensitive)"
  value       = azurerm_application_insights.main.instrumentation_key
  sensitive   = true
}

output "app_insights_connection_string" {
  description = "Application Insights connection string"
  value       = azurerm_application_insights.main.connection_string
  sensitive   = true
}

output "log_analytics_workspace_id" {
  description = "Log Analytics Workspace ID"
  value       = azurerm_log_analytics_workspace.main.id
}
