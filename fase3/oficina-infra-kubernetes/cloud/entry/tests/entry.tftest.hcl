# Pure offline plans: no credentials, remote API calls or resource creation.
mock_provider "aws" {
  override_during = plan
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_security_group" {
    defaults = { vpc_id = "vpc-abcdef01" }
  }
  mock_resource "aws_apigatewayv2_stage" {
    defaults = { invoke_url = "https://testapi.execute-api.sa-east-1.amazonaws.com/" }
  }
  mock_resource "aws_apigatewayv2_api" {
    defaults = { id = "testapi", execution_arn = "arn:aws:execute-api:sa-east-1:123456789012:testapi" }
  }
}

override_data {
  target = data.aws_subnet.private["subnet-aaaa1111"]
  values = { vpc_id = "vpc-abcdef01", availability_zone = "sa-east-1a", map_public_ip_on_launch = false }
}
override_data {
  target = data.aws_subnet.private["subnet-bbbb2222"]
  values = { vpc_id = "vpc-abcdef01", availability_zone = "sa-east-1b", map_public_ip_on_launch = false }
}

variables {
  environment                   = "dev"
  aws_region                    = "sa-east-1"
  vpc_id                        = "vpc-abcdef01"
  private_subnet_ids            = ["subnet-aaaa1111", "subnet-bbbb2222"]
  application_security_group_id = "sg-abcdef01"
  auth_function_name            = "oficina-auth-dev"
  auth_alias_name               = "live"
  auth_invoke_arn               = "arn:aws:apigateway:sa-east-1:lambda:path/2015-03-31/functions/arn:aws:lambda:sa-east-1:123456789012:function:oficina-auth-dev:live/invocations"
  backend_certificate_arn       = "arn:aws:acm:sa-east-1:123456789012:certificate/12345678-abcd-1234-abcd-123456789abc"
  backend_server_name           = "api.internal.example.test"
}

run "private_tls_and_routes" {
  command = plan
  assert {
    condition     = aws_lb.api.internal && aws_lb.api.load_balancer_type == "application" && aws_lb.api.drop_invalid_header_fields && aws_lb_listener.api.protocol == "HTTPS" && aws_lb_listener.api.port == 443 && aws_lb_target_group.api.port == 8080 && aws_lb_target_group.api.target_type == "ip"
    error_message = "API must remain behind a private HTTPS ALB and IP target group on business port 8080."
  }
  assert {
    condition     = aws_apigatewayv2_integration.api.connection_type == "VPC_LINK" && aws_apigatewayv2_integration.api.tls_config[0].server_name_to_verify == "api.internal.example.test" && aws_apigatewayv2_integration.api.request_parameters["overwrite:path"] == "$request.path"
    error_message = "Backend TLS/SNI and removal of the gateway stage prefix are mandatory."
  }
  assert {
    condition     = aws_vpc_security_group_egress_rule.link_to_alb.from_port == 443 && aws_vpc_security_group_egress_rule.link_to_alb.to_port == 443 && aws_vpc_security_group_ingress_rule.alb_from_link.from_port == 443 && aws_vpc_security_group_egress_rule.alb_to_api.from_port == 8080 && aws_vpc_security_group_ingress_rule.api_from_alb.from_port == 8080 && aws_vpc_security_group_ingress_rule.api_from_alb.cidr_ipv4 == null && aws_vpc_security_group_ingress_rule.alb_from_link.cidr_ipv4 == null
    error_message = "Only security-group-to-security-group private business traffic may be granted."
  }
  assert {
    condition     = toset([for route in aws_apigatewayv2_route.auth : route.route_key]) == toset(["POST /api/v1/auth/clientes/token", "GET /.well-known/jwks.json"]) && length(aws_apigatewayv2_route.api) == 7 && alltrue([for route in aws_apigatewayv2_route.api : route.authorization_type == "NONE" && !strcontains(route.route_key, "actuator") && !strcontains(route.route_key, "metrics")])
    error_message = "Auth routes must be exact; legacy administrative auth remains in API and management routes stay private."
  }
  assert {
    condition     = aws_apigatewayv2_integration.auth.payload_format_version == "2.0" && aws_apigatewayv2_integration.auth.integration_uri == var.auth_invoke_arn && alltrue([for permission in aws_lambda_permission.gateway : permission.qualifier == "live" && permission.principal == "apigateway.amazonaws.com" && permission.source_account == "123456789012" && !strcontains(permission.source_arn, "*")])
    error_message = "Only this API's exact routes can invoke the published Lambda alias."
  }
  assert {
    condition     = aws_apigatewayv2_stage.api.name == "$default" && aws_lambda_permission.gateway["token"].source_arn == "arn:aws:execute-api:sa-east-1:123456789012:testapi/$default/POST/api/v1/auth/clientes/token" && aws_lambda_permission.gateway["jwks"].source_arn == "arn:aws:execute-api:sa-east-1:123456789012:testapi/$default/GET/.well-known/jwks.json"
    error_message = "Default stage must preserve Lambda rawPath and invoke permissions must use the exact stage/method/path."
  }
  assert {
    condition     = toset(keys(jsondecode(aws_apigatewayv2_stage.api.access_log_settings[0].format))) == toset(["requestId", "status", "responseLatency", "integrationLatency"]) && aws_cloudwatch_log_group.gateway.retention_in_days == 30 && one(aws_apigatewayv2_stage.api.route_settings).throttling_rate_limit == 10 && one(aws_apigatewayv2_stage.api.route_settings).throttling_burst_limit == 20
    error_message = "Access logs must omit CPF/header/body/path data and login rate limiting must be bounded."
  }
  assert {
    condition     = output.gateway_url == "https://testapi.execute-api.sa-east-1.amazonaws.com" && output.token_uri == "https://testapi.execute-api.sa-east-1.amazonaws.com/api/v1/auth/clientes/token" && output.jwks_uri == "https://testapi.execute-api.sa-east-1.amazonaws.com/.well-known/jwks.json"
    error_message = "Default-stage URLs must strip trailing slash before appending canonical Auth routes."
  }

}

