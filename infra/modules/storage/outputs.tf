output "bucket_name" {
  value       = aws_s3_bucket.bundle.id
  description = "Nome do bucket."
}

output "bucket_arn" {
  value       = aws_s3_bucket.bundle.arn
  description = "ARN do bucket."
}