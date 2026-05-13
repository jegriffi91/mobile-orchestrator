#!/usr/bin/env bash
# bin/setup.sh — bootstrap mobile-orchestrator on a fresh Mac.
#
# Idempotent. Run as many times as you want; it skips work that's already done
# and only shouts about what's still missing.
#
# Usage:
#   bin/setup.sh                # full setup
#   bin/setup.sh --skip-tests   # skip the smoke pytest run (faster)
#   bin/setup.sh --skip-audit   # skip pip-audit

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

SKIP_TESTS=0
SKIP_AUDIT=0
for arg in "$@"; do
    case "${arg}" in
        --skip-tests) SKIP_TESTS=1 ;;
        --skip-audit) SKIP_AUDIT=1 ;;
        -h|--help)
            sed -n '2,12p' "$0" | sed 's/^# \?//'
            exit 0
            ;;
        *) echo "unknown arg: ${arg}"; exit 2 ;;
    esac
done

# ---- colors ---------------------------------------------------------------------------------

if [[ -t 1 ]]; then
    G='\033[0;32m'; R='\033[0;31m'; Y='\033[1;33m'; B='\033[0;34m'; D='\033[2m'; N='\033[0m'
else
    G=''; R=''; Y=''; B=''; D=''; N=''
fi

say()  { printf "${B}==>${N} %s\n" "$*"; }
ok()   { printf "  ${G}✓${N} %s\n" "$*"; }
warn() { printf "  ${Y}!${N} %s\n" "$*"; }
err()  { printf "  ${R}✗${N} %s\n" "$*"; }
hint() { printf "    ${D}%s${N}\n" "$*"; }

# ---- 1. prereq tools -----------------------------------------------------------------------

say "Checking prerequisites"
missing=()
install_hint() {
    case "$1" in
        uv)      echo "brew install uv" ;;
        gh)      echo "brew install gh" ;;
        git)     echo "(should come with Xcode CLT) xcode-select --install" ;;
        node)    echo "brew install node" ;;
        copilot) echo "ask your org how Copilot CLI is distributed (npm install -g @github/copilot, or an installer)" ;;
        jq)      echo "brew install jq    # optional, used for artifact inspection" ;;
        *)       echo "(unknown tool)" ;;
    esac
}
# Hard required: uv, gh, git, node. Soft (depends on backend choice): copilot. Optional: jq.
for cmd in uv gh git node; do
    if command -v "${cmd}" >/dev/null 2>&1; then
        ok "${cmd}"
    else
        err "${cmd}: not found"
        hint "$(install_hint "${cmd}")"
        missing+=("${cmd}")
    fi
done
for cmd in copilot jq; do
    if command -v "${cmd}" >/dev/null 2>&1; then
        ok "${cmd}"
    else
        warn "${cmd}: not found (needed only if LLM_BACKEND=copilot)"
        hint "$(install_hint "${cmd}")"
    fi
done

