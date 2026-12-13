output "gateway_url" {
  value = trimsuffix(aws_apigatewayv2_stage.api.invoke_url, "/")
}
output "jwks_uri" {
  value = "${trimsuffix(aws_apigatewayv2_stage.api.invoke_url, "/")}/.well-known/jwks.json"
}
output "token_uri" {
  value = "${trimsuffix(aws_apigatewayv2_stage.api.invoke_url, "/")}/api/v1/auth/clientes/token"
}
output "target_group_arn" {
  description = "Pass to the application's TargetGroupBinding after deploying its Service. Terraform owns the ALB/TG, controller owns only target registration."
  value       = aws_lb_target_group.api.arn
}
output "vpc_id" {
  value = var.vpc_id
}
output "environment" {
  value = var.environment
}
output "alb_security_group_id" {
  value = aws_security_group.alb.id
}
