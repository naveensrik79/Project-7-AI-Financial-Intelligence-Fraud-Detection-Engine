################################################################################
# FinShield AI — OpenShift / Kubernetes Terraform Variables
################################################################################

variable "environment" {
  description = "Deployment environment (dev / staging / prod)"
  type        = string
  default     = "dev"
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Must be dev, staging, or prod."
  }
}

# ─── Cluster connection ───────────────────────────────────────────────────────

variable "cluster_api_url" {
  description = "Kubernetes / OpenShift API server URL (e.g. https://api.cluster.example.com:6443)"
  type        = string
}

variable "cluster_token" {
  description = "Service account token with cluster-admin or sufficient RBAC rights"
  type        = string
  sensitive   = true
}

variable "cluster_ca_cert_base64" {
  description = "Base64-encoded cluster CA certificate"
  type        = string
  sensitive   = true
}

variable "cluster_domain" {
  description = "OpenShift / K8s ingress base domain (e.g. apps.ocp4.example.com)"
  type        = string
  default     = "apps.cluster.example.com"
}

# ─── Container images ─────────────────────────────────────────────────────────

variable "backend_image" {
  description = "Fully-qualified backend container image URI (registry/repo:tag)"
  type        = string
}

variable "frontend_image" {
  description = "Fully-qualified frontend container image URI"
  type        = string
}

# ─── Application secrets ──────────────────────────────────────────────────────

variable "database_url" {
  description = "Full DATABASE_URL connection string"
  type        = string
  sensitive   = true
}

variable "redis_url" {
  description = "Full REDIS_URL connection string"
  type        = string
  sensitive   = true
}

variable "jwt_secret" {
  description = "JWT signing secret — generate: openssl rand -hex 32"
  type        = string
  sensitive   = true
}

# ─── Scaling ──────────────────────────────────────────────────────────────────

variable "backend_replicas" {
  description = "Initial / minimum number of backend replicas"
  type        = number
  default     = 2
}

variable "backend_max_replicas" {
  description = "Maximum backend replicas for HPA"
  type        = number
  default     = 10
}

variable "frontend_replicas" {
  description = "Initial number of frontend replicas"
  type        = number
  default     = 2
}

# ─── Storage ──────────────────────────────────────────────────────────────────

variable "storage_class_name" {
  description = "StorageClass for ML models PVC (must support ReadWriteMany, e.g. ocs-storagecluster-cephfs)"
  type        = string
  default     = "ocs-storagecluster-cephfs"
}