if (( ${#missing[@]} > 0 )); then
    echo
    err "Install the missing required tools above, then re-run this script."
    exit 1
fi

# ---- 2. Python deps + entrypoint -----------------------------------------------------------

say "Installing Python dependencies"
uv sync --group dev >/dev/null
ok "uv sync complete"

say "Installing 'mo' and 'mobile-orchestrator' as global commands"
uv tool install --editable . --force >/dev/null
ok "Installed (try: mo --help)"

# ---- 3. Audit + smoke ----------------------------------------------------------------------

if (( SKIP_AUDIT == 0 )); then
    say "Running pip-audit"
    if uv run pip-audit --skip-editable >/dev/null 2>&1; then
        ok "No known CVEs"
    else
        warn "pip-audit reported issues — re-run manually to see:"
        hint "uv run pip-audit --skip-editable"
    fi
fi

if (( SKIP_TESTS == 0 )); then
    say "Running smoke tests (no MCPs needed)"
    if uv run pytest -q --no-cov >/dev/null 2>&1; then
        ok "All tests pass"
    else
        err "Tests failed — re-run to see details:"
        hint "uv run pytest"
        exit 1
    fi
fi

# ---- 4. .env state -------------------------------------------------------------------------

say "Checking .env"
if [[ ! -f .env ]]; then
    cp .env.example .env
    ok "Created .env from .env.example"
else
    ok ".env exists"
fi

# ---- 5. config checklist -------------------------------------------------------------------

say "Configuration checklist (.env)"
issues=0

read_env() {
    local key="$1"
    grep -E "^${key}=" .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d '"' | tr -d "'"
}

check_required() {
    local key="$1"
    local hint_msg="$2"
    local val
    val="$(read_env "${key}")"
    if [[ -z "${val}" ]] \
       || [[ "${val}" == *"xxxxxxxx"* ]] \
       || [[ "${val}" == "sk-ant-xxxxxxxxxxxxxxxxxx" ]] \
       || [[ "${val}" == "your-org" ]] \
       || [[ "${val}" == *"/your-ios-repo"* ]] \
       || [[ "${val}" == *"<your"* ]]; then
        warn "${key}: unset or placeholder"
        hint "${hint_msg}"
        issues=$((issues + 1))
    else
        ok "${key}"
    fi
}

check_required "LLM_BACKEND"          "anthropic | copilot"
check_required "CANONICAL_REPO_PATH"  "absolute path to your iOS app repo"
check_required "IOS_SCHEME"           "Xcode scheme name (required for builds)"
check_required "JIRA_URL"             "https://<your-org>.atlassian.net"
check_required "JIRA_API_TOKEN"       "JIRA API token"
check_required "JIRA_USER_EMAIL"      "email for JIRA auth"

# Backend-specific
backend="$(read_env LLM_BACKEND)"
case "${backend}" in
    anthropic) check_required "ANTHROPIC_API_KEY" "Anthropic API key (sk-ant-...)" ;;
    copilot)
        if command -v copilot >/dev/null 2>&1; then
            ok "copilot CLI available"
        else
            err "LLM_BACKEND=copilot but 'copilot' binary not on PATH"
            issues=$((issues + 1))
        fi
        ;;
esac

# ---- 6. auth checks ------------------------------------------------------------------------

say "Checking auth"
if gh auth status >/dev/null 2>&1; then
    ok "gh: authenticated"
else
    warn "gh: not authenticated"
    hint "gh auth login"
    issues=$((issues + 1))
fi

# ---- 7. ancillary services -----------------------------------------------------------------

say "Checking ancillary services"

# mobile-automator HTTP bridge
automator_url="$(read_env MOBILE_AUTOMATOR_URL)"
automator_url="${automator_url:-http://127.0.0.1:3000/message}"
automator_host="${automator_url#*//}"
automator_host="${automator_host%/*}"
if curl -s --max-time 2 "http://${automator_host}/" >/dev/null 2>&1; then
    ok "mobile-automator HTTP bridge reachable at ${automator_host}"
else
    warn "mobile-automator HTTP bridge not running at ${automator_host}"
    hint "cd ~/dev/mobile-automator-mcp && MCP_TRANSPORT=http npm run dev:http"
fi

# iOS-GraphRAG index file
graphrag_db="$(read_env IOS_GRAPHRAG_DB_PATH)"
if [[ -n "${graphrag_db}" && -f "${graphrag_db}" ]]; then
    ok "iOS-GraphRAG index present: ${graphrag_db}"
else
    warn "iOS-GraphRAG index not built (or path wrong)"
    hint "cd ~/dev/iOS-GraphRAG && python engine/core/indexer.py --repo \$CANONICAL_REPO_PATH"
fi

# Canonical repo exists
canonical="$(read_env CANONICAL_REPO_PATH)"
if [[ -n "${canonical}" && -d "${canonical}/.git" ]]; then
    ok "canonical iOS repo present: ${canonical}"
else
    warn "CANONICAL_REPO_PATH doesn't point at a git repo"
fi

# ---- 8. summary ----------------------------------------------------------------------------

echo
if (( issues == 0 )); then
    say "${G}Setup complete. Ready to run.${N}"
else
    say "${Y}Setup mostly complete (${issues} item(s) need attention above).${N}"
fi

echo
echo "Next steps:"
echo "  1. Resolve any ! warnings above (edit .env, start services, build indexes)."
echo "  2. Open the tmux layout:  bin/tmux-orchestrator.sh"
echo "  3. Smoke run against a sandbox ticket:"
echo "       mo run --ticket MOB-SANDBOX-1 --max-iterations 1"
echo "  4. Once it pauses at the push interrupt:"
echo "       mo approve --ticket MOB-SANDBOX-1     # or 'reject --feedback ...'"
echo
echo "Help any time:  mo --help"
echo
