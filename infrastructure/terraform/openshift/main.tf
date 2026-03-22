################################################################################
# FinShield AI — OpenShift / Kubernetes Infrastructure (Terraform)
# Provider: kubernetes ~> 2.35  helm ~> 2.16  |  Terraform >= 1.9.0
# Resources: Namespace, RBAC, Secrets, ConfigMap, PVC,
#            Deployments (backend + frontend), Services, Ingress/Route,
#            HPA, NetworkPolicy, PodDisruptionBudget, ServiceAccount
################################################################################

terraform {
  required_version = ">= 1.9.0"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.35"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.16"
    }
  }
}

provider "kubernetes" {
  host                   = var.cluster_api_url
  token                  = var.cluster_token
  cluster_ca_certificate = base64decode(var.cluster_ca_cert_base64)
  insecure               = false
}

provider "helm" {
  kubernetes {
    host                   = var.cluster_api_url
    token                  = var.cluster_token
    cluster_ca_certificate = base64decode(var.cluster_ca_cert_base64)
  }
}

locals {
  ns          = "finshield-${var.environment}"
  app_labels  = { app = "finshield", environment = var.environment, managed_by = "terraform" }
}

# ─── Namespace ────────────────────────────────────────────────────────────────
resource "kubernetes_namespace" "finshield" {
  metadata {
    name   = local.ns
    labels = local.app_labels
    annotations = {
      "openshift.io/display-name" = "FinShield AI — ${var.environment}"
    }
  }
}

# Namespace resource quota
resource "kubernetes_resource_quota" "main" {
  metadata {
    name      = "finshield-quota"
    namespace = kubernetes_namespace.finshield.metadata[0].name
  }
  spec {
    hard = {
      "requests.cpu"    = "8"
      "requests.memory" = "16Gi"
      "limits.cpu"      = "16"
      "limits.memory"   = "32Gi"
      "pods"            = "50"
      "services"        = "20"
    }
  }
}

# Container limit range
resource "kubernetes_limit_range" "main" {
  metadata {
    name      = "finshield-limits"
    namespace = kubernetes_namespace.finshield.metadata[0].name
  }
  spec {
    limit {
      type = "Container"
      default = {
        cpu    = "500m"
        memory = "512Mi"
      }
      default_request = {
        cpu    = "100m"
        memory = "128Mi"
      }
    }
    limit {
      type = "Pod"
      max = {
        cpu    = "4"
        memory = "8Gi"
      }
    }
  }
}

# ─── Service Account ──────────────────────────────────────────────────────────
resource "kubernetes_service_account" "backend" {
  metadata {
    name      = "finshield-backend-sa"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = local.app_labels
    annotations = {
      "app.kubernetes.io/name" = "finshield-backend"
    }
  }
  automount_service_account_token = false
}

# ─── ConfigMap ────────────────────────────────────────────────────────────────
resource "kubernetes_config_map" "app_config" {
  metadata {
    name      = "finshield-config"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = local.app_labels
  }
  data = {
    ENVIRONMENT           = var.environment
    PORT                  = "8000"
    LOG_LEVEL             = var.environment == "prod" ? "WARNING" : "INFO"
    ML_ONNX_CACHE_DIR     = "/app/models"
    CORS_ORIGINS          = "https://finshield-${var.environment}.apps.${var.cluster_domain}"
    ACCESS_TOKEN_EXPIRE_MINUTES  = "15"
    REFRESH_TOKEN_EXPIRE_DAYS    = "7"
  }
}

# ─── Secrets ──────────────────────────────────────────────────────────────────
resource "kubernetes_secret" "app_secrets" {
  metadata {
    name      = "finshield-secrets"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = local.app_labels
  }
  type = "Opaque"
  data = {
    DATABASE_URL = var.database_url
    REDIS_URL    = var.redis_url
    JWT_SECRET   = var.jwt_secret
  }
}

# ─── PersistentVolumeClaim — ML models ────────────────────────────────────────
resource "kubernetes_persistent_volume_claim" "ml_models" {
  metadata {
    name      = "finshield-models-pvc"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = local.app_labels
  }
  spec {
    access_modes       = ["ReadWriteMany"]
    storage_class_name = var.storage_class_name
    resources {
      requests = { storage = "10Gi" }
    }
  }
  wait_until_bound = false
}

