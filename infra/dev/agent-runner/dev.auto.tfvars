# Valores alinhados à função live agentpaths-durable (somente não secretos; tokens ficam no SSM).
model_key               = "test"
agents_prefix           = "agents"
databricks_host         = "https://dbc-562d9321-2592.cloud.databricks.com"
databricks_warehouse_id = "95a46431cf830347"
databricks_ssm_prefix   = "/agent-paths/databricks"
databricks_auth_mode    = "pat"