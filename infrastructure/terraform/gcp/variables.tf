################################################################################
# FinShield AI — GCP Terraform Variables
################################################################################

variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region (e.g. us-central1)"
  type        = string
  default     = "us-central1"
}

variable "environment" {
  description = "Deployment environment (dev / staging / prod)"
  type        = string
  default     = "dev"
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Must be dev, staging, or prod."
  }
}

variable "db_tier" {
  description = "Cloud SQL tier (e.g. db-custom-4-15360 = 4 vCPU, 15 GB RAM)"
  type        = string
  default     = "db-custom-4-15360"
}

variable "db_username" {
  description = "Cloud SQL admin username"
  type        = string
  default     = "finshieldadmin"
}

variable "db_password" {
  description = "Cloud SQL admin password"
  type        = string
  sensitive   = true
}

variable "redis_auth_string" {
  description = "Memorystore Redis AUTH string"
  type        = string
  sensitive   = true
}

variable "jwt_secret" {
  description = "JWT signing secret — generate: openssl rand -hex 32"
  type        = string
  sensitive   = true
}

variable "backend_max_instances" {
  description = "Maximum Cloud Run instances for backend"
  type        = number
  default     = 10
}