run "production_alb_protected" {
  command = plan
  variables {
    environment        = "prod"
    auth_function_name = "oficina-auth-prod"
    auth_invoke_arn    = "arn:aws:apigateway:sa-east-1:lambda:path/2015-03-31/functions/arn:aws:lambda:sa-east-1:123456789012:function:oficina-auth-prod:live/invocations"
  }
  assert {
    condition     = aws_lb.api.enable_deletion_protection
    error_message = "Production ALB must have deletion protection."
  }
}

run "reject_public_subnet" {
  command = plan
  override_data {
    target = data.aws_subnet.private["subnet-bbbb2222"]
    values = { vpc_id = "vpc-abcdef01", availability_zone = "sa-east-1b", map_public_ip_on_launch = true }
  }
  expect_failures = [aws_lb.api]
}
run "reject_foreign_vpc_subnet" {
  command = plan
  override_data {
    target = data.aws_subnet.private["subnet-bbbb2222"]
    values = { vpc_id = "vpc-00000000", availability_zone = "sa-east-1b", map_public_ip_on_launch = false }
  }
  expect_failures = [aws_lb.api]
}
run "reject_single_availability_zone" {
  command = plan
  override_data {
    target = data.aws_subnet.private["subnet-bbbb2222"]
    values = { vpc_id = "vpc-abcdef01", availability_zone = "sa-east-1a", map_public_ip_on_launch = false }
  }
  expect_failures = [aws_lb.api]
}
run "reject_foreign_application_security_group" {
  command = plan
  override_data {
    target = data.aws_security_group.application
    values = { vpc_id = "vpc-00000000" }
  }
  expect_failures = [aws_vpc_security_group_ingress_rule.api_from_alb]
}
run "reject_foreign_certificate_account" {
  command = plan
  variables { backend_certificate_arn = "arn:aws:acm:sa-east-1:999999999999:certificate/12345678-abcd-1234-abcd-123456789abc" }
  expect_failures = [aws_lb_listener.api]
}
run "reject_mismatched_function_alias" {
  command = plan
  variables { auth_invoke_arn = "arn:aws:apigateway:sa-east-1:lambda:path/2015-03-31/functions/arn:aws:lambda:sa-east-1:123456789012:function:oficina-auth-dev:other/invocations" }
  expect_failures = [aws_apigatewayv2_integration.auth]
}
run "reject_latest_alias" {
  command = plan
  variables { auth_alias_name = "$LATEST" }
  expect_failures = [var.auth_alias_name]
}
run "reject_unknown_environment" {
  command = plan
  variables { environment = "preview" }
  expect_failures = [var.environment]
}
run "reject_non_dns_backend_identity" {
  command = plan
  variables { backend_server_name = "https://private.example.test:443" }
  expect_failures = [var.backend_server_name]
}

run "reject_cross_environment_auth_function" {
  command = plan
  variables {
    auth_function_name = "oficina-auth-prod"
    auth_invoke_arn    = "arn:aws:apigateway:sa-east-1:lambda:path/2015-03-31/functions/arn:aws:lambda:sa-east-1:123456789012:function:oficina-auth-prod:live/invocations"
  }
  expect_failures = [aws_apigatewayv2_integration.auth]
}
