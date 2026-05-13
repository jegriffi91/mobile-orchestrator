#!/usr/bin/env bash
# bin/tmux-orchestrator.sh — open a 4-pane tmux session for the orchestrator workflow.
#
# Layout:
#   ┌──────────────────────────┬──────────────────────────┐
#   │ 0: mobile-automator      │ 1: orchestrator commands │
#   │    HTTP bridge           │    (run, approve, reject)│
#   ├──────────────────────────┼──────────────────────────┤
#   │ 2: artifact tail         │ 3: diff review           │
#   │    (logs, cost.jsonl)    │    (worktree git diff)   │
#   └──────────────────────────┴──────────────────────────┘
#
# Usage:
#   bin/tmux-orchestrator.sh                 # session name 'mo'
#   bin/tmux-orchestrator.sh my-session      # custom session name
#
# Environment overrides:
#   MO_DIR          path to mobile-orchestrator repo (default: ~/dev/mobile-orchestrator)
#   AUTOMATOR_DIR   path to mobile-automator-mcp repo (default: ~/dev/mobile-automator-mcp)
#   ARTIFACT_DIR    artifact root (default: $HOME/.mobile-orchestrator-artifacts)

set -euo pipefail

SESSION="${1:-mo}"
MO_DIR="${MO_DIR:-${HOME}/dev/mobile-orchestrator}"
AUTOMATOR_DIR="${AUTOMATOR_DIR:-${HOME}/dev/mobile-automator-mcp}"
ARTIFACT_DIR="${ARTIFACT_DIR:-${HOME}/.mobile-orchestrator-artifacts}"

if ! command -v tmux >/dev/null 2>&1; then
    echo "tmux not found. Install: brew install tmux" >&2
    exit 1
fi

# Reuse the session if it's already running.
if tmux has-session -t "${SESSION}" 2>/dev/null; then
    echo "Session '${SESSION}' already exists; attaching..."
    exec tmux attach -t "${SESSION}"
fi

# Sanity: directories the panes will cd into.
[[ -d "${MO_DIR}" ]]        || { echo "MO_DIR not found: ${MO_DIR}"; exit 1; }
[[ -d "${AUTOMATOR_DIR}" ]] || echo "warn: AUTOMATOR_DIR not found: ${AUTOMATOR_DIR} (pane 0 will land in HOME)"
mkdir -p "${ARTIFACT_DIR}"

# --- Pane 0 (top-left): mobile-automator HTTP bridge ----------------------------------------
# Don't auto-start the bridge — print the command so the user opts in. The bridge
# is long-running and we don't want a stale session re-launching it silently.
tmux new-session -d -s "${SESSION}" -n orch \
    -c "${AUTOMATOR_DIR:-${HOME}}"
tmux send-keys -t "${SESSION}":orch.0 \
    "clear; echo '── mobile-automator HTTP bridge ────────────────────────'; \
     echo 'Press Enter to start. Leave it running.'; \
     read _; MCP_TRANSPORT=http npm run dev:http" Enter

# --- Pane 1 (top-right): orchestrator commands ----------------------------------------------
tmux split-window -h -t "${SESSION}":orch.0 -c "${MO_DIR}"
tmux send-keys -t "${SESSION}":orch.1 \
    "clear; echo '── orchestrator commands ───────────────────────────────'; \
     echo '  mo run --ticket MOB-XXX'; \
     echo '  mo approve --ticket MOB-XXX'; \
     echo '  mo reject  --ticket MOB-XXX --feedback \"...\"'; \
     echo '  mo cleanup --ticket MOB-XXX'; \
     echo '  mo inspect-graph'; \
     echo '  mo --help'" Enter

# --- Pane 2 (bottom-left): artifact tail ----------------------------------------------------
tmux select-pane -t "${SESSION}":orch.0
tmux split-window -v -t "${SESSION}":orch.0 -c "${ARTIFACT_DIR}"
tmux send-keys -t "${SESSION}":orch.2 \
    "clear; echo '── artifact tail ───────────────────────────────────────'; \
     echo 'ARTIFACT_DIR=${ARTIFACT_DIR}'; \
     echo 'Once a ticket is running:'; \
     echo '  tail -F \"${ARTIFACT_DIR}/<TICKET>/iter-\"*/build.log'; \
     echo '  cat   \"${ARTIFACT_DIR}/<TICKET>/cost.jsonl\" | jq .'; \
     echo '  cat   \"${ARTIFACT_DIR}/<TICKET>/iter-0/run-summary.json\" | jq .'" Enter

# --- Pane 3 (bottom-right): diff review -----------------------------------------------------
tmux select-pane -t "${SESSION}":orch.1
tmux split-window -v -t "${SESSION}":orch.1 -c "${MO_DIR}"
tmux send-keys -t "${SESSION}":orch.3 \
    "clear; echo '── diff review ─────────────────────────────────────────'; \
     echo 'At the push interrupt:'; \
     echo '  cd \"\$WORKTREE_ROOT/<TICKET>\"   # or look in .artifacts/worktrees/'; \
     echo '  git log --oneline'; \
     echo '  git diff HEAD~1'" Enter

# Even out pane sizes; land the user on the commands pane.
tmux select-layout -t "${SESSION}":orch tiled
tmux select-pane  -t "${SESSION}":orch.1

exec tmux attach -t "${SESSION}"
