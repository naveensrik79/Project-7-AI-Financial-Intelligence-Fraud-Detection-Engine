################################################################################
# FinShield AI — Azure Terraform Variables
################################################################################

variable "subscription_id" {
  description = "Azure subscription ID"
  type        = string
}

variable "location" {
  description = "Azure region for all resources"
  type        = string
  default     = "eastus"
}

variable "environment" {
  description = "Deployment environment (dev / staging / prod)"
  type        = string
  default     = "dev"
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging, or prod."
  }
}

variable "tags" {
  description = "Additional resource tags"
  type        = map(string)
  default     = {}
}

# ─── AKS ──────────────────────────────────────────────────────────────────────

variable "aks_kubernetes_version" {
  description = "Kubernetes version for AKS cluster (e.g. 1.31)"
  type        = string
  default     = "1.31"
}

# ─── Database ─────────────────────────────────────────────────────────────────

variable "db_admin_username" {
  description = "PostgreSQL administrator login username"
  type        = string
  default     = "finshieldadmin"
}

variable "db_admin_password" {
  description = "PostgreSQL administrator password (min 8 chars, complexity required)"
  type        = string
  sensitive   = true
}

variable "postgres_sku" {
  description = "PostgreSQL Flexible Server SKU (e.g. Standard_D4ds_v5)"
  type        = string
  default     = "Standard_D4ds_v5"
}

# ─── Application secrets ──────────────────────────────────────────────────────

variable "jwt_secret" {
  description = "JWT signing secret — min 32 chars, generate with: openssl rand -hex 32"
  type        = string
  sensitive   = true
}

# ─── Alerting ─────────────────────────────────────────────────────────────────

variable "ops_email" {
  description = "Email address for operations alerts"
  type        = string
  default     = "ops@finshield.ai"
}
