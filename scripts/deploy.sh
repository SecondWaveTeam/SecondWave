#!/usr/bin/env bash
set -euo pipefail

DEFAULT_HEALTH_URL="https://second-wave-dksl.mia0.amvera.tech"
REMOTE="amvera"
TARGET="master"
BRANCH=""
HEALTH_URL="${DEFAULT_HEALTH_URL}"
SKIP_HEALTH_CHECK=0
SKIP_TESTS=0
DRY_RUN=0
HEALTH_TIMEOUT_SEC=180
HEALTH_INTERVAL_SEC=5

usage() {
  cat <<'EOF'
Usage: scripts/deploy.sh [options]

Safely test and push Second Wave to Amvera Cloud (single-command deploy).

Options:
  --branch <branch>     Local Git branch to push (default: current branch; must match
                        checked-out HEAD unless --skip-tests is passed)
  --remote <name>       Git remote name (default: amvera)
  --target <branch>     Remote target branch (default: master)
  --health-url <url>    https:// base URL to poll GET <url>/api/health after push
                        (default: https://second-wave-dksl.mia0.amvera.tech) until
                        HTTP 200 + JSON {"status":"ok"} (verifies endpoint liveness
                        only; during an Amvera rebuild the previous container may still
                        answer before the new build finishes rolling out)
  --no-health-check     Skip post-push /api/health verification
  --skip-tests          Skip local pytest run before pushing
  --dry-run             Print planned push/health actions without pushing
  -h, --help            Show this help message and exit

Examples:
  ./scripts/deploy.sh
  ./scripts/deploy.sh --dry-run
  ./scripts/deploy.sh --branch main --remote amvera --target master
EOF
}

die() {
  printf 'Error: %s\n' "$1" >&2
  exit 1
}

require_arg() {
  local flag="$1"
  local value="${2-}"
  if [[ -z "${value}" || "${value}" == -* ]]; then
    die "Option ${flag} requires a value. Run with --help for usage."
  fi
}

is_healthy_json() {
  local body="$1"
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import json, sys; data = json.loads(sys.stdin.read()); sys.exit(0 if isinstance(data, dict) and data.get("status") == "ok" else 1)' <<<"${body}" 2>/dev/null
  elif command -v uv >/dev/null 2>&1; then
    uv run python -c 'import json, sys; data = json.loads(sys.stdin.read()); sys.exit(0 if isinstance(data, dict) and data.get("status") == "ok" else 1)' <<<"${body}" 2>/dev/null
  else
    return 1
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --branch)
      require_arg "$1" "${2-}"
      BRANCH="$2"
      shift 2
      ;;
    --remote)
      require_arg "$1" "${2-}"
      REMOTE="$2"
      shift 2
      ;;
    --target)
      require_arg "$1" "${2-}"
      TARGET="$2"
      shift 2
      ;;
    --health-url)
      require_arg "$1" "${2-}"
      HEALTH_URL="$2"
      shift 2
      ;;
    --no-health-check)
      SKIP_HEALTH_CHECK=1
      HEALTH_URL=""
      shift
      ;;
    --skip-tests)
      SKIP_TESTS=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "Unknown option: $1. Run with --help for usage."
      ;;
  esac
done

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die "Not inside a Git repository."
cd "${REPO_ROOT}"

if [[ -z "${BRANCH}" ]]; then
  BRANCH="$(git symbolic-ref --quiet --short HEAD)" || die "Detached HEAD detected. Pass --branch <branch> explicitly."
fi

git show-ref --verify --quiet "refs/heads/${BRANCH}" || die "Local branch '${BRANCH}' (refs/heads/${BRANCH}) does not exist."
git check-ref-format "refs/heads/${TARGET}" >/dev/null 2>&1 || die "Invalid target branch name: '${TARGET}'."

if [[ "${SKIP_HEALTH_CHECK}" -eq 0 && -n "${HEALTH_URL}" && ! "${HEALTH_URL}" =~ ^https:// ]]; then
  die "--health-url must start with https:// (Amvera serves the app over HTTPS)."
fi

# 1. Working tree check
if [[ -n "$(git status --porcelain)" ]]; then
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    printf '[dry-run] Warning: working tree has uncommitted changes (would block real deploy).\n'
  else
    die "Working tree has uncommitted changes. Commit or stash them before deploying."
  fi
fi

# 2. Offline test suite (must test the exact commit being pushed)
if [[ "${SKIP_TESTS}" -eq 0 ]]; then
  BRANCH_SHA="$(git rev-parse --verify "refs/heads/${BRANCH}")"
  HEAD_SHA="$(git rev-parse --verify HEAD)"
  if [[ "${BRANCH_SHA}" != "${HEAD_SHA}" ]]; then
    die "Local branch '${BRANCH}' (${BRANCH_SHA:0:8}) does not match checked-out HEAD (${HEAD_SHA:0:8}). Check out '${BRANCH}' so pytest tests the exact commit being pushed, or pass --skip-tests."
  fi

  if command -v uv >/dev/null 2>&1; then
    printf 'Running tests: uv run --with-requirements requirements.txt pytest -q tests/\n'
    uv run --with-requirements requirements.txt pytest -q tests/
  elif command -v pytest >/dev/null 2>&1; then
    printf 'Running tests: pytest -q tests/\n'
    pytest -q tests/
  else
    die "Neither 'uv' nor 'pytest' is available in PATH. Install one or pass --skip-tests."
  fi
else
  printf 'Skipping local tests (--skip-tests).\n'
fi

# 3. Verify remote exists (do not echo remote URL to avoid exposing embedded tokens)
if ! git remote get-url "${REMOTE}" >/dev/null 2>&1; then
  printf 'Error: Git remote "%s" is not configured.\n' "${REMOTE}" >&2
  printf 'Add it once using the repository URL from the Amvera dashboard:\n' >&2
  printf '  git remote add %s <url-from-amvera-dashboard>\n' "${REMOTE}" >&2
  exit 1
fi

# 4. Push to Amvera with unambiguous refspec
REFSPEC="refs/heads/${BRANCH}:refs/heads/${TARGET}"
if [[ "${DRY_RUN}" -eq 1 ]]; then
  printf '[dry-run] Would run: git push %s %s\n' "${REMOTE}" "${REFSPEC}"
else
  printf 'Deploying %s -> %s (%s)...\n' "${BRANCH}" "${REMOTE}" "${REFSPEC}"
  git push "${REMOTE}" "${REFSPEC}"
fi

# 5. Optional health check (liveness only)
if [[ -n "${HEALTH_URL}" ]]; then
  HEALTH_ENDPOINT="${HEALTH_URL%/}/api/health"
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    printf '[dry-run] Would poll: GET %s until HTTP 200 + JSON {"status":"ok"} (timeout %ss; liveness only)\n' "${HEALTH_ENDPOINT}" "${HEALTH_TIMEOUT_SEC}"
  else
    command -v curl >/dev/null 2>&1 || die "'curl' is required for --health-url polling."
    if ! command -v python3 >/dev/null 2>&1 && ! command -v uv >/dev/null 2>&1; then
      die "'python3' or 'uv' is required to strictly validate JSON health responses."
    fi
    printf 'Polling %s for liveness (timeout %ss; verify new build rollout in Amvera dashboard)...\n' "${HEALTH_ENDPOINT}" "${HEALTH_TIMEOUT_SEC}"
    DEADLINE=$((SECONDS + HEALTH_TIMEOUT_SEC))
    LAST_STATUS="none"
    while (( SECONDS < DEADLINE )); do
      RESPONSE="$(curl -sS --max-time 10 -w '\n%{http_code}' "${HEALTH_ENDPOINT}" 2>/dev/null || true)"
      HTTP_CODE="${RESPONSE##*$'\n'}"
      BODY="${RESPONSE%$'\n'*}"
      if [[ -n "${HTTP_CODE}" ]]; then
        LAST_STATUS="${HTTP_CODE}"
      fi
      if [[ "${HTTP_CODE}" == "200" ]] && is_healthy_json "${BODY}"; then
        printf 'Health liveness check passed: %s -> HTTP 200 with JSON status="ok" (confirm new build rollout in Amvera dashboard).\n' "${HEALTH_ENDPOINT}"
        exit 0
      fi
      sleep "${HEALTH_INTERVAL_SEC}"
    done
    die "Health check timed out after ${HEALTH_TIMEOUT_SEC}s for ${HEALTH_ENDPOINT} (last HTTP status: ${LAST_STATUS})."
  fi
fi

printf 'Deploy finished successfully.\n'
