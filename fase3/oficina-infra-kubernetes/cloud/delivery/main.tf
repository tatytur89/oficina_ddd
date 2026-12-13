terraform {
  required_version = ">= 1.17.1, < 2.0.0"
  backend "s3" {}
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.0" }
  }
}
provider "aws" { region = var.aws_region }
variable "aws_region" { type = string }
variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "Use dev or prod."
  }
}
variable "project_name" {
  type    = string
  default = "oficina-ddd"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,29}$", var.project_name))
    error_message = "Project prefix must be lowercase, bounded and contain no wildcards."
  }
}
variable "cluster_name" {
  type = string
  validation {
    condition     = can(regex("^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$", var.cluster_name))
    error_message = "Supply one existing EKS cluster name, without wildcards."
  }
}
variable "github_repository" {
  type    = string
  default = "tatytur89/oficina_ddd"
  validation {
    condition     = can(regex("^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$", var.github_repository))
    error_message = "Use one explicit GitHub owner/repository; wildcards and extra path segments are forbidden."
  }
}
variable "oidc_subject" {
  type        = string
  description = "Exact owner-confirmed GitHub OIDC subject, legacy names or immutable owner/repository IDs. Never a JWT."
  validation {
    condition     = var.oidc_subject == "repo:${var.github_repository}:environment:oficina-cloud-${var.environment}" || (can(regex("^repo:[A-Za-z0-9][A-Za-z0-9-]{0,38}@[1-9][0-9]*/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}@[1-9][0-9]*:environment:oficina-cloud-(dev|prod)$", var.oidc_subject)) && replace(var.oidc_subject, "/@[0-9]+/", "") == "repo:${var.github_repository}:environment:oficina-cloud-${var.environment}")
    error_message = "Subject must exactly match the approved repository and environment, optionally with both immutable numeric IDs."
  }
}
variable "github_oidc_provider_arn" {
  type = string
  validation {
    condition     = can(regex("^arn:aws:iam::[0-9]{12}:oidc-provider/token.actions.githubusercontent.com$", var.github_oidc_provider_arn))
    error_message = "Supply the existing GitHub Actions OIDC provider ARN."
  }
}
locals {
  name               = "${var.project_name}-${var.environment}"
  namespace          = "oficina-${var.environment}"
  github_environment = "oficina-cloud-${var.environment}"
  tags               = { Project = var.project_name, Environment = var.environment, ManagedBy = "Terraform" }
}
data "aws_caller_identity" "current" {}
data "aws_eks_cluster" "existing" { name = var.cluster_name }
data "aws_iam_openid_connect_provider" "github" { arn = var.github_oidc_provider_arn }
resource "aws_ecr_repository" "api" {
  name                 = "${local.name}/oficina-api"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false
  image_scanning_configuration { scan_on_push = true }
  encryption_configuration { encryption_type = "AES256" }
  tags = local.tags
}
resource "aws_iam_role" "deployment" {
  name                 = "${local.name}-github-api-deploy"
  max_session_duration = 3600
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Allow", Principal = { Federated = var.github_oidc_provider_arn }, Action = "sts:AssumeRoleWithWebIdentity",
    Condition = { StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com", "token.actions.githubusercontent.com:sub" = var.oidc_subject } }
  }] })
  lifecycle {
    precondition {
      condition     = split(":", var.github_oidc_provider_arn)[4] == data.aws_caller_identity.current.account_id && (data.aws_iam_openid_connect_provider.github.url == "token.actions.githubusercontent.com" || data.aws_iam_openid_connect_provider.github.url == "https://token.actions.githubusercontent.com") && contains(data.aws_iam_openid_connect_provider.github.client_id_list, "sts.amazonaws.com")
      error_message = "Existing OIDC provider must be the GitHub URL/audience in the deployment account."
    }
    precondition {
      condition     = var.cluster_name == local.name && data.aws_eks_cluster.existing.arn == "arn:aws:eks:${var.aws_region}:${data.aws_caller_identity.current.account_id}:cluster/${var.cluster_name}" && contains(["API", "API_AND_CONFIG_MAP"], data.aws_eks_cluster.existing.access_config[0].authentication_mode)
      error_message = "Use an existing cluster in this region/account with EKS access entries enabled."
    }
  }
  tags = local.tags
}
resource "aws_iam_role_policy" "deployment" {
  name = "api-release-only"
  role = aws_iam_role.deployment.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
    { Effect = "Allow", Action = ["ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:DescribeImages"], Resource = aws_ecr_repository.api.arn },
    { Effect = "Allow", Action = ["eks:DescribeCluster"], Resource = data.aws_eks_cluster.existing.arn }
  ] })
}
resource "aws_eks_access_entry" "deployment" {
  cluster_name  = var.cluster_name
  principal_arn = aws_iam_role.deployment.arn
  type          = "STANDARD"
  tags          = local.tags
}
resource "aws_eks_access_policy_association" "deployment" {
  cluster_name  = aws_eks_access_entry.deployment.cluster_name
  principal_arn = aws_iam_role.deployment.arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSAdminPolicy"
  access_scope {
    type       = "namespace"
    namespaces = [local.namespace]
  }
}
output "deployment_role_arn" { value = aws_iam_role.deployment.arn }
output "ecr_repository_url" { value = aws_ecr_repository.api.repository_url }
output "ecr_repository_name" { value = aws_ecr_repository.api.name }
output "ecr_registry" { value = split("/", aws_ecr_repository.api.repository_url)[0] }
output "aws_region" { value = var.aws_region }
output "cluster_name" { value = var.cluster_name }
output "namespace" { value = local.namespace }
output "github_environment" { value = local.github_environment }
output "oidc_subject" { value = var.oidc_subject }
