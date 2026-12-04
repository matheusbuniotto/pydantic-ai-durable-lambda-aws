output "role_arn" {
  value = aws_iam_role.lambda.arn
}

output "function_name" {
  value = aws_lambda_function.agent.function_name
}

output "function_arn" {
  value = aws_lambda_function.agent.arn
}

output "alias_live_arn" {
  value = aws_lambda_alias.live.arn
}

output "layer_arn" {
  value = aws_lambda_layer_version.runtime_deps.arn
}

output "log_group_name" {
  value = aws_cloudwatch_log_group.lambda.name
}