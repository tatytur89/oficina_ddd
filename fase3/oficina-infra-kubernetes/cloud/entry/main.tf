locals {
  name = "${var.project_name}-${var.environment}"
  tags = { Project = var.project_name, Environment = var.environment, ManagedBy = "Terraform" }
  auth_routes = {
    token = { key = "POST /api/v1/auth/clientes/token", method = "POST", path = "api/v1/auth/clientes/token" }
    jwks  = { key = "GET /.well-known/jwks.json", method = "GET", path = ".well-known/jwks.json" }
  }
  # No default catch-all: management and metrics are not gateway routes.
  api_routes = toset([
    "ANY /api/v1/{proxy+}", "GET /swagger-ui.html", "GET /swagger-ui/{proxy+}",
    "GET /v3/api-docs", "GET /v3/api-docs/{proxy+}", "GET /acompanhamento", "ANY /acompanhamento/{proxy+}"
  ])
}

data "aws_caller_identity" "current" {}
data "aws_subnet" "private" {
  for_each = var.private_subnet_ids
  id       = each.value
}
data "aws_security_group" "application" {
  id = var.application_security_group_id
}

resource "aws_security_group" "link" {
  name_prefix = "${local.name}-link-"
  description = "API Gateway VPC Link; no ingress and restricted private ALB egress"
  vpc_id      = var.vpc_id
  tags        = local.tags
}
resource "aws_security_group" "alb" {
  name_prefix = "${local.name}-alb-"
  description = "Private HTTPS ALB; only VPC Link can connect"
  vpc_id      = var.vpc_id
  tags        = local.tags
}
resource "aws_vpc_security_group_egress_rule" "link_to_alb" {
  security_group_id            = aws_security_group.link.id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}
resource "aws_vpc_security_group_ingress_rule" "alb_from_link" {
  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = aws_security_group.link.id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}
resource "aws_vpc_security_group_egress_rule" "alb_to_api" {
  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = var.application_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
}
resource "aws_vpc_security_group_ingress_rule" "api_from_alb" {
  security_group_id            = var.application_security_group_id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
  lifecycle {
    precondition {
      condition     = data.aws_security_group.application.vpc_id == var.vpc_id
      error_message = "Application security group must belong to the platform VPC."
    }
  }
}

resource "aws_lb" "api" {
  name                       = "${local.name}-api"
  internal                   = true
  load_balancer_type         = "application"
  subnets                    = var.private_subnet_ids
  security_groups            = [aws_security_group.alb.id]
  drop_invalid_header_fields = true
  enable_deletion_protection = var.environment == "prod"
  tags                       = local.tags
  lifecycle {
    precondition {
      condition = alltrue([for subnet in data.aws_subnet.private : subnet.vpc_id == var.vpc_id && !subnet.map_public_ip_on_launch]) && length(toset([
        for subnet in data.aws_subnet.private : subnet.availability_zone
      ])) >= 2
      error_message = "ALB/VPC Link require platform private subnets in this VPC and at least two AZs."
    }
  }
}
resource "aws_lb_target_group" "api" {
  name        = "${local.name}-api"
  port        = 8080
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = var.vpc_id
  health_check {
    path                = "/api/v1/info"
    protocol            = "HTTP"
    port                = "traffic-port"
    matcher             = "200"
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
  tags = local.tags
}
resource "aws_lb_listener" "api" {
  load_balancer_arn = aws_lb.api.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.backend_certificate_arn
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
  lifecycle {
    precondition {
      condition     = startswith(var.backend_certificate_arn, "arn:aws:acm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:certificate/")
      error_message = "The certificate must belong to this AWS account and region."
    }
  }
}

resource "aws_apigatewayv2_vpc_link" "api" {
  name               = local.name
  subnet_ids         = var.private_subnet_ids
  security_group_ids = [aws_security_group.link.id]
  tags               = local.tags
}
resource "aws_apigatewayv2_api" "api" {
  name          = local.name
  protocol_type = "HTTP"
  tags          = local.tags
}
resource "aws_apigatewayv2_integration" "auth" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = var.auth_invoke_arn
  integration_method     = "POST"
  payload_format_version = "2.0"
  timeout_milliseconds   = 29000
  lifecycle {
    precondition {
      condition     = var.auth_function_name == "oficina-auth-${var.environment}"
      error_message = "Auth function must belong to the same dev/prod environment as the gateway."
    }
    precondition {
      condition     = var.auth_invoke_arn == "arn:aws:apigateway:${var.aws_region}:lambda:path/2015-03-31/functions/arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${var.auth_function_name}:${var.auth_alias_name}/invocations"
      error_message = "Auth invoke ARN must match the supplied name, alias, account and region."
    }
  }
}
resource "aws_apigatewayv2_integration" "api" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "HTTP_PROXY"
  integration_uri        = aws_lb_listener.api.arn
  integration_method     = "ANY"
  connection_type        = "VPC_LINK"
  connection_id          = aws_apigatewayv2_vpc_link.api.id
  payload_format_version = "1.0"
  timeout_milliseconds   = 29000
  request_parameters     = { "overwrite:path" = "$request.path" }
  tls_config {
    server_name_to_verify = var.backend_server_name
  }
}
resource "aws_apigatewayv2_route" "auth" {
  for_each           = local.auth_routes
  api_id             = aws_apigatewayv2_api.api.id
  route_key          = each.value.key
  authorization_type = "NONE"
  target             = "integrations/${aws_apigatewayv2_integration.auth.id}"
}
resource "aws_lambda_permission" "gateway" {
  for_each       = local.auth_routes
  statement_id   = "Gateway-${var.environment}-${each.key}"
  action         = "lambda:InvokeFunction"
  function_name  = var.auth_function_name
  qualifier      = var.auth_alias_name
  principal      = "apigateway.amazonaws.com"
  source_account = data.aws_caller_identity.current.account_id
  source_arn     = "${aws_apigatewayv2_api.api.execution_arn}/$default/${each.value.method}/${each.value.path}"
}
resource "aws_apigatewayv2_route" "api" {
  for_each           = local.api_routes
  api_id             = aws_apigatewayv2_api.api.id
  route_key          = each.value
  authorization_type = "NONE"
  target             = "integrations/${aws_apigatewayv2_integration.api.id}"
}
resource "aws_cloudwatch_log_group" "gateway" {
  name              = "/oficina/${local.name}/gateway"
  retention_in_days = 30
  tags              = local.tags
}
resource "aws_apigatewayv2_stage" "api" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_rate_limit  = 100
    throttling_burst_limit = 200
  }
  route_settings {
    route_key              = local.auth_routes.token.key
    throttling_rate_limit  = 10
    throttling_burst_limit = 20
  }
  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.gateway.arn
    # No raw path/query, client address, headers, request/response body or authorizer data.
    format = jsonencode({ requestId = "$context.requestId", status = "$context.status", responseLatency = "$context.responseLatency", integrationLatency = "$context.integrationLatency" })
  }
  tags       = local.tags
  depends_on = [aws_apigatewayv2_route.auth, aws_apigatewayv2_route.api, aws_lambda_permission.gateway]
}
