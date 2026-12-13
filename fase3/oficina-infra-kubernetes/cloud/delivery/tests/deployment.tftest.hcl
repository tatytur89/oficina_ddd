mock_provider "aws" {
  override_during = plan
  mock_data "aws_caller_identity" { defaults = { account_id = "111111111111" } }
  mock_data "aws_eks_cluster" { defaults = { arn = "arn:aws:eks:us-east-1:111111111111:cluster/oficina-ddd-dev", access_config = [{ authentication_mode = "API_AND_CONFIG_MAP" }] } }
  mock_data "aws_iam_openid_connect_provider" { defaults = { url = "token.actions.githubusercontent.com", client_id_list = ["sts.amazonaws.com"] } }
  mock_resource "aws_iam_role" { defaults = { arn = "arn:aws:iam::111111111111:role/oficina-ddd-dev-github-api-deploy" } }
  mock_resource "aws_ecr_repository" { defaults = { arn = "arn:aws:ecr:us-east-1:111111111111:repository/oficina-ddd-dev/oficina-api", repository_url = "111111111111.dkr.ecr.us-east-1.amazonaws.com/oficina-ddd-dev/oficina-api" } }
}
variables {
  aws_region               = "us-east-1"
  environment              = "dev"
  cluster_name             = "oficina-ddd-dev"
  github_oidc_provider_arn = "arn:aws:iam::111111111111:oidc-provider/token.actions.githubusercontent.com"
  oidc_subject             = "repo:tatytur89/oficina_ddd:environment:oficina-cloud-dev"
}
run "exact_trust_and_namespace_only_deployment" {
  command = plan
  assert {
    condition     = jsondecode(aws_iam_role.deployment.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == var.oidc_subject && jsondecode(aws_iam_role.deployment.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com" && !contains(keys(jsondecode(aws_iam_role.deployment.assume_role_policy).Statement[0].Condition), "StringLike")
    error_message = "Trust must bind exact environment/repository subject and STS audience."
  }
  assert {
    condition     = aws_eks_access_policy_association.deployment.access_scope[0].type == "namespace" && length(aws_eks_access_policy_association.deployment.access_scope[0].namespaces) == 1 && contains(aws_eks_access_policy_association.deployment.access_scope[0].namespaces, "oficina-dev") && aws_eks_access_policy_association.deployment.policy_arn == "arn:aws:eks::aws:cluster-access-policy/AmazonEKSAdminPolicy"
    error_message = "Deployment access must not become cluster administrator."
  }
  assert {
    condition     = aws_ecr_repository.api.image_tag_mutability == "IMMUTABLE" && !aws_ecr_repository.api.force_delete && aws_ecr_repository.api.image_scanning_configuration[0].scan_on_push
    error_message = "Release repository must preserve immutable tags and images."
  }
  assert {
    condition     = length(jsondecode(aws_iam_role_policy.deployment.policy).Statement) == 3 && jsondecode(aws_iam_role_policy.deployment.policy).Statement[0].Action == ["ecr:GetAuthorizationToken"] && jsondecode(aws_iam_role_policy.deployment.policy).Statement[1].Resource == aws_ecr_repository.api.arn && jsondecode(aws_iam_role_policy.deployment.policy).Statement[2].Action == ["eks:DescribeCluster"] && jsondecode(aws_iam_role_policy.deployment.policy).Statement[2].Resource == data.aws_eks_cluster.existing.arn
    error_message = "Permissions must remain limited to ECR auth, this repository and describing this cluster."
  }
}
run "immutable_repository_identity_supported" {
  command = plan
  variables { oidc_subject = "repo:tatytur89@12345/oficina_ddd@67890:environment:oficina-cloud-dev" }
  assert {
    condition     = jsondecode(aws_iam_role.deployment.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == var.oidc_subject
    error_message = "Immutable subject must be preserved exactly, never wildcarded."
  }
}
run "reject_other_repository" {
  command = plan
  variables { oidc_subject = "repo:other/oficina_ddd:environment:oficina-cloud-dev" }
  expect_failures = [var.oidc_subject]
}
run "reject_other_environment_subject" {
  command = plan
  variables { oidc_subject = "repo:tatytur89/oficina_ddd:environment:oficina-cloud-prod" }
  expect_failures = [var.oidc_subject]
}
run "reject_foreign_oidc_provider_account" {
  command = plan
  variables { github_oidc_provider_arn = "arn:aws:iam::222222222222:oidc-provider/token.actions.githubusercontent.com" }
  expect_failures = [aws_iam_role.deployment]
}
run "reject_legacy_eks_auth_mode" {
  command = plan
  override_data {
    target = data.aws_eks_cluster.existing
    values = { arn = "arn:aws:eks:us-east-1:111111111111:cluster/oficina-ddd-dev", access_config = [{ authentication_mode = "CONFIG_MAP" }] }
  }
  expect_failures = [aws_iam_role.deployment]
}
run "reject_oidc_audience_without_sts" {
  command = plan
  override_data {
    target = data.aws_iam_openid_connect_provider.github
    values = { url = "token.actions.githubusercontent.com", client_id_list = ["not-sts"] }
  }
  expect_failures = [aws_iam_role.deployment]
}

run "reject_cluster_from_other_environment" {
  command = plan
  variables { cluster_name = "oficina-ddd-prod" }
  override_data {
    target = data.aws_eks_cluster.existing
    values = { arn = "arn:aws:eks:us-east-1:111111111111:cluster/oficina-ddd-prod", access_config = [{ authentication_mode = "API_AND_CONFIG_MAP" }] }
  }
  expect_failures = [aws_iam_role.deployment]
}
