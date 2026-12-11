output "database_endpoint" {
  value = module.database.db_instance_address
}

output "database_name" {
  value = var.database_name
}

output "database_master_username" {
  value = var.database_username
}

output "database_master_secret_arn" {
  value = module.database.db_instance_master_user_secret_arn
}

output "database_security_group_id" {
  value = aws_security_group.database.id
}
