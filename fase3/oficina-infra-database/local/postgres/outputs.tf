output "namespace" { value = var.namespace }
output "service_host" { value = "postgres.${var.namespace}.svc.cluster.local" }
output "service_name" { value = kubernetes_service_v1.postgres.metadata[0].name }
output "secret_name" { value = local.postgres_secret_name }
output "database_name" { value = "oficina_db" }
