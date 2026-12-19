#!/usr/bin/env bash
# Smoke test of a deployed version (C4b): is the version that was asked for running, and does
# the whole path work on real data? Used by .github/workflows/deploy.yml after each deploy and
# rollback; it can also be run by hand against any running instance.
#
#   deploy/smoke.sh <version> [api-url] [web-url]
#   deploy/smoke.sh v0.1.0 http://127.0.0.1:18000 http://127.0.0.1:13000
#   EXPECT_IRF_COVERAGE=0.95 deploy/smoke.sh v1.0.0   # also: IRF opens at least this far
#
# Needs curl and jq. Each check prints one line; the first failing check stops the script with a
# non-zero exit. Checks for endpoints that a version doesn't have yet (read from its OpenAPI) are
# skipped and say so, so the same script also checks older versions after a rollback.
set -euo pipefail

version="${1:?usage: deploy/smoke.sh <version> [api-url] [web-url]}"
api="${2:-http://127.0.0.1:18000}"
web="${3:-http://127.0.0.1:13000}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

pass() { echo "ok    $*"; }
skip() { echo "skip  $*"; }
fail() { echo "FAIL  $*" >&2; exit 1; }

# 1. The running api is the version that was deployed, not a leftover or a "dev" build.
running=$(curl -fsS "$api/health" | jq -r .version) || fail "api /health does not answer"
[ "$running" = "$version" ] || fail "api reports version $running, expected $version"
pass "api /health reports $version"

curl -fsS -o /dev/null "$web/" || fail "web / does not answer"
curl -fsS -o /dev/null "$web/api/health" || fail "web /api/health does not answer"
pass "web answers"

# 2. The corpus is loaded: IRF, the root fund of the demo, has a run that look-through may use.
curl -fsS "$api/documents?limit=200" > "$tmp/documents.json" || fail "GET /documents failed"
total=$(jq .total "$tmp/documents.json")
[ "$total" -gt 0 ] || fail "no documents: the corpus was not loaded"
irf=$(jq -r '[.items[] | select(.original_filename | startswith("IRF_"))][0].id // empty' \
  "$tmp/documents.json")
[ -n "$irf" ] || fail "IRF is not among the $total documents"
pass "$total documents, IRF is document $irf"

curl -fsS "$api/documents/$irf/holdings?only_ok=true" > "$tmp/irf.json" \
  || fail "IRF has no run that look-through may use (holdings?only_ok=true)"
rows=$(jq '.holdings | length' "$tmp/irf.json")
bases=$(jq -r '[.holdings[].weight_basis] | unique | join(",")' "$tmp/irf.json")
[ "$rows" -gt 0 ] || fail "IRF's run has no holdings"
[ "$bases" = total ] || fail "IRF's weights are on basis '$bases', expected total (FTD)"
pass "IRF: $rows holdings on the total basis"

# 3. The review screen's PDF panel: web -> api -> object storage, a real PDF comes back.
type=$(curl -fsS -o "$tmp/irf.pdf" -w '%{content_type}' "$web/api/documents/$irf/pdf") \
  || fail "web cannot serve IRF's PDF"
[ "$type" = application/pdf ] || fail "IRF's PDF came back as $type"
# Readers look for %PDF- in the first 1 KB: a version that still serves the stored KAP file
# with its 27-byte wrapper (decision 0011, before #43) passes, so a rollback to it does too.
head -c 1024 "$tmp/irf.pdf" | LC_ALL=C grep -aq "%PDF-" || fail "IRF's PDF has no %PDF- header"
pass "IRF's PDF reaches the review screen ($(wc -c < "$tmp/irf.pdf" | tr -d ' ') bytes)"

# 4. Look-through, once the version has the endpoint (#45).
curl -fsS "$api/openapi.json" > "$tmp/openapi.json" || fail "GET /openapi.json failed"
if jq -e '.paths | has("/funds/{fund_code}/exposure")' "$tmp/openapi.json" > /dev/null; then
  curl -fsS "$api/funds/IRF/exposure" > "$tmp/exposure.json" || fail "GET /funds/IRF/exposure failed"
  basis=$(jq -r .weight_basis "$tmp/exposure.json")
  [ "$basis" = total ] || fail "IRF's exposure is on basis '$basis', expected total"
  coverage=$(jq .coverage "$tmp/exposure.json")
  pass "IRF look-through: status $(jq -r .status "$tmp/exposure.json"), coverage $coverage"
  # 5. The numbers are the reviewed ones (#99): with the review decisions loaded (#91), IRF opens
  # at least this far. Set by the deploy for versions that load them; unset, nothing is checked.
  if [ -n "${EXPECT_IRF_COVERAGE:-}" ]; then
    awk -v got="$coverage" -v want="$EXPECT_IRF_COVERAGE" 'BEGIN { exit !(got + 0 >= want + 0) }' \
      || fail "IRF opens at coverage $coverage, expected at least $EXPECT_IRF_COVERAGE"
    pass "IRF coverage $coverage is at least $EXPECT_IRF_COVERAGE (review decisions loaded)"
  else
    skip "IRF coverage: no EXPECT_IRF_COVERAGE for $version"
  fi
else
  skip "look-through: $version has no /funds/{fund_code}/exposure yet"
fi

echo "smoke test passed for $version"
