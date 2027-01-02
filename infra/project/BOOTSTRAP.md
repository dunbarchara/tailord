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

## Grafana (on demand)

Grafana is shared and runs only while investigating (see `sic-platform/grafana/README.md`).
Tailord's dashboards live here in `observability/dashboards/prod/` and deploy into a `tailord`
folder:

    ../sic-platform/scripts/grafana-postgres-datasource.sh tailord prod
    ../sic-platform/scripts/grafana-deploy-dashboards.sh tailord observability/dashboards/prod

## GitHub Actions secrets

Create the identity as in `sic-platform/BOOTSTRAP.md` section 4 (app `tailord-github-actions`,
subjects `repo:dunbarchara/tailord:environment:production-azure` and `...:staging-azure`). Then add
these to **both** GitHub environments: `AZURE_CLIENT_ID` (the app's client ID), `AZURE_TENANT_ID`
and `AZURE_SUBSCRIPTION_ID`. Both environments use the same identity; they are separate so
protection rules (for example required reviewers on production) can differ.

## GitHub App (repository integration)

One app per environment, each with its own key and webhook secret.

1. GitHub Settings, Developer Settings, GitHub Apps, New GitHub App ("Tailord", and a staging copy).
2. Homepage `https://tailord.app`. Callback `https://tailord.app/api/auth/github/callback`
   (staging: the `staging.tailord.app` equivalent; add `http://localhost:3000/...` for local dev).
3. Webhook URL `https://tailord.app/api/integrations/github/webhook`; secret from
   `openssl rand -hex 32`.
4. Repository permissions, read-only: Pull requests, Contents, Metadata. Subscribe to Pull request
   events. Installable only on this account. Do not enable "Request user authorization (OAuth)
   during installation": Tailord uses installation tokens scoped to the repos the user grants.
5. Note the App ID (a literal in `infra/project/main.tf`; it is public) and generate a private key.
6. Store the key as `github-app-private-key` and the secret as `github-app-webhook-secret` in the
   matching vault (`az keyvault secret set --vault-name sic-tailord-kv-prod --name ... --file ...`).

Installation IDs are stored per user when they install the app; nothing manual.

## First admin accounts (once, after the first deploy)

New sign-ins land on `/pending` and nobody is admin. Sign in once to create your user row, then
connect to the database as an administrator (add a temporary firewall rule for your IP on
`sic-platform-pg`, and remove it afterwards) and run:

    UPDATE users SET is_admin = true, status = 'approved' WHERE email = 'you@example.com';

Run it against `tailord_prod` (and `tailord_staging` if needed). After that, approvals and
revocations go through the `/admin` page. Locally, `backend/dev_approve.py` does the same.

## Local webhook testing (optional)

A named cloudflared tunnel gives a stable URL for GitHub webhooks:
`cloudflared tunnel login`, `cloudflared tunnel create tailord-dev`,
`cloudflared tunnel route dns tailord-dev dev.tailord.app`, then a `~/.cloudflared/config.yml`
routing `dev.tailord.app` to `http://localhost:3000`, and `cloudflared tunnel run tailord-dev`.
Add `https://dev.tailord.app/api/auth/github/callback` and `.../api/integrations/github/webhook`
to the (staging) GitHub App.
