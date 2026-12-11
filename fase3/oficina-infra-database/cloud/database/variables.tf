variable "aws_region" {
  description = "Região AWS onde a infraestrutura será criada."
  type        = string
  default     = "sa-east-1"
}

variable "project_name" {
  description = "Prefixo para os recursos AWS."
  type        = string
  default     = "oficina-ddd"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,29}$", var.project_name))
    error_message = "Use um nome minúsculo iniciado por letra, com até 30 letras, números ou hífens."
  }
}

variable "database_name" {
  description = "Nome do banco PostgreSQL da aplicação."
  type        = string
  default     = "oficina_db"
}

variable "database_username" {
  description = "Usuário administrador do PostgreSQL; a senha é gerenciada pelo RDS no Secrets Manager."
  type        = string
  default     = "oficina_user"
}

variable "database_instance_class" {
  description = "Classe da instância RDS PostgreSQL."
  type        = string
  default     = "db.t4g.micro"
}

variable "database_multi_az" {
  description = "Ativa standby Multi-AZ para o PostgreSQL. Aumenta a disponibilidade e o custo."
  type        = bool
  default     = false
}

variable "database_deletion_protection" {
  description = "Impede que o RDS seja removido acidentalmente."
  type        = bool
  default     = true
}

variable "database_skip_final_snapshot" {
  description = "Não cria snapshot final ao destruir o RDS. Use true em ambientes temporários para evitar custo de armazenamento após o destroy."
  type        = bool
  default     = false
}

variable "environment" {
  description = "Isolated target environment; no shared state between dev and prod."
  type        = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "Use dev or prod."
  }
}

variable "vpc_id" { type = string }
variable "database_subnet_ids" {
  type = list(string)
  validation {
    condition     = length(var.database_subnet_ids) >= 2
    error_message = "Supply platform database subnet IDs in at least two AZs."
  }
}
variable "allowed_client_security_group_ids" {
  type = list(string)
  validation {
    condition     = length(var.allowed_client_security_group_ids) > 0
    error_message = "Supply the application and authentication security group IDs."
  }
}
