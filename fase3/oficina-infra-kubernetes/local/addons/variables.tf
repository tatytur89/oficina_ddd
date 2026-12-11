variable "kubeconfig_path" {
  type        = string
  description = "Kubeconfig exclusivo do cluster kind local jÃ¡ criado."
}

variable "context" {
  type    = string
  default = "kind-oficina-local-fase3"
  validation {
    condition     = can(regex("^kind-oficina-local(-[a-z0-9]+)*$", var.context))
    error_message = "Escolha um contexto kind do laboratÃ³rio oficina-local."
  }
}
