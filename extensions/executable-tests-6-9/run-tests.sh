#!/usr/bin/env bash
# Executes the tests of the Abstract Test Suites (Annex A) of Parts 6-9
# against the local test deployment (see docker-compose.yml). Starts the
# deployment if it is not running, waits until the API is available and runs
# all applicable tests.
#
# Arguments are passed on to ats/run_ats.py, for example:
#   ./run-tests.sh --part 8
#   ./run-tests.sh --only /conf/sorting
#   ./run-tests.sh --verbose
set -euo pipefail
cd "$(dirname "$0")"

API="http://localhost:7090/ne"

docker compose up -d --wait 2>/dev/null || docker compose up -d

echo "Waiting for $API ..."
for i in $(seq 1 60); do
  if curl -sf -o /dev/null -H "Accept: application/json" "$API"; then
    break
  fi
  if [ "$i" = 60 ]; then
    echo "the server did not become ready; check: docker compose logs server" >&2
    exit 2
  fi
  sleep 2
done

# The deployment publishes the test dataset, so the "test-data" tests apply.
# The server declares the conformance classes of the drafts with the version
# 0.0 in the URI (for example .../ogcapi-features-8/0.0/conf/sorting), which
# --accept-version accepts in addition to the URIs of the standards.
params=()
if [ -f test-parameters.json ]; then
  params=(--parameters test-parameters.json)
fi
exec python3 ats/run_ats.py \
  --landing-page "$API" \
  --test-data \
  --accept-version 0.0 \
  ${params[@]+"${params[@]}"} \
  "$@"
