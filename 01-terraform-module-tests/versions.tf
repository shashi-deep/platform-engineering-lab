terraform {
  required_version = ">= 1.9" # validation rules that read another variable

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
}
