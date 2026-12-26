variable "aws_region" {
  description = "Primary cloud region for single-region resources."
  type        = string
  default     = "ap-southeast-1"
}

variable "environment" {
  description = "Target deployment environment (dev, staging, prod)."
  type        = string
  default     = "staging"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging, or prod."
  }
}

variable "service_name" {
  description = "Logical service identifier used for naming and FinOps tags."
  type        = string
  default     = "personal-ai-team"
}

variable "owner_tag" {
  description = "Team or owner responsible for this workload."
  type        = string
  default     = "platform-devops"
}

variable "cost_center" {
  description = "FinOps cost allocation identifier."
  type        = string
  default     = "engineering-ai"
}

variable "github_repository" {
  description = "GitHub repository allowed to assume CI/CD OIDC role."
  type        = string
  default     = "NEITP/personal-ai-team"
}

variable "monthly_budget_usd" {
  description = "Monthly FinOps budget limit in USD."
  type        = string
  default     = "50"
}

variable "alert_email" {
  description = "Email address for FinOps budget threshold alerts."
  type        = string
  default     = "devops-alerts@example.com"
}
