mock_provider "aws" {
  override_during = plan
  mock_resource "aws_iam_role" { defaults = { arn = "arn:aws:iam::111111111111:role/oficina-auth-dev-execution" } }
  mock_resource "aws_lambda_function" { defaults = { version = "1", arn = "arn:aws:lambda:us-east-1:111111111111:function:oficina-auth-dev" } }
  mock_resource "aws_cloudwatch_log_group" { defaults = { arn = "arn:aws:logs:us-east-1:111111111111:log-group:/aws/lambda/oficina-auth-dev" } }
  mock_data "aws_caller_identity" { defaults = { account_id = "111111111111" } }
  mock_data "aws_partition" { defaults = { partition = "aws" } }
  mock_data "aws_subnet" { defaults = { vpc_id = "vpc-0123456789abcdef0", map_public_ip_on_launch = false } }
  mock_data "aws_security_group" { defaults = { vpc_id = "vpc-0123456789abcdef0" } }
}
variables {
  region                           = "us-east-1"
  environment                      = "dev"
  private_subnet_ids               = ["subnet-0123456789abcdef0", "subnet-1123456789abcdef0"]
  authentication_security_group_id = "sg-0123456789abcdef0"
  secret_arn                       = "arn:aws:secretsmanager:us-east-1:111111111111:secret:oficina/auth-dev-ABCDEF"
  source_commit                    = "1111111111111111111111111111111111111111"
  # Text fixture only under the mocked provider; never a deployable Lambda archive.
  artifact_jar    = abspath("tests/deployment.tftest.hcl")
  artifact_sha256 = filesha256("tests/deployment.tftest.hcl")
}
run "private_runtime_and_secret_reference_only" {
  command = plan
  assert {
    condition     = aws_lambda_function.auth.runtime == "java21" && aws_lambda_function.auth.handler == "br.com.fiap.auth.adapters.lambda.LambdaHandler::handleRequest"
    error_message = "Runtime and adapter contract changed."
  }
  assert {
    condition     = aws_lambda_function.auth.publish && aws_lambda_function.auth.vpc_config[0].security_group_ids == toset([var.authentication_security_group_id])
    error_message = "Function must publish immutable versions and reuse the approved private network."
  }
  assert {
    condition     = keys(aws_lambda_function.auth.environment[0].variables) == sort(["APP_COMMIT_SHA", "AUTH_EXPECTED_ISSUER", "AUTH_SECRET_ARN", "JAVA_TOOL_OPTIONS"])
    error_message = "Runtime environment must contain only nonsecret references and configuration."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.function.policy).Statement[0].Resource == var.secret_arn && jsondecode(aws_iam_role_policy.function.policy).Statement[0].Action == ["secretsmanager:GetSecretValue"]
    error_message = "Secrets Manager permission must remain scoped to GetSecretValue on the one existing secret."
  }
}
run "reject_unverified_release_bytes" {
  command = plan
  variables { artifact_sha256 = "0000000000000000000000000000000000000000000000000000000000000000" }
  expect_failures = [aws_lambda_function.auth]
}
run "reject_subnet_from_foreign_vpc" {
  command = plan
  override_data {
    target = data.aws_subnet.private["subnet-0123456789abcdef0"]
    values = { vpc_id = "vpc-foreign", map_public_ip_on_launch = false }
  }
  expect_failures = [aws_lambda_function.auth]
}
run "reject_secret_from_foreign_account" {
  command = plan
  variables { secret_arn = "arn:aws:secretsmanager:us-east-1:222222222222:secret:oficina/auth-dev-ABCDEF" }
  expect_failures = [aws_lambda_function.auth]
}
run "reject_secret_from_foreign_region" {
  command = plan
  variables { secret_arn = "arn:aws:secretsmanager:eu-west-1:111111111111:secret:oficina/auth-dev-ABCDEF" }
  expect_failures = [aws_lambda_function.auth]
}
run "reject_public_subnet" {
  command = plan
  override_data {
    target = data.aws_subnet.private["subnet-0123456789abcdef0"]
    values = { vpc_id = "vpc-0123456789abcdef0", map_public_ip_on_launch = true }
  }
  expect_failures = [aws_lambda_function.auth]
}
run "reject_authentication_sg_from_foreign_vpc" {
  command = plan
  override_data {
    target = data.aws_security_group.authentication
    values = { vpc_id = "vpc-foreign" }
  }
  expect_failures = [aws_lambda_function.auth]
}
run "reject_repeated_subnet_as_two_networks" {
  command = plan
  variables { private_subnet_ids = ["subnet-0123456789abcdef0", "subnet-0123456789abcdef0"] }
  expect_failures = [var.private_subnet_ids]
}
