output "aws_region" {
  value = var.aws_region
}

output "environment" {
  value = var.environment
}

output "vpc_id" {
  value = module.vpc.vpc_id
}

output "private_subnet_ids" {
  value = module.vpc.private_subnets
}

output "database_subnet_ids" {
  value = module.vpc.database_subnets
}

output "public_subnet_ids" {
  value = module.vpc.public_subnets
}

output "application_security_group_id" {
  value = module.eks.node_security_group_id
}

output "authentication_security_group_id" {
  value = aws_security_group.authentication.id
}

output "cluster_name" {
  value = module.eks.cluster_name
}

output "controller_role_arn" {
  value = aws_iam_role.aws_load_balancer_controller.arn
}
