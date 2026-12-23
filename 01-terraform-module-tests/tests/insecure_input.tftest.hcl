# Each run passes one insecure value. The run succeeds only if the module refuses it.
mock_provider "aws" {}

variables {
  name = "example-logs"
}

run "refuses_everyone_as_reader" {
  command         = plan
  expect_failures = [var.reader_arns]
  variables {
    reader_arns = ["*"]
  }
}

run "refuses_a_whole_account_as_reader" {
  command         = plan
  expect_failures = [var.reader_arns]
  variables {
    reader_arns = ["arn:aws:iam::111122223333:root"]
  }
}

run "refuses_a_role_wildcard" {
  command         = plan
  expect_failures = [var.reader_arns]
  variables {
    reader_arns = ["arn:aws:iam::111122223333:role/report-reader", "arn:aws:iam::111122223333:role/*"]
  }
}

run "refuses_a_kms_alias" {
  command         = plan
  expect_failures = [var.kms_key_arn]
  variables {
    kms_key_arn = "arn:aws:kms:us-east-1:111122223333:alias/logs"
  }
}

run "refuses_to_drop_old_versions_after_a_day" {
  command         = plan
  expect_failures = [var.old_version_days]
  variables {
    old_version_days = 1
  }
}

run "refuses_force_destroy_on_a_protected_bucket" {
  command         = plan
  expect_failures = [var.force_destroy]
  variables {
    force_destroy = true
  }
}

run "allows_force_destroy_on_an_unprotected_bucket" {
  command = plan
  variables {
    protected     = false
    force_destroy = true
  }
}

run "refuses_a_name_with_dots" {
  command         = plan
  expect_failures = [var.name]
  variables {
    name = "logs.example.com"
  }
}
