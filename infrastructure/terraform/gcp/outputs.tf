################################################################################
# FinShield AI — GCP Terraform Outputs
################################################################################

output "backend_registry" {
  description = "Artifact Registry path for backend images"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.backend.repository_id}"
}

output "frontend_registry" {
  description = "Artifact Registry path for frontend images"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.frontend.repository_id}"
}

output "cloud_run_backend_url" {
  description = "Cloud Run backend service URL"
  value       = google_cloud_run_v2_service.backend.uri
}

output "cloud_sql_connection_name" {
  description = "Cloud SQL connection name (project:region:instance)"
  value       = google_sql_database_instance.main.connection_name
}

output "cloud_sql_private_ip" {
  description = "Cloud SQL private IP address"
  value       = google_sql_database_instance.main.private_ip_address
}

output "redis_host" {
  description = "Memorystore Redis host"
  value       = google_redis_instance.main.host
}

output "redis_port" {
  description = "Memorystore Redis port"
  value       = google_redis_instance.main.port
}

output "redis_auth_string" {
  description = "Memorystore Redis AUTH string (sensitive)"
  value       = google_redis_instance.main.auth_string
  sensitive   = true
}

output "gcs_ml_models_bucket" {
  description = "GCS bucket name for ML model artifacts"
  value       = google_storage_bucket.ml_models.name
}

output "backend_service_account_email" {
  description = "Backend service account email"
  value       = google_service_account.backend.email
}

output "vpc_name" {
  description = "VPC network name"
  value       = google_compute_network.main.name
}
