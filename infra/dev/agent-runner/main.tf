locals {
  build_root   = abspath("${path.module}/../..")
  layer_zip    = var.layer_zip_path != "" ? abspath("${path.module}/${var.layer_zip_path}") : "${local.build_root}/build/layer.zip"
  function_zip = var.function_zip_path != "" ? abspath("${path.module}/${var.function_zip_path}") : "${local.build_root}/build/agent.zip"
}

module "agent_runner" {
  source = "../../modules/agent-runner"

  function_name = var.function_name
  bucket_name   = var.bucket_name

  layer_zip_path    = local.layer_zip
  function_zip_path = local.function_zip

  allow_bedrock         = var.allow_bedrock
  anthropic_ssm_param   = var.anthropic_ssm_param
  openrouter_ssm_param  = var.openrouter_ssm_param
  databricks_ssm_prefix = var.databricks_ssm_prefix

  environment_variables = merge(
    {
      MODEL_KEY               = var.model_key
      BUNDLE_BUCKET           = var.bucket_name
      AGENTS_PREFIX           = var.agents_prefix
      PYDANTIC_AI_NO_BANNER   = "1"
      DATABRICKS_HOST         = var.databricks_host
      DATABRICKS_WAREHOUSE_ID = var.databricks_warehouse_id
      DATABRICKS_SSM_PREFIX   = var.databricks_ssm_prefix
      DATABRICKS_AUTH_MODE    = var.databricks_auth_mode
    },
    var.anthropic_ssm_param != "" ? { ANTHROPIC_SSM_PARAM = var.anthropic_ssm_param } : {},
    var.openrouter_ssm_param != "" ? { OPENROUTER_SSM_PARAM = var.openrouter_ssm_param } : {},
  )
}