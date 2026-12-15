#!/usr/bin/env bash
# Deploys or upgrades the complete application with Helm.
set -euo pipefail

RELEASE="webapp"
NAMESPACE="eslpkx"
CHART_DIR="$(cd "$(dirname "$0")" && pwd)/helm/webapp"

# 1. Check that Helm is installed
if ! command -v helm >/dev/null 2>&1; then
  echo "ERROR: helm is not installed or not on PATH." >&2
  exit 1
fi

# 2./3. Install the release if it does not exist, otherwise upgrade it
if helm status "$RELEASE" -n "$NAMESPACE" >/dev/null 2>&1; then
  echo ">>> Release '$RELEASE' exists in namespace '$NAMESPACE' - upgrading"
else
  echo ">>> Release '$RELEASE' not found - installing into namespace '$NAMESPACE'"
fi

# 4. Use the dedicated namespace (created by Helm if missing)
helm upgrade --install "$RELEASE" "$CHART_DIR" \
  --namespace "$NAMESPACE" \
  --create-namespace

# 5. Show the status of the release
echo
helm status "$RELEASE" -n "$NAMESPACE"
