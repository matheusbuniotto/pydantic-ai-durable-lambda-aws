terraform {
  backend "s3" {
    # Preencha no primeiro deploy remoto (ver infra/README.md). Para estado local: terraform init -backend=false
    bucket       = "REPLACE_TF_STATE_BUCKET"
    key          = "agent-paths/dev/storage/terraform.tfstate"
    region       = "us-east-2"
    use_lockfile = true
  }
}