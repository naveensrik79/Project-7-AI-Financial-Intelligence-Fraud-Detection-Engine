################################################################################
# FinShield AI — AWS Terraform Variables
################################################################################

variable "aws_region" {
  description = "AWS region for all resources"
  type        = string
  default     = "us-east-1"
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

variable "db_instance_class" {
  description = "RDS instance class (latest Graviton4 = db.r8g.large)"
  type        = string
  default     = "db.r8g.large"
}

variable "db_name" {
  description = "PostgreSQL database name"
  type        = string
  default     = "finshield"
}

variable "db_username" {
  description = "PostgreSQL admin username"
  type        = string
  default     = "finshieldadmin"
}

variable "db_password" {
  description = "PostgreSQL admin password"
  type        = string
  sensitive   = true
}

variable "redis_node_type" {
  description = "ElastiCache node type (cache.r7g.large = 2vCPU/13GB)"
  type        = string
  default     = "cache.r7g.large"
}

variable "redis_auth_token" {
  description = "Redis AUTH token — min 16 chars"
  type        = string
  sensitive   = true
}

variable "backend_cpu" {
  description = "ECS Fargate CPU units (1024 = 1 vCPU)"
  type        = number
  default     = 1024
}

variable "backend_memory" {
  description = "ECS Fargate memory in MiB"
  type        = number
  default     = 2048
}

variable "backend_desired_count" {
  description = "Initial ECS task count"
  type        = number
  default     = 2
}

variable "backend_max_count" {
  description = "Maximum ECS tasks for auto scaling"
  type        = number
  default     = 10
}

variable "jwt_secret" {
  description = "JWT signing secret — generate: openssl rand -hex 32"
  type        = string
  sensitive   = true
}