# ─── Backend Deployment ───────────────────────────────────────────────────────
resource "kubernetes_deployment" "backend" {
  metadata {
    name      = "finshield-backend"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = merge(local.app_labels, { component = "backend" })
  }

  spec {
    replicas = var.backend_replicas

    strategy {
      type = "RollingUpdate"
      rolling_update {
        max_surge       = "1"
        max_unavailable = "0"
      }
    }

    selector {
      match_labels = { app = "finshield", component = "backend" }
    }

    template {
      metadata {
        labels = merge(local.app_labels, { component = "backend" })
        annotations = {
          "prometheus.io/scrape" = "true"
          "prometheus.io/port"   = "8000"
          "prometheus.io/path"   = "/metrics"
        }
      }

      spec {
        service_account_name            = kubernetes_service_account.backend.metadata[0].name
        automount_service_account_token = false

        security_context {
          run_as_non_root = true
          run_as_user     = 1001
          run_as_group    = 1001
          fs_group        = 1001
          seccomp_profile { type = "RuntimeDefault" }
        }

        container {
          name  = "backend"
          image = var.backend_image

          security_context {
            allow_privilege_escalation = false
            read_only_root_filesystem  = false
            capabilities { drop = ["ALL"] }
          }

          port { container_port = 8000; protocol = "TCP" }

          resources {
            requests = { cpu = "500m"; memory = "512Mi" }
            limits   = { cpu = "2";    memory = "2Gi"   }
          }

          env_from {
            config_map_ref { name = kubernetes_config_map.app_config.metadata[0].name }
          }

          env {
            name = "DATABASE_URL"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.app_secrets.metadata[0].name
                key  = "DATABASE_URL"
              }
            }
          }
          env {
            name = "REDIS_URL"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.app_secrets.metadata[0].name
                key  = "REDIS_URL"
              }
            }
          }
          env {
            name = "JWT_SECRET"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.app_secrets.metadata[0].name
                key  = "JWT_SECRET"
              }
            }
          }

          volume_mount {
            name       = "ml-models"
            mount_path = "/app/models"
          }

          liveness_probe {
            http_get { path = "/health"; port = 8000 }
            initial_delay_seconds = 30
            period_seconds        = 30
            failure_threshold     = 3
            timeout_seconds       = 10
          }

          readiness_probe {
            http_get { path = "/health"; port = 8000 }
            initial_delay_seconds = 5
            period_seconds        = 10
            failure_threshold     = 3
            timeout_seconds       = 5
          }

          startup_probe {
            http_get { path = "/health"; port = 8000 }
            initial_delay_seconds = 15
            period_seconds        = 5
            failure_threshold     = 18
          }
        }

        volume {
          name = "ml-models"
          persistent_volume_claim {
            claim_name = kubernetes_persistent_volume_claim.ml_models.metadata[0].name
          }
        }

        topology_spread_constraint {
          max_skew           = 1
          topology_key       = "kubernetes.io/hostname"
          when_unsatisfiable = "DoNotSchedule"
          label_selector {
            match_labels = { app = "finshield", component = "backend" }
          }
        }
      }
    }
  }

  depends_on = [kubernetes_namespace.finshield]
}

# ─── Frontend Deployment ──────────────────────────────────────────────────────
resource "kubernetes_deployment" "frontend" {
  metadata {
    name      = "finshield-frontend"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = merge(local.app_labels, { component = "frontend" })
  }

  spec {
    replicas = var.frontend_replicas

    strategy {
      type = "RollingUpdate"
      rolling_update { max_surge = "1"; max_unavailable = "0" }
    }

    selector {
      match_labels = { app = "finshield", component = "frontend" }
    }

    template {
      metadata {
        labels = merge(local.app_labels, { component = "frontend" })
      }

      spec {
        security_context {
          run_as_non_root = true
          run_as_user     = 1001
          run_as_group    = 1001
        }

        container {
          name  = "frontend"
          image = var.frontend_image

          security_context {
            allow_privilege_escalation = false
            capabilities { drop = ["ALL"] }
          }

          port { container_port = 3001; protocol = "TCP" }

          resources {
            requests = { cpu = "250m"; memory = "256Mi" }
            limits   = { cpu = "1";    memory = "512Mi" }
          }

          env {
            name  = "NEXT_PUBLIC_API_URL"
            value = "https://finshield-${var.environment}.apps.${var.cluster_domain}/api/v1"
          }
          env {
            name  = "NODE_ENV"
            value = "production"
          }

          liveness_probe {
            http_get { path = "/"; port = 3001 }
            initial_delay_seconds = 15
            period_seconds        = 30
            failure_threshold     = 3
          }

          readiness_probe {
            http_get { path = "/"; port = 3001 }
            initial_delay_seconds = 5
            period_seconds        = 10
          }
        }
      }
    }
  }

  depends_on = [kubernetes_namespace.finshield]
}

# ─── Services ─────────────────────────────────────────────────────────────────
resource "kubernetes_service" "backend" {
  metadata {
    name      = "finshield-backend"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = merge(local.app_labels, { component = "backend" })
  }
  spec {
    selector = { app = "finshield", component = "backend" }
    port {
      name        = "http"
      port        = 8000
      target_port = 8000
      protocol    = "TCP"
    }
    type = "ClusterIP"
  }
}

