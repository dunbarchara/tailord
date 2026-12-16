#!/usr/bin/env bash
# Wait for a new Container Apps revision to run, send it all traffic, then deactivate the rest.
# Usage: promote-revision.sh <app> <resource-group> <revision-suffix>
set -euo pipefail
APP=$1; RG=$2; SUFFIX=$3
REVISION="${APP}--${SUFFIX}"

for i in $(seq 1 24); do
  STATE=$(az containerapp revision show --name "$APP" --resource-group "$RG" \
    --revision "$REVISION" --query "properties.runningState" --output tsv 2>/dev/null || echo "Unknown")
  echo "  attempt $i: $STATE"
  if [ "$STATE" = "Running" ] || [ "$STATE" = "RunningAtMaxScale" ]; then break; fi
  if [ "$i" = "24" ]; then
    echo "ERROR: $APP revision did not reach Running state"
    exit 1
  fi
  sleep 10
done

az containerapp ingress traffic set --name "$APP" --resource-group "$RG" --revision-weight "$REVISION=100"

az containerapp revision list --name "$APP" --resource-group "$RG" \
  --query "[?name!='$REVISION' && properties.active==\`true\`].name" --output tsv | while read -r rev; do
    [ -z "$rev" ] && continue
    echo "Deactivating $rev"
    az containerapp revision deactivate --name "$APP" --resource-group "$RG" --revision "$rev"
  done
