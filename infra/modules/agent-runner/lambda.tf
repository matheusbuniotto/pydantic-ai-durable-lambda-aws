resource "aws_lambda_layer_version" "runtime_deps" {
  layer_name               = var.layer_name
  filename                 = var.layer_zip_path
  compatible_runtimes      = ["python3.13"]
  compatible_architectures = ["arm64"]

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_lambda_function" "agent" {
  function_name = var.function_name
  role          = aws_iam_role.lambda.arn
  handler       = "agent.handlers.lambda_handler.handler"
  runtime       = "python3.13"
  architectures = ["arm64"]

  filename         = var.function_zip_path
  source_code_hash = filebase64sha256(var.function_zip_path)

  memory_size = var.memory_size
  timeout     = var.timeout
  publish     = true

  layers = [aws_lambda_layer_version.runtime_deps.arn]

  durable_config {
    execution_timeout = var.durable_execution_timeout
    retention_period  = var.durable_retention_period_days
  }

  environment {
    variables = var.environment_variables
  }

  logging_config {
    log_format            = "JSON"
    application_log_level = "INFO"
    log_group             = aws_cloudwatch_log_group.lambda.name
  }

  timeouts {
    delete = "60m"
  }

  depends_on = [
    aws_iam_role_policy.least_priv,
    aws_cloudwatch_log_group.lambda,
  ]
}

resource "aws_lambda_alias" "live" {
  name             = var.alias_name
  function_name    = aws_lambda_function.agent.function_name
  function_version = aws_lambda_function.agent.version
}