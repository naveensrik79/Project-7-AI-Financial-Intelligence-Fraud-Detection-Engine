################################################################################
# FinShield AI — OpenShift / Kubernetes Terraform Outputs
################################################################################

output "namespace" {
  description = "Kubernetes namespace created for FinShield"
  value       = kubernetes_namespace.finshield.metadata[0].name
}

output "backend_service_name" {
  description = "Backend Kubernetes service name"
  value       = kubernetes_service.backend.metadata[0].name
}

output "frontend_service_name" {
  description = "Frontend Kubernetes service name"
  value       = kubernetes_service.frontend.metadata[0].name
}

output "ingress_host" {
  description = "Ingress hostname for the FinShield application"
  value       = "finshield-${var.environment}.apps.${var.cluster_domain}"
}

output "ingress_url" {
  description = "Full HTTPS URL for the FinShield application"
  value       = "https://finshield-${var.environment}.apps.${var.cluster_domain}"
}

output "backend_hpa_name" {
  description = "Backend HorizontalPodAutoscaler name"
  value       = kubernetes_horizontal_pod_autoscaler_v2.backend.metadata[0].name
}

output "ml_models_pvc_name" {
  description = "PersistentVolumeClaim name for ML model artifacts"
  value       = kubernetes_persistent_volume_claim.ml_models.metadata[0].name
}

output "service_account_name" {
  description = "Backend service account name"
  value       = kubernetes_service_account.backend.metadata[0].name
}
