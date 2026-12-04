variable "aws_region" {
  type        = string
  description = "Região AWS (SCP: apenas us-east-2)."
  default     = "us-east-2"

  validation {
    condition     = var.aws_region == "us-east-2"
    error_message = "Este lab usa somente us-east-2 (SCP)."
  }
}

variable "bucket_name" {
  type        = string
  description = "Bucket S3 de bundles (legado CFN agent-paths-shared)."
  default     = "agent-paths-182313261298-use2"
}