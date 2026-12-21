# Tailord's stack. Everything reusable lives in the shared project module; this file holds only
# what is specific to Tailord. To see how another project differs, compare its main.tf.
locals {
  # Non-secret settings shared by both environments. Anything environment-specific is below.
  api_env = {
    LOG_LEVEL               = "INFO"
    STORAGE_PROVIDER        = "azure"
    AZURE_STORAGE_CONTAINER = "uploads"
    EMBEDDING_MODEL         = "text-embedding-3-small"
    SCORING_PIPELINE        = "split"
  }

  # ENV_VAR => Key Vault secret name (same names in both vaults).
  api_secret_env = {
    DATABASE_URL              = "database-url"
    API_KEY                   = "api-key"
    NOTION_CLIENT_ID          = "notion-client-id"
    NOTION_CLIENT_SECRET      = "notion-client-secret"
    GITHUB_APP_PRIVATE_KEY    = "github-app-private-key"
    GITHUB_APP_WEBHOOK_SECRET = "github-app-webhook-secret"
    FIELD_ENCRYPTION_KEY      = "field-encryption-key"
    TYPESAFE_API_KEY          = "typesafe-api-key"
  }
}

module "project" {
  # Pinned to the commit behind sic-platform tag v0.1.0. A commit hash cannot be moved the way a
  # tag can, so what runs is exactly what was reviewed. To upgrade, tag a new release in
  # sic-platform, then put that tag's commit hash here (git rev-parse 'vX.Y.Z^{commit}').
  source = "git::https://github.com/dunbarchara/sic-platform.git//modules/project?ref=6ab47a2ecf56956077c8e608730f02d8791ddc93"

  project                = "tailord"
  admin_object_id        = var.admin_object_id
  ci_principal_object_id = var.ci_principal_object_id

  environments = {
    prod = {
      storage_account_name = "tailordprod" # kept from the original stack
      cors_origins         = ["https://tailord.app", "https://www.tailord.app"]
      alerts               = true

      api = {
        min_replicas = 1
        max_replicas = 2
        env = merge(local.api_env, {
          ENVIRONMENT                = "production"
          AZURE_STORAGE_ACCOUNT_NAME = "tailordprod"
          NOTION_REDIRECT_URI        = "https://tailord.app/api/auth/notion/callback"
          GITHUB_APP_ID              = "4045707"
        })
        secret_env = local.api_secret_env
      }

      migrate = { env = { ENVIRONMENT = "production" } }

      log_alerts = {
        llm-timeout-spike = {
          description = "More than 3 LLM errors in 15 minutes"
          threshold   = 3
          where       = "tostring(p.level) == \"ERROR\" and (tostring(p.event) contains \"llm\" or tostring(p.event) == \"llm_error\")"
        }
        generation-failure-spike = {
          description = "More than 5 generation errors in 30 minutes"
          window      = "PT30M"
          threshold   = 5
          where       = "tostring(p.level) == \"ERROR\" and (tostring(p.event) == \"generation_error\" or tostring(p.event) == \"phase_error\")"
        }
      }
    }

    stg = {
      storage_account_name = "tailordstaging"
      cors_origins         = ["https://staging.tailord.app", "http://localhost:3000"]

      api = {
        min_replicas = 0 # scales to zero between deploys
        max_replicas = 1
        env = merge(local.api_env, {
          ENVIRONMENT                = "staging"
          AZURE_STORAGE_ACCOUNT_NAME = "tailordstaging"
          NOTION_REDIRECT_URI        = "https://staging.tailord.app/api/auth/notion/callback"
          GITHUB_APP_ID              = "4045831"
        })
        secret_env = local.api_secret_env
      }

      migrate = { env = { ENVIRONMENT = "staging" } }
    }
  }
}
