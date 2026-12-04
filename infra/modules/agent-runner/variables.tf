variable "function_name" {
  type        = string
  description = "Nome da função Lambda durable."
  default     = "agentpaths-durable"
}

variable "role_name" {
  type        = string
  description = "Nome fixo da role de execução (espelha CFN)."
  default     = "agentpaths-durable-role"
}

variable "bucket_name" {
  type        = string
  description = "Bucket S3 de bundles (GetObject agents/*, PutObject outputs/*)."
}

variable "memory_size" {
  type        = number
  description = "Memória da Lambda em MB."
  default     = 512
}

variable "timeout" {
  type        = number
  description = "Timeout por invocação em segundos."
  default     = 120
}

variable "log_retention_in_days" {
  type    = number
  default = 1
}

variable "layer_zip_path" {
  type        = string
  description = "Caminho local para layer.zip (deps Python)."
}

variable "function_zip_path" {
  type        = string
  description = "Caminho local para agent.zip (só código)."
}

variable "layer_name" {
  type    = string
  default = "agentpaths-runtime-deps"
}

variable "durable_execution_timeout" {
  type        = number
  description = "DurableConfig ExecutionTimeout (segundos)."
  default     = 900
}

variable "durable_retention_period_days" {
  type        = number
  description = "DurableConfig RetentionPeriodInDays."
  default     = 1
}

variable "allow_bedrock" {
  type    = bool
  default = false
}

variable "anthropic_ssm_param" {
  type        = string
  default     = ""
  description = "Caminho SSM (só referência IAM/env); valor nunca no Terraform."
}

variable "openrouter_ssm_param" {
  type    = string
  default = ""
}

variable "databricks_ssm_prefix" {
  type    = string
  default = ""
}

variable "environment_variables" {
  type        = map(string)
  description = "Variáveis de ambiente da Lambda (valores não secretos + nomes de parâmetros SSM)."
}

variable "alias_name" {
  type    = string
  default = "live"
}