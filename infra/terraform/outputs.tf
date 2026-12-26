output "kms_key_arn" {
  description = "ARN of the workload KMS encryption key."
  value       = aws_kms_key.workload.arn
}

output "vpc_id" {
  description = "ID of the isolated VPC."
  value       = aws_vpc.main.id
}

output "private_subnet_id" {
  description = "ID of the private application subnet."
  value       = aws_subnet.private_app.id
}

output "app_log_group_name" {
  description = "Encrypted CloudWatch log group for application logs."
  value       = aws_cloudwatch_log_group.app.name
}

output "github_oidc_role_arn" {
  description = "Short-lived OIDC role ARN assumed by GitHub Actions."
  value       = aws_iam_role.github_deploy.arn
}

output "runtime_secret_arn" {
  description = "ARN of the KMS-encrypted Secrets Manager container."
  value       = aws_secretsmanager_secret.runtime.arn
}
