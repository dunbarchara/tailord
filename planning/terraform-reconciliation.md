# Terraform reconciliation and old-stack cleanup

**Status: done (2026-12).** The platform stack lives in the `sic-platform` repo and Tailord's stack in `infra/project/`; both are applied and plan clean. The old group, state account and `infra/providers/azure/` are retired. This file is kept as the brief the work followed, so the paths below describe the old layout.

## Why this matters beyond Tailord

Tailord was moved by hand (with `az`) from a single-project stack to a shared-platform layout. Crowspeak and later projects will use the same layout. The Terraform written now is the template every future project copies, so the structure decisions here matter more than the Tailord-specific details. Make them deliberately, and prefer a layout where adding a project means adding one small file, not copying 1,500 lines.

Read first, in this order:
1. `planning/private/platform-framework.md` (gitignored; the design: shared platform vs per-project split, naming, capacity, cost, rules). If it is missing, ask the user for it.
2. `CLAUDE.md`, "Infrastructure" section (current resource table).
3. `planning/private/migration/` (gitignored; the scripts that created the new resources, which show exact settings: SKUs, flags, role assignments, secret names).

## What exists today

The old stack is described by `infra/providers/azure/*.tf` (single resource group `tailord`, state in storage account `tailordtfstate`, key `tailord.tfstate`). It no longer matches reality. **Do not run `terraform apply` or `terraform destroy` against it.** Its state also owns resources we are keeping (the two blob storage accounts, Cloudflare DNS records), and `apply` would recreate old resources.

The new stack was created by hand and is live. Tailord serves production traffic from it.

### Resource group `sic-platform` (shared)

| Type | Name | Notes |
|---|---|---|
| Postgres Flexible Server | `sic-platform-pg` | B1ms, v16, admin `sicadmin`; `VECTOR` allow-listed; firewall rule `allow-azure-services` (0.0.0.0); databases `tailord_prod`, `tailord_staging` with matching roles |
| Container registry | `sicplatformacr` | Basic; repo `tailord-api` |
| Foundry (AI Services) | `sic-platform-foundry` | canadacentral; deployments `gpt-5.4`(150) `gpt-5.4-mini`(150) `gpt-5.4-nano`(250) `gpt-6-luna`(125) `gpt-6.1-terra`(125) `gpt-6.2-sol`(125) `text-embedding-3-small`(500) `gpt-4o-mini-transcribe`(600) |
| Foundry (AI Services) | `sic-platform-foundry-eus2` | eastus2; deployment `gpt-4o-mini-tts`(300). Speech models are not available in canadacentral for this subscription |
| Container Apps environments | `platform-env-prod`, `platform-env-stg` | log destination `platform-logs` |
| Container Apps | `platform-tunnel-prod`, `platform-tunnel-stg` | `cloudflared` connector, token in a Container Apps secret, min 1 replica, project-agnostic |
| Log Analytics | `platform-logs` | 30-day retention, 2 GB/day cap |
| Azure Monitor workspace | `platform-amp` | managed RG `MA_platform-amp_canadacentral_managed` is automatic |
| Action group | `platform-alerts` | |
| Storage account | `sicplatformtfstate` | Terraform state; container `tfstate` |

### Resource group `sic-tailord` (project)

| Type | Name | Notes |
|---|---|---|
| Container Apps | `tailord-api-prod`, `tailord-api-stg` | internal ingress, port 8000, apps live in `sic-tailord` but use the environments in `sic-platform` (full environment resource ID) |
| Container Apps jobs | `tailord-migrate-prod`, `tailord-migrate-stg` | run `alembic upgrade head` once per deploy; started by the deploy workflow |
| Key Vaults | `sic-tailord-kv-prod`, `sic-tailord-kv-stg` | RBAC, purge protection, 7-day soft delete; secret names have no env prefix |
| Managed identities | `tailord-id-prod`, `tailord-id-stg` | |
| Storage accounts | `tailordprod`, `tailordstaging` | Hot, LRS, container `uploads`, CORS for browser PUT. Kept from the old stack (moved with `az resource move`) |
| Application Insights | `tailord-appi` | workspace-based, on `platform-logs` |
| Smart Detector rule | `Failure Anomalies - tailord-appi` | auto-created by Azure; its action group is in the old `tailord` group, so it must be replaced (see below) |

### Role assignments and other things not in the tables

Created by hand and must be imported or recreated as `azurerm_role_assignment` resources. The migration script `3-tailord.sh` is the source of truth for exactly which. In outline:
- each project identity: read secrets on its own vault only; `AcrPull` on `sicplatformacr`; Foundry user on `sic-platform-foundry`; metrics publisher on `platform-amp`; blob data access on its own environment's storage account only
- the user (admin): Key Vault Secrets Officer on both vaults
- the GitHub Actions app registration `tailord-github-actions`: Contributor on `sic-tailord`; `AcrPush` and `AcrDelete` on `sicplatformacr`. Its federated credentials (one per GitHub environment: `production-azure`, `staging-azure`) were created before this migration; check `infra/providers/azure/iam.tf` for how they are modeled today.

### Not Azure

