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

variable "model_key" {
  type        = string
  description = "Chave do modelo em runtimes/lambda.yaml (não é segredo)."
  default     = "test"
}

variable "agents_prefix" {
  type        = string
  description = "Prefixo S3 dos agentes (AGENTS_PREFIX); evento usa agent name relativo a isso."
  default     = "agents"
}

variable "databricks_host" {
  type        = string
  description = "URL do workspace Databricks (não commitar; use dev.auto.tfvars gitignored ou TF_VAR_databricks_host)."
  sensitive   = true
}

variable "databricks_warehouse_id" {
  type        = string
  description = "SQL warehouse ID (não commitar; use dev.auto.tfvars ou TF_VAR_databricks_warehouse_id)."
  sensitive   = true
}

variable "databricks_ssm_prefix" {
  type        = string
  description = "Prefixo SSM para token/credenciais Databricks (valor do parâmetro fica só no SSM)."
  default     = "/agent-paths/databricks"
}

variable "databricks_auth_mode" {
  type    = string
  default = "pat"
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