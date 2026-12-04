data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}
data "aws_region" "current" {}

locals {
  with_ssm           = var.anthropic_ssm_param != ""
  with_openrouter    = var.openrouter_ssm_param != ""
  with_databricks    = var.databricks_ssm_prefix != ""
  with_ssm_decrypt   = local.with_ssm || local.with_openrouter || local.with_databricks
  log_group_name     = "/aws/lambda/${var.function_name}"
  function_qualifier = "${var.function_name}:*"
}

resource "aws_cloudwatch_log_group" "lambda" {
  name              = local.log_group_name
  retention_in_days = var.log_retention_in_days
}

resource "aws_iam_role" "lambda" {
  name = var.role_name

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "least_priv" {
  name = "least-priv"
  role = aws_iam_role.lambda.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [
        {
          Sid      = "Checkpoint"
          Effect   = "Allow"
          Action   = ["lambda:CheckpointDurableExecution", "lambda:GetDurableExecutionState"]
          Resource = "arn:${data.aws_partition.current.partition}:lambda:${data.aws_region.current.id}:${data.aws_caller_identity.current.account_id}:function:${local.function_qualifier}"
        },
        {
          Sid      = "WriteOwnLogs"
          Effect   = "Allow"
          Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
          Resource = "${aws_cloudwatch_log_group.lambda.arn}:*"
        },
        {
          Sid      = "ReadBundle"
          Effect   = "Allow"
          Action   = ["s3:GetObject"]
          Resource = "arn:${data.aws_partition.current.partition}:s3:::${var.bucket_name}/agents/*"
        },
        {
          Sid      = "WriteReports"
          Effect   = "Allow"
          Action   = ["s3:PutObject", "s3:PutObjectTagging"]
          Resource = "arn:${data.aws_partition.current.partition}:s3:::${var.bucket_name}/outputs/*"
        },
        {
          Sid      = "ListBundle"
          Effect   = "Allow"
          Action   = ["s3:ListBucket"]
          Resource = "arn:${data.aws_partition.current.partition}:s3:::${var.bucket_name}"
          Condition = {
            StringLike = { "s3:prefix" = ["agents/*"] }
          }
        }
      ],
      var.allow_bedrock ? [{
        Sid    = "InvokeHaikuOnly"
        Effect = "Allow"
        Action = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
        Resource = [
          "arn:${data.aws_partition.current.partition}:bedrock:${data.aws_region.current.id}:${data.aws_caller_identity.current.account_id}:inference-profile/us.anthropic.claude-haiku-5-5",
          "arn:${data.aws_partition.current.partition}:bedrock:*::foundation-model/anthropic.claude-haiku-5-5"
        ]
      }] : [],
      local.with_ssm ? [{
        Sid      = "ReadAnthropicKey"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:${data.aws_partition.current.partition}:ssm:${data.aws_region.current.id}:${data.aws_caller_identity.current.account_id}:parameter${var.anthropic_ssm_param}"
      }] : [],
      local.with_openrouter ? [{
        Sid      = "ReadOpenRouterKey"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:${data.aws_partition.current.partition}:ssm:${data.aws_region.current.id}:${data.aws_caller_identity.current.account_id}:parameter${var.openrouter_ssm_param}"
      }] : [],
      local.with_databricks ? [{
        Sid      = "ReadDatabricksCredential"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:${data.aws_partition.current.partition}:ssm:${data.aws_region.current.id}:${data.aws_caller_identity.current.account_id}:parameter${var.databricks_ssm_prefix}/*"
      }] : [],
      local.with_ssm_decrypt ? [{
        Sid      = "DecryptSsmDefaultKeyViaSsmOnly"
        Effect   = "Allow"
        Action   = ["kms:Decrypt"]
        Resource = "arn:${data.aws_partition.current.partition}:kms:${data.aws_region.current.id}:${data.aws_caller_identity.current.account_id}:key/*"
        Condition = {
          StringEquals = {
            "kms:ViaService"    = "ssm.${data.aws_region.current.id}.amazonaws.com"
            "kms:CallerAccount" = data.aws_caller_identity.current.account_id
          }
        }
      }] : []
    )
  })
}