#!/usr/bin/env bash
# Run `alembic upgrade head` once, as a Container Apps job, with the image about to be deployed.
# Usage: run-migrations.sh <job> <resource-group> <image>
set -euo pipefail
JOB=$1; RG=$2; IMAGE=$3

az containerapp job update --name "$JOB" --resource-group "$RG" --image "$IMAGE" --output none
EXEC=$(az containerapp job start --name "$JOB" --resource-group "$RG" --query name --output tsv)
echo "Started $EXEC"

for i in $(seq 1 60); do
  STATUS=$(az containerapp job execution show --name "$JOB" --resource-group "$RG" \
    --job-execution-name "$EXEC" --query "properties.status" --output tsv 2>/dev/null || echo "Unknown")
  echo "  attempt $i: $STATUS"
  case "$STATUS" in
    Succeeded) exit 0 ;;
    Failed|Degraded|Stopped) echo "ERROR: migration $EXEC ended $STATUS (see the job's logs in Log Analytics)"; exit 1 ;;
  esac
  sleep 10
done
echo "ERROR: migration $EXEC did not finish in 10 minutes"
exit 1
