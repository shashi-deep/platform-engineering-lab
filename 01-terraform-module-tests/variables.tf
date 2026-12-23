variable "name" {
  description = "Bucket name."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", var.name))
    error_message = "Use 3 to 63 lower case letters, digits or hyphens. Dots break TLS on bucket host names."
  }
}

variable "kms_key_arn" {
  description = "Customer managed KMS key. Leave null for encryption with S3 managed keys."
  type        = string
  default     = null

  validation {
    condition     = var.kms_key_arn == null || can(regex("^arn:aws[a-z-]*:kms:[a-z0-9-]+:[0-9]{12}:key/", var.kms_key_arn))
    error_message = "Give the full ARN of a KMS key. An alias can be pointed at another key later."
  }
}

variable "reader_arns" {
  description = "IAM roles that may read objects."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for arn in var.reader_arns : can(regex("^arn:aws[a-z-]*:iam::[0-9]{12}:role/[^*?]+$", arn))])
    error_message = "Every reader must be the ARN of one IAM role. Wildcards and account roots are too broad."
  }
}

variable "old_version_days" {
  description = "Days to keep a replaced or deleted object."
  type        = number
  default     = 90

  validation {
    condition     = var.old_version_days >= 7
    error_message = "Keep old versions for at least 7 days, or a bad delete cannot be undone."
  }
}

variable "protected" {
  description = "Protected buckets hold data that must survive terraform destroy."
  type        = bool
  default     = true
}

variable "force_destroy" {
  description = "Delete all objects when the bucket is destroyed."
  type        = bool
  default     = false

  validation {
    condition     = !(var.force_destroy && var.protected)
    error_message = "A protected bucket cannot use force_destroy. Set protected = false first."
  }
}
