provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      owner   = "matheus"
      lab     = "agent-paths"
      project = "agent-paths"
    }
  }
}