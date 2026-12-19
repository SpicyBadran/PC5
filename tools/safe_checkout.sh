#!/usr/bin/env bash
# Partial-clone checkout for CI. Configure sparse exclusions before any checkout,
# require protocol-v2 blob filtering, and fail closed if a protected blob appears.
set -euo pipefail

fail() { printf 'safe-checkout: refusing: %s\n' "$*" >&2; exit 1; }

workspace=${GITHUB_WORKSPACE:-}
server=${GITHUB_SERVER_URL:-https://github.com}
repository=${GITHUB_REPOSITORY:-}
ref=${SAFE_CHECKOUT_REF:-${GITHUB_REF:-}}
expected_sha=${SAFE_CHECKOUT_SHA:-${GITHUB_SHA:-}}
remote=${SAFE_CHECKOUT_REMOTE:-}
run_temp=${RUNNER_TEMP:-${TMPDIR:-/tmp}}
[[ -n "$workspace" && -n "$repository" && -n "$ref" && -n "$expected_sha" ]] \
  || fail 'GITHUB_WORKSPACE, GITHUB_REPOSITORY, ref and SHA are required'

# GitHub's Windows runner exposes Windows paths to Git Bash; normalise them once.
if command -v cygpath >/dev/null 2>&1; then
  workspace=$(cygpath -u "$workspace")
  run_temp=$(cygpath -u "$run_temp")
  [[ -n "${GITHUB_ENV:-}" ]] && github_env=$(cygpath -u "$GITHUB_ENV") || github_env=
else
  github_env=${GITHUB_ENV:-}
fi
mkdir -p "$workspace" "$run_temp"
[[ -z "$(find "$workspace" -mindepth 1 -maxdepth 1 -print -quit)" ]] \
  || fail 'workspace is not empty; refusing to reuse an ordinary checkout'

remote=${remote:-${server%/}/$repository.git}
export GIT_LFS_SKIP_SMUDGE=1

git init --quiet "$workspace"
git -C "$workspace" remote add origin "$remote"
git -C "$workspace" config remote.origin.promisor true
git -C "$workspace" config remote.origin.partialclonefilter blob:none
git -C "$workspace" config core.sparseCheckout true
git -C "$workspace" config core.sparseCheckoutCone false

# These are the only protected paths identified from repository tree names. No path
# listed here is opened, hashed, copied, or materialised by this script.
protected_paths=(
  'PS5UPDATE.PUP'
  'PS5_EDM-04X_REBUILT.bin'
  'ps5-kernel-qemu-main.zip'
)
cat >"$workspace/.git/info/sparse-checkout" <<'SPARSE'
/*
!PS5UPDATE.PUP
!PS5_EDM-04X_REBUILT.bin
!ps5-kernel-qemu-main.zip
SPARSE

# Negotiate filter support before asking for any objects. A server that does not
# advertise protocol-v2 `filter` is refused before fetch; no unfiltered fallback.
capability_trace="$run_temp/pc5-filter-capabilities.$$"
fetch_stderr="$run_temp/pc5-filter-fetch.$$"
trap 'rm -f "$capability_trace" "$fetch_stderr"' EXIT
if ! GIT_TRACE_PACKET="$capability_trace" git -C "$workspace" -c protocol.version=2 \
     ls-remote origin "$ref" >/dev/null 2>&1; then
  fail 'could not negotiate Git protocol-v2 capabilities'
fi
if ! grep -E 'fetch=[^[:cntrl:]]*([[:space:]])filter([[:space:]]|$)' "$capability_trace" >/dev/null; then
  fail 'remote does not advertise the blob-filter capability; no fetch or checkout attempted'
fi

if ! GIT_TRACE_PACKET="$capability_trace" git -C "$workspace" -c protocol.version=2 \
     fetch --no-tags --filter=blob:none origin "$ref" 2>"$fetch_stderr"; then
  cat "$fetch_stderr" >&2
  fail 'filtered fetch failed'
fi
if grep -Eiq 'filtering not recognized|filter.*ignored|server does not support.*filter' "$fetch_stderr"; then
  cat "$fetch_stderr" >&2
  fail 'remote did not honor the requested blob filter'
fi
fetched_sha=$(git -C "$workspace" rev-parse --verify FETCH_HEAD^{commit}) \
  || fail 'fetch did not provide a commit'
actual_sha=$expected_sha
if [[ "${SAFE_CHECKOUT_ALLOW_ANCESTOR_SHA:-false}" == "true" ]]; then
  GIT_NO_LAZY_FETCH=1 git -C "$workspace" cat-file -e "$expected_sha^{commit}" \
    || fail "target $expected_sha is not present in the fetched history"
  git -C "$workspace" merge-base --is-ancestor "$expected_sha" "$fetched_sha" \
    || fail "target $expected_sha is not an ancestor of fetched ref $fetched_sha"
else
  [[ "$fetched_sha" == "$expected_sha" ]] \
    || fail "fetched $fetched_sha, expected triggering commit $expected_sha"
fi

check_protected_blobs_absent() {
  local commit=$1 path revisions revision oid
  local -A checked_oids=()
  for path in "${protected_paths[@]}"; do
    # Walk path history using commit/tree metadata only. Resolve each distinct historical
    # blob id, then ask only whether that object exists; never open or stream its bytes.
    revisions=$(GIT_NO_LAZY_FETCH=1 git -C "$workspace" log --format=%H "$commit" -- "$path") \
      || fail "cannot inspect protected-path history for $path without lazy fetching"
    while IFS= read -r revision; do
      [[ -n "$revision" ]] || continue
      oid=$(GIT_NO_LAZY_FETCH=1 git -C "$workspace" rev-parse "$revision:$path" 2>/dev/null) || continue
      [[ -n "${checked_oids[$oid]:-}" ]] && continue
      checked_oids[$oid]=1
      # GIT_NO_LAZY_FETCH prevents this metadata-only existence probe from fetching a
      # promisor object. The object body is never requested or emitted.
      if GIT_NO_LAZY_FETCH=1 git -C "$workspace" cat-file -e "$oid" 2>/dev/null; then
        fail "protected blob for $path is present in the local object store"
      fi
    done <<<"$revisions"
  done
}

# Both the fetched tip and the exact requested commit must lack protected blobs.
check_protected_blobs_absent "$fetched_sha"
check_protected_blobs_absent "$actual_sha"
# Fetch full commit/tree history (no --depth); sparse rules are already active. Checkout
# may lazily obtain only blobs needed by included paths.
unset GIT_NO_LAZY_FETCH
git -C "$workspace" checkout --quiet --detach "$actual_sha"

for path in "${protected_paths[@]}"; do
  [[ ! -e "$workspace/$path" ]] || fail "protected path materialised: $path"
done
check_protected_blobs_absent "$actual_sha"

for path in README.md Makefile app/src/PC5.Core/PC5.Core.csproj \
            docs/BUILDING.md tests/test_safe_ci.py tools/safe_test_runner.py; do
  [[ -f "$workspace/$path" ]] || fail "required safe source path is unavailable: $path"
done

# Keep later tools from lazy-fetching an excluded promisor blob; citation checks need
# commits/trees, and all explicit follow-up fetches inherit blob:none from remote config.
if [[ -n "$github_env" ]]; then
  {
    printf 'GIT_LFS_SKIP_SMUDGE=1\n'
    printf 'GIT_NO_LAZY_FETCH=1\n'
  } >>"$github_env"
fi

# The evidence-filing and paused progress jobs may need to push. Configure credentials
# only when an explicit workflow permission supplied a token; never print it.
if [[ -n "${SAFE_CHECKOUT_TOKEN:-}" ]]; then
  auth=$(printf 'x-access-token:%s' "$SAFE_CHECKOUT_TOKEN" | base64 | tr -d '\r\n')
  git -C "$workspace" config --local "http.${server}/.extraheader" "AUTHORIZATION: basic $auth"
fi

printf 'safe-checkout: fetched %s and checked out %s with blob:none; sparse exclusions active; history available; protected paths absent\n' "$fetched_sha" "$actual_sha"
