terraform {
  backend "s3" {
    bucket       = "REPLACE_TF_STATE_BUCKET"
    key          = "agent-paths/dev/agent-runner/terraform.tfstate"
    region       = "us-east-2"
    use_lockfile = true
  }
}