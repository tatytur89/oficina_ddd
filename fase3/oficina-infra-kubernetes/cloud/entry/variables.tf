variable "aws_region" {
  type    = string
  default = "sa-east-1"
}

variable "project_name" {
  type    = string
  default = "oficina-ddd"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,19}$", var.project_name))
    error_message = "Use a lowercase project prefix of at most 20 characters."
  }
}

variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "Use dev or prod with separate backend state."
  }
}

variable "vpc_id" {
  type = string
  validation {
    condition     = can(regex("^vpc-[a-f0-9]+$", var.vpc_id))
    error_message = "Pass the VPC ID from the approved platform outputs."
  }
}

variable "private_subnet_ids" {
  type = set(string)
  validation {
    condition     = length(var.private_subnet_ids) >= 2 && alltrue([for id in var.private_subnet_ids : can(regex("^subnet-[a-f0-9]+$", id))])
    error_message = "Supply at least two distinct private subnet IDs in different AZs."
  }
}

variable "application_security_group_id" {
  description = "EKS node/pod security group from the approved platform; receives only ALB TCP/8080."
  type        = string
  validation {
    condition     = can(regex("^sg-[a-f0-9]+$", var.application_security_group_id))
    error_message = "Supply the application security group ID."
  }
}

variable "auth_function_name" {
  type = string
  validation {
    condition     = can(regex("^[A-Za-z0-9_-]{1,64}$", var.auth_function_name))
    error_message = "Supply the deployed Auth function name."
  }
}

variable "auth_alias_name" {
  type    = string
  default = "live"
  validation {
    condition     = can(regex("^[A-Za-z][A-Za-z0-9_-]{0,63}$", var.auth_alias_name))
    error_message = "Use a named published alias, never $LATEST or a version number."
  }
}

variable "auth_invoke_arn" {
  description = "Qualified alias invoke_arn output of the Auth function; must match name/account/region/alias."
  type        = string
  validation {
    condition     = can(regex("^arn:aws:apigateway:[a-z0-9-]+:lambda:path/2015-03-31/functions/arn:aws:lambda:[a-z0-9-]+:[0-9]{12}:function:[A-Za-z0-9_-]+:[A-Za-z][A-Za-z0-9_-]*/invocations$", var.auth_invoke_arn))
    error_message = "Supply the qualified Lambda alias invoke ARN."
  }
}

variable "backend_certificate_arn" {
  description = "Existing ISSUED ACM certificate in this account/region for backend_server_name. No private key input."
  type        = string
  validation {
    condition     = can(regex("^arn:aws:acm:[a-z0-9-]+:[0-9]{12}:certificate/[a-f0-9-]+$", var.backend_certificate_arn))
    error_message = "Supply an ACM certificate ARN for the private HTTPS listener."
  }
}

variable "backend_server_name" {
  description = "DNS name covered by the backend certificate, verified by API Gateway TLS/SNI."
  type        = string
  validation {
    condition     = length(var.backend_server_name) <= 253 && can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", var.backend_server_name))
    error_message = "Supply a DNS hostname covered by the certificate, without scheme, port or wildcard."
  }
}