resource "kubernetes_service" "frontend" {
  metadata {
    name      = "finshield-frontend"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = merge(local.app_labels, { component = "frontend" })
  }
  spec {
    selector = { app = "finshield", component = "frontend" }
    port {
      name        = "http"
      port        = 3001
      target_port = 3001
      protocol    = "TCP"
    }
    type = "ClusterIP"
  }
}

# ─── Ingress (works on both K8s and OpenShift with ingress-nginx) ─────────────
resource "kubernetes_ingress_v1" "main" {
  metadata {
    name      = "finshield-ingress"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = local.app_labels
    annotations = {
      "nginx.ingress.kubernetes.io/proxy-body-size"         = "50m"
      "nginx.ingress.kubernetes.io/proxy-read-timeout"      = "120"
      "nginx.ingress.kubernetes.io/proxy-send-timeout"      = "120"
      "nginx.ingress.kubernetes.io/use-regex"               = "true"
      "nginx.ingress.kubernetes.io/rewrite-target"          = "/$2"
    }
  }
  spec {
    ingress_class_name = "nginx"
    tls {
      hosts       = ["finshield-${var.environment}.apps.${var.cluster_domain}"]
      secret_name = "finshield-tls"
    }
    rule {
      host = "finshield-${var.environment}.apps.${var.cluster_domain}"
      http {
        path {
          path      = "/api(/|$)(.*)"
          path_type = "Prefix"
          backend {
            service {
              name = kubernetes_service.backend.metadata[0].name
              port { number = 8000 }
            }
          }
        }
        path {
          path      = "/()(.*)"
          path_type = "Prefix"
          backend {
            service {
              name = kubernetes_service.frontend.metadata[0].name
              port { number = 3001 }
            }
          }
        }
      }
    }
  }
}

# ─── HorizontalPodAutoscaler — Backend ────────────────────────────────────────
resource "kubernetes_horizontal_pod_autoscaler_v2" "backend" {
  metadata {
    name      = "finshield-backend-hpa"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = local.app_labels
  }
  spec {
    scale_target_ref {
      api_version = "apps/v1"
      kind        = "Deployment"
      name        = kubernetes_deployment.backend.metadata[0].name
    }
    min_replicas = var.backend_replicas
    max_replicas = var.backend_max_replicas

    metric {
      type = "Resource"
      resource {
        name = "cpu"
        target {
          type                = "Utilization"
          average_utilization = 70
        }
      }
    }
    metric {
      type = "Resource"
      resource {
        name = "memory"
        target {
          type                = "Utilization"
          average_utilization = 80
        }
      }
    }

    behavior {
      scale_up {
        stabilization_window_seconds = 60
        select_policy                = "Max"
        policy { type = "Pods"; value = 2; period_seconds = 60 }
      }
      scale_down {
        stabilization_window_seconds = 300
        select_policy                = "Min"
        policy { type = "Pods"; value = 1; period_seconds = 120 }
      }
    }
  }
}

# ─── PodDisruptionBudget ──────────────────────────────────────────────────────
resource "kubernetes_pod_disruption_budget_v1" "backend" {
  metadata {
    name      = "finshield-backend-pdb"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = local.app_labels
  }
  spec {
    min_available = "1"
    selector {
      match_labels = { app = "finshield", component = "backend" }
    }
  }
}

# ─── NetworkPolicy ────────────────────────────────────────────────────────────
resource "kubernetes_network_policy" "backend" {
  metadata {
    name      = "finshield-backend-netpol"
    namespace = kubernetes_namespace.finshield.metadata[0].name
    labels    = local.app_labels
  }
  spec {
    pod_selector {
      match_labels = { app = "finshield", component = "backend" }
    }
    policy_types = ["Ingress", "Egress"]

    ingress {
      from {
        pod_selector {
          match_labels = { app = "finshield", component = "frontend" }
        }
      }
      from {
        namespace_selector {
          match_labels = { "kubernetes.io/metadata.name" = "ingress-nginx" }
        }
      }
      ports { port = "8000"; protocol = "TCP" }
    }

    egress {
      # Allow DNS
      ports { port = "53"; protocol = "UDP" }
      ports { port = "53"; protocol = "TCP" }
    }
    egress {
      # Allow HTTPS to external APIs
      ports { port = "443"; protocol = "TCP" }
    }
    egress {
      # Allow PostgreSQL
      ports { port = "5432"; protocol = "TCP" }
    }
    egress {
      # Allow Redis
      ports { port = "6379"; protocol = "TCP" }
    }
  }
}
