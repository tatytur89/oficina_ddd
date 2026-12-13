terraform {
  required_version = ">= 1.17.1, < 2.0.0"
  backend "s3" {}
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.0" }
  }
}
provider "aws" { region = var.region }
variable "region" { type = string }
variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment must be dev or prod."
  }
}
variable "private_subnet_ids" {
  type = list(string)
  validation {
    condition     = length(toset(var.private_subnet_ids)) >= 2 && alltrue([for id in var.private_subnet_ids : can(regex("^subnet-[0-9a-f]+$", id))])
    error_message = "Provide at least two existing private subnet IDs."
  }
}
variable "authentication_security_group_id" {
  type = string
  validation {
    condition     = can(regex("^sg-[0-9a-f]+$", var.authentication_security_group_id))
    error_message = "Provide the existing platform authentication security group."
  }
}
variable "secret_arn" {
  type = string
  validation {
    condition     = can(regex("^arn:aws:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[A-Za-z0-9/_+=.@-]+$", var.secret_arn))
    error_message = "Provide an existing Secrets Manager secret ARN."
  }
}
variable "kms_key_arn" {
  type    = string
  default = null
  validation {
    condition     = var.kms_key_arn == null ? true : can(regex("^arn:aws:kms:[a-z0-9-]+:[0-9]{12}:key/[0-9a-f-]+$", var.kms_key_arn))
    error_message = "Use an existing customer-managed KMS key ARN or null."
  }
}
variable "artifact_jar" { type = string }
variable "artifact_sha256" {
  type = string
  validation {
    condition     = can(regex("^[0-9a-f]{64}$", var.artifact_sha256))
    error_message = "Provide the SHA256 of the tested JAR bytes."
  }
}
variable "source_commit" {
  type = string
  validation {
    condition     = can(regex("^[0-9a-f]{40}$", var.source_commit))
    error_message = "Provide the full tested source Git commit."
  }
}
variable "layer_arns" {
  type        = list(string)
  default     = []
  description = "Existing public CA bundle layer if required by JDBC sslrootcert. Never include signing keys."
}
variable "reserved_concurrency" {
  type    = number
  default = 5
  validation {
    condition     = var.reserved_concurrency >= 1 && var.reserved_concurrency <= 50 && floor(var.reserved_concurrency) == var.reserved_concurrency
    error_message = "Concurrency must be an integer from 1 to 50."
  }
}
locals {
  name   = "oficina-auth-${var.environment}"
  issuer = var.environment == "dev" ? "urn:oficina:auth:homologacao" : "urn:oficina:auth:producao"
  tags   = { Project = "oficina-fase3", Environment = var.environment, SourceCommit = var.source_commit }
}
data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}
data "aws_subnet" "private" {
  for_each = toset(var.private_subnet_ids)
  id       = each.value
}
data "aws_security_group" "authentication" {
  id = var.authentication_security_group_id
}
resource "aws_cloudwatch_log_group" "function" {
  name              = "/aws/lambda/${local.name}"
  retention_in_days = 14
  tags              = local.tags
}
resource "aws_iam_role" "function" {
  name               = "${local.name}-execution"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }] })
  tags               = local.tags
}
resource "aws_iam_role_policy" "function" {
  name = "runtime-minimum"
  role = aws_iam_role.function.id
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = var.secret_arn },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.function.arn}:*" },
    { Effect = "Allow", Action = ["ec2:CreateNetworkInterface", "ec2:DescribeNetworkInterfaces", "ec2:DescribeSubnets", "ec2:DeleteNetworkInterface", "ec2:AssignPrivateIpAddresses", "ec2:UnassignPrivateIpAddresses"], Resource = "*" },
    { Effect = "Deny", Action = ["ec2:CreateNetworkInterface", "ec2:DeleteNetworkInterface", "ec2:AssignPrivateIpAddresses", "ec2:UnassignPrivateIpAddresses"], Resource = "*", Condition = { ArnEquals = { "lambda:SourceFunctionArn" = "arn:${data.aws_partition.current.partition}:lambda:${var.region}:${data.aws_caller_identity.current.account_id}:function:${local.name}" } } }
    ], var.kms_key_arn == null ? [] : [
    { Effect = "Allow", Action = ["kms:Decrypt"], Resource = var.kms_key_arn, Condition = { StringEquals = { "kms:ViaService" = "secretsmanager.${var.region}.amazonaws.com", "kms:EncryptionContext:SecretARN" = var.secret_arn } } }
  ]) })
}
resource "aws_lambda_function" "auth" {
  function_name                  = local.name
  description                    = "Auth release ${var.source_commit}"
  role                           = aws_iam_role.function.arn
  runtime                        = "java21"
  architectures                  = ["x86_64"]
  handler                        = "br.com.fiap.auth.adapters.lambda.LambdaHandler::handleRequest"
  filename                       = var.artifact_jar
  source_code_hash               = filebase64sha256(var.artifact_jar)
  publish                        = true
  timeout                        = 20
  memory_size                    = 512
  reserved_concurrent_executions = var.reserved_concurrency
  layers                         = var.layer_arns
  vpc_config {
    subnet_ids         = var.private_subnet_ids
    security_group_ids = [var.authentication_security_group_id]
  }
  environment {
    variables = { AUTH_SECRET_ARN = var.secret_arn, AUTH_EXPECTED_ISSUER = local.issuer, APP_COMMIT_SHA = var.source_commit, JAVA_TOOL_OPTIONS = "-Duser.timezone=UTC" }
  }
  lifecycle {
    precondition {
      condition     = alltrue([for subnet in data.aws_subnet.private : subnet.vpc_id == data.aws_security_group.authentication.vpc_id && !subnet.map_public_ip_on_launch])
      error_message = "Private subnets and authentication security group must belong to the same VPC without public IP assignment."
    }
    precondition {
      condition     = filesha256(var.artifact_jar) == var.artifact_sha256
      error_message = "JAR bytes do not match the tested release SHA256."
    }
    precondition {
      condition     = split(":", var.secret_arn)[3] == var.region && split(":", var.secret_arn)[4] == data.aws_caller_identity.current.account_id
      error_message = "Runtime secret must belong to the same AWS region/account."
    }
  }
  depends_on = [aws_iam_role_policy.function]
  tags       = local.tags
}
resource "aws_lambda_alias" "live" {
  name             = "live"
  function_name    = aws_lambda_function.auth.function_name
  function_version = aws_lambda_function.auth.version
}
output "auth_function_name" { value = aws_lambda_function.auth.function_name }
output "auth_function_arn" { value = aws_lambda_function.auth.arn }
output "auth_function_version" { value = aws_lambda_function.auth.version }
output "auth_alias_name" { value = aws_lambda_alias.live.name }
output "auth_alias_arn" { value = aws_lambda_alias.live.arn }
output "auth_invoke_arn" { value = aws_lambda_alias.live.invoke_arn }
output "authentication_security_group_id" { value = var.authentication_security_group_id }
