locals {
  name = "${var.project_name}-${var.environment}"
  tags = { Project = var.project_name, Environment = var.environment, ManagedBy = "Terraform" }
}

data "aws_rds_engine_version" "postgres" {
  engine                 = "postgres"
  parameter_group_family = "postgres16"
  version                = "16"
  latest                 = true
}

resource "aws_security_group" "database" {
  name_prefix = "${local.name}-postgres-"
  description = "Allow PostgreSQL only from declared technical security groups"
  vpc_id      = var.vpc_id

  ingress {
    description     = "PostgreSQL from application and authentication groups"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = var.allowed_client_security_group_ids
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = local.tags
}

resource "aws_db_subnet_group" "database" {
  name       = "${local.name}-postgres"
  subnet_ids = var.database_subnet_ids

  tags = local.tags
}

module "database" {
  source  = "terraform-aws-modules/rds/aws"
  version = "6.12.0"

  identifier           = "${local.name}-postgres"
  engine               = "postgres"
  engine_version       = data.aws_rds_engine_version.postgres.version
  family               = "postgres16"
  major_engine_version = "16"
  instance_class       = var.database_instance_class

  allocated_storage     = 20
  max_allocated_storage = 100
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name  = var.database_name
  username = var.database_username
  port     = 5432

  manage_master_user_password = true
  create_db_subnet_group      = false
  db_subnet_group_name        = aws_db_subnet_group.database.name
  vpc_security_group_ids      = [aws_security_group.database.id]
  publicly_accessible         = false

  multi_az                         = var.database_multi_az
  backup_retention_period          = 7
  deletion_protection              = var.database_deletion_protection
  skip_final_snapshot              = var.database_skip_final_snapshot
  final_snapshot_identifier_prefix = "${local.name}-final"
  copy_tags_to_snapshot            = true

  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]

  tags = local.tags
}
