locals {
  kubeconfig           = yamldecode(file(pathexpand(var.kubeconfig_path)))
  selected_context     = one([for context in local.kubeconfig.contexts : context.context if context.name == var.context])
  selected_cluster     = one([for cluster in local.kubeconfig.clusters : cluster.cluster if cluster.name == local.selected_context.cluster])
  image                = var.postgres_image
  postgres_secret_name = var.external_secrets ? "postgres-secret" : kubernetes_secret_v1.postgres[0].metadata[0].name
}

# Namespace lifecycle belongs to the application, not to this database root.
data "kubernetes_namespace_v1" "target" {
  metadata { name = var.namespace }
  lifecycle {
    precondition {
      condition     = can(regex("^https://127\\.0\\.0\\.1:[0-9]+$", local.selected_cluster.server))
      error_message = "O contexto escolhido deve apontar para a API kind local em 127.0.0.1."
    }
  }
}

resource "kubernetes_secret_v1" "postgres" {
  count = var.external_secrets ? 0 : 1

  metadata {
    name      = "postgres-secret"
    namespace = data.kubernetes_namespace_v1.target.metadata[0].name
  }
  data = {
    POSTGRES_DB       = "oficina_db"
    POSTGRES_USER     = "oficina_user"
    POSTGRES_PASSWORD = var.database_password
  }
}

resource "kubernetes_service_v1" "postgres" {
  metadata {
    name      = "postgres"
    namespace = var.namespace
  }
  spec {
    cluster_ip = "None"
    selector   = { app = "postgres" }
    port {
      name        = "postgres"
      port        = 5432
      target_port = "postgres"
    }
  }
  depends_on = [data.kubernetes_namespace_v1.target]
}

resource "kubernetes_stateful_set_v1" "postgres" {
  metadata {
    name      = "postgres"
    namespace = var.namespace
  }
  spec {
    service_name = kubernetes_service_v1.postgres.metadata[0].name
    replicas     = 1
    selector { match_labels = { app = "postgres" } }
    persistent_volume_claim_retention_policy {
      when_deleted = "Retain"
      when_scaled  = "Retain"
    }
    template {
      metadata { labels = { app = "postgres" } }
      spec {
        automount_service_account_token  = false
        termination_grace_period_seconds = 30
        container {
          name              = "postgres"
          image             = local.image
          image_pull_policy = "IfNotPresent"
          port {
            name           = "postgres"
            container_port = 5432
          }
          env_from {
            secret_ref { name = local.postgres_secret_name }
          }
          env {
            name  = "PGDATA"
            value = "/var/lib/postgresql/data"
          }
          volume_mount {
            name       = "data"
            mount_path = "/var/lib/postgresql/data"
          }
          resources {
            requests = { cpu = "100m", memory = "128Mi" }
            limits   = { cpu = "500m", memory = "512Mi" }
          }
          startup_probe {
            exec { command = ["sh", "-c", "pg_isready -h 127.0.0.1 -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\""] }
            period_seconds    = 3
            failure_threshold = 60
          }
          readiness_probe {
            exec { command = ["sh", "-c", "pg_isready -h 127.0.0.1 -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\""] }
            period_seconds = 5
          }
          liveness_probe {
            exec { command = ["sh", "-c", "pg_isready -h 127.0.0.1 -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\""] }
            period_seconds    = 10
            failure_threshold = 6
          }
        }
      }
    }
    volume_claim_template {
      metadata { name = "data" }
      spec {
        access_modes = ["ReadWriteOnce"]
        resources { requests = { storage = "1Gi" } }
      }
    }
  }
  timeouts {
    create = "8m"
    update = "8m"
  }
}

