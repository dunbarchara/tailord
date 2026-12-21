# Tailord: project-specific setup

Shared steps (state account, tunnels, Cloudflare, database roles) are in `sic-platform/BOOTSTRAP.md`.
This file lists only what is specific to Tailord.

## Variables

    TF_VAR_subscription_id          the Azure subscription
    TF_VAR_admin_object_id          your Entra object ID
    TF_VAR_ci_principal_object_id   object ID of the tailord-github-actions service principal

    cd infra/project && terraform init && terraform plan

## By hand

- **GitHub Actions identity** `tailord-github-actions`: app registration with federated
  credentials for the `production-azure` and `staging-azure` GitHub environments. Terraform
  manages only its role assignments (Contributor on `sic-tailord`; AcrPush and AcrDelete on the
  shared registry).
- **Key Vault secrets** in `sic-tailord-kv-prod` / `-stg`, same names in both: `api-key`,
  `database-url` (written by `sic-platform/scripts/new-project-db.sh`), `field-encryption-key`,
  `github-app-private-key`, `github-app-webhook-secret`, `notion-client-id`,
  `notion-client-secret`, `typesafe-api-key`, `appinsights-connection-string`.
  **`field-encryption-key` must never change**: stored integration credentials depend on it.
- **Cloudflare**: Workers `tailord-web-prod` / `-stg` are deployed by `wrangler` from
  `.github/workflows/deploy-azure.yml`. Workers VPC services `tailord-api-prod` / `-stg` and the
  tunnels are created in the Cloudflare dashboard.
- **Kept storage accounts** `tailordprod` and `tailordstaging` were moved from the old group;
  Terraform adopts them under the same names.

## How deploys and Terraform share the apps

CI deploys with `az containerapp update --image ... --revision-suffix ...` and then promotes the
revision. The module ignores the image, revision suffix and traffic split, so `terraform apply`
never undoes a deploy. Terraform changes to env vars, secrets, scale or resources create a new
revision that takes no traffic until the next deploy promotes it.

## Adopting the hand-built resources (first apply only)

`infra/project/imports.tf` holds `import` blocks for everything created by hand. After the first
successful apply, delete that file; the imports are then recorded in state and `plan` is empty.

## Grafana (on demand)

Grafana is shared and runs only while investigating (see `sic-platform/grafana/README.md`).
Tailord's dashboards live here in `observability/dashboards/prod/` and deploy into a `tailord`
folder:

    ../sic-platform/scripts/grafana-postgres-datasource.sh tailord prod
    ../sic-platform/scripts/grafana-deploy-dashboards.sh tailord observability/dashboards/prod

The old `infra/providers/azure/scripts/{bootstrap,deploy}-dashboards.sh` are replaced by these.
