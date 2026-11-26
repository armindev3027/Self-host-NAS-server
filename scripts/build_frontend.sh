#!/bin/sh
# Called from frontend/ with the installer-selected supported Node version.
set -eu
# Dependency advisories are audited separately in CI. Installation needs only
# lockfile-verified packages, not optional audit/funding network requests.
if ! npm ci --quiet --no-audit --no-fund --fetch-retries=1 --fetch-timeout=30000 --maxsockets=8; then
  echo 'Package download failed. Retrying once with alternate Node network selection; lockfile integrity checks remain enabled.' >&2
  NODE_OPTIONS="${NODE_OPTIONS:-} --no-network-family-autoselection --dns-result-order=ipv4first" \
    npm ci --quiet --no-audit --no-fund --fetch-retries=1 --fetch-timeout=30000 --maxsockets=8
fi
npm run typecheck
npm run build
