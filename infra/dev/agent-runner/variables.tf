variable "aws_region" {
  type    = string
  default = "us-east-2"

  validation {
    condition     = var.aws_region == "us-east-2"
    error_message = "Este lab usa somente us-east-2 (SCP)."
  }
}

variable "bucket_name" {
  type        = string
  description = "Bucket de bundles (mesmo de infra/dev/storage)."
  default     = "agent-paths-182313261298-use2"
}

variable "function_name" {
  type    = string
  default = "agentpaths-durable"
}

variable "bundle_prefix" {
  type    = string
  default = "agents/demo-analyst"
}

variable "layer_zip_path" {
  type    = string
  default = "../../build/layer.zip"
}

variable "function_zip_path" {
  type    = string
  default = "../../build/agent.zip"
}

variable "allow_bedrock" {
  type    = bool
  default = false
}

variable "anthropic_ssm_param" {
  type    = string
  default = ""
}

variable "openrouter_ssm_param" {
  type    = string
  default = ""
}

variable "databricks_ssm_prefix" {
  type    = string
  default = ""
}