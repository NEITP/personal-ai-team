data "aws_caller_identity" "current" {}

# Customer-managed KMS key with automatic annual rotation (ISO 27001 / Zero Trust)
resource "aws_kms_key" "workload" {
  description             = "KMS key for ${var.service_name}-${var.environment} logs, state, and secrets"
  deletion_window_in_days = 30
  enable_key_rotation     = true
}

resource "aws_kms_alias" "workload" {
  name          = "alias/${var.service_name}-${var.environment}"
  target_key_id = aws_kms_key.workload.key_id
}

# Minimal Zero Trust VPC isolation (private subnets only; no public SSH or DB exposure)
resource "aws_vpc" "main" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {
    Name = "${var.service_name}-${var.environment}-vpc"
  }
}

resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.main.id
  # Empty ingress and egress locks down the default SG completely.
}

resource "aws_subnet" "private_app" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = "10.20.10.0/24"
  map_public_ip_on_launch = false

  tags = {
    Name = "${var.service_name}-${var.environment}-private-app"
    Tier = "private"
  }
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/${var.service_name}/${var.environment}/app"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.workload.arn
}

resource "aws_cloudwatch_log_group" "vpc_flow" {
  name              = "/${var.service_name}/${var.environment}/vpc-flow"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.workload.arn
}

data "aws_iam_policy_document" "vpc_flow_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["vpc-flow-logs.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "vpc_flow" {
  name               = "${var.service_name}-${var.environment}-vpc-flow-role"
  assume_role_policy = data.aws_iam_policy_document.vpc_flow_assume.json
}

data "aws_iam_policy_document" "vpc_flow_policy" {
  statement {
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogGroups",
      "logs:DescribeLogStreams",
    ]
    resources = ["${aws_cloudwatch_log_group.vpc_flow.arn}:*"]
  }
}

resource "aws_iam_role_policy" "vpc_flow" {
  name   = "${var.service_name}-${var.environment}-vpc-flow-policy"
  role   = aws_iam_role.vpc_flow.id
  policy = data.aws_iam_policy_document.vpc_flow_policy.json
}

resource "aws_flow_log" "vpc" {
  vpc_id          = aws_vpc.main.id
  traffic_type    = "ALL"
  iam_role_arn    = aws_iam_role.vpc_flow.arn
  log_destination = aws_cloudwatch_log_group.vpc_flow.arn
}

# Encrypted Secrets Manager placeholder (no static secret values in Terraform code)
resource "aws_secretsmanager_secret" "runtime" {
  name                    = "${var.service_name}/${var.environment}/runtime"
  description             = "Runtime credentials managed outside source control"
  kms_key_id              = aws_kms_key.workload.arn
  recovery_window_in_days = 30
}

# GitHub Actions OIDC Federation (eliminates long-lived static cloud keys)
resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
}

data "aws_iam_policy_document" "github_oidc_assume" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_repository}:ref:refs/heads/master"]
    }
  }
}

resource "aws_iam_role" "github_deploy" {
  name               = "${var.service_name}-${var.environment}-gha-oidc-role"
  assume_role_policy = data.aws_iam_policy_document.github_oidc_assume.json
}

# FinOps Monthly Budget Alert (80% actual & 100% forecasted)
resource "aws_budgets_budget" "monthly" {
  name         = "${var.service_name}-${var.environment}-monthly-budget"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}
