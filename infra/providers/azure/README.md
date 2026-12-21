# LEGACY: do not apply

This directory describes the single-project stack Tailord ran on before the move to the shared
platform. It no longer matches reality. **Never run `terraform apply` or `terraform destroy`
here**: the apply would recreate old resources, and its state still lists resources that were
moved to the new stack.

The live infrastructure is described by:

- `sic-platform/platform/` (shared platform)
- `infra/project/` (Tailord's stack, which calls `sic-platform/modules/project`)

This directory is kept only until the old state is retired, then it can be deleted.
