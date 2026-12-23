output "bucket" {
  description = "Bucket name, available once public access is blocked."
  value       = aws_s3_bucket_public_access_block.this.bucket
}

output "arn" {
  description = "Bucket ARN."
  value       = aws_s3_bucket.this.arn
}