- Cloudflare Workers `tailord-web-prod` and `tailord-web-stg` are deployed by `wrangler` from `.github/workflows/deploy-azure.yml` and `frontend/wrangler.jsonc`. Do **not** put the Workers themselves in Terraform; wrangler owns their code, routes and custom domains.
- Cloudflare tunnels `platform-tunnel-prod` and `platform-tunnel-stg` and the Workers VPC services `tailord-api-prod` and `tailord-api-stg` were created in the dashboard. Decide whether the Cloudflare provider can and should own them (provider support for Workers VPC may be incomplete).
- Cloudflare DNS: the apex and `staging` records were deleted by hand (Workers custom domains create their own). `www` remains. The old stack's `cloudflare_dns_record` resources are out of date.
- GitHub environment secrets (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, Azure login values) are set by hand.
- Key Vault secret **values** were copied by script. Never let secret values enter Terraform state or the repo. The `FIELD_ENCRYPTION_KEY` in each vault must not change; changing it makes stored integration credentials unreadable.
- The Postgres admin password lives in the user's password manager. Do not store it in state; use a sensitive variable or ignore changes to it.

## Design decisions to make (the point of this work)

1. **Layout.** Suggested starting point, to be challenged: `infra/platform/` (the shared stack), `infra/modules/project/` (a reusable module: resource group, identities, vaults, storage, App Insights, Container Apps, migration jobs, role assignments), and `infra/projects/<name>/` (a small file per project that calls the module). Adding crowspeak should be a few dozen lines plus its state key. The AWS provider directory is legacy and stays untouched (see `CLAUDE.md`).
2. **State.** One state per stack in `sicplatformtfstate` (`platform.tfstate`, `tailord.tfstate`, `crowspeak.tfstate`). Think about how a project stack reads platform outputs (remote state data source versus looking resources up by name) and which is less fragile.
3. **What the project module owns versus the platform.** For example: the project's Postgres database and role (the `postgresql` provider needs network access to the server; scripts may be a better fit), the project's Foundry deployments (shared account, shared quota), and its VPC service.
4. **Providers.** `azurerm` lacks or lags some resources (Container Apps jobs, some Foundry settings). Decide where `azapi` is justified. Use Terraform 1.5+ `import` blocks so imports are reviewable.
5. **Naming and tags.** Names follow the framework doc: `<prefix>-<platform|project>-<type>-<env>`, prefix `sic` only on globally unique names, `prod`/`stg`. Encode these in locals or the module, not by hand.
6. **CI.** Today `checkov` runs on Terraform in `make check-infra`. Keep that working. There is no Terraform deploy workflow; decide whether to add plan-on-PR (read-only) without adding an apply path that can break production.

## Work plan

1. Write the new stacks and import every resource above until `terraform plan` shows **no changes** for each stack. Verify with the real resources; do not trust the migration scripts blindly where they differ from reality (`az ... show`).
2. Port the monitoring from `infra/providers/azure/monitoring.tf` to the new stack, retargeted at `platform-logs`, `tailord-appi` and `platform-alerts`: the three metric alerts (container restart, memory pressure, no healthy replicas), the log alerts (backend error rate, generation failure spike, LLM timeout spike), and the Log Analytics quota alert. The old log alerts match any app name containing `backend-prod`; update them for the `tailord-api-prod` naming, and make sure `crowspeak-api-prod` will not trigger Tailord's alerts. Grafana is defined but not running; leave it out or keep it disabled.
3. Replace the auto-created Smart Detector rule with `tailord-failure-anomalies` (type `FailureAnomaliesDetector`, Sev3, 1-minute frequency, scoped to `tailord-appi`, action group `platform-alerts`), then delete `Failure Anomalies - tailord-appi`. Do this **before** the old `tailord` group is deleted, because the automatic rule's action group lives there.
4. Optionally add a lifecycle rule on the two storage accounts (move blobs to Cool 30 days after last modification). The saving is tiny; skip it if it adds noise.
5. Move state: create `tailord.tfstate` and `platform.tfstate` in `sicplatformtfstate`. Remove old resources from the old state (`terraform state rm`) or abandon that state entirely; either way nothing from it may be applied.
6. Run `planning/private/migration/8-cleanup.sh` (the user runs it; it deletes the old `tailord` group, with a preflight check and a typed confirmation). Foundry accounts are deleted and purged there. The old Key Vault `tailord-kv` has purge protection and will remain soft-deleted for 7 days.
7. Delete the old `tailord-tfstate` resource group and `tailordtfstate` once the old state is no longer needed.
8. Update `CLAUDE.md` (Infrastructure section), `infra/providers/azure/BOOTSTRAP.md` (or its replacement), and the framework doc to describe the new layout and how to add a project.

## Constraints

- The user creates and deletes Azure resources themselves (`az`); Terraform reconciles afterward. Do not run `terraform apply`, `az ... delete` or any destructive command without the user typing it or giving explicit approval.
- Do not commit or push; the user does that.
- Never put secrets, subscription IDs, `*.internal` hostnames or real email addresses in tracked files. Details for those live in `planning/private/`.
- No real users are on any project, so downtime during this work is acceptable, but keep the live Tailord deployment working.

## Definition of done

- `terraform plan` is empty for the platform stack and the Tailord project stack.
- A new project can be added by creating one small project file (verified with a dry run for `crowspeak`, which already has an empty `crowspeak` resource group that should become `sic-crowspeak`).
- Alerts and the Smart Detector replacement exist in the new stack.
- The old `tailord` group and `tailord-tfstate` group are gone.
- Docs describe how to add a project.

## Next work after this (separate)

Workers CPU budget and bundle trimming for Tailord: see the last section of `planning/private/platform-framework.md`.
