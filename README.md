# mobile-orchestrator

Self-healing agentic LangGraph harness that drives a JIRA ticket through code analysis → fix drafting → build/test/UI verification → branch+commit → human review → push+PR, on iOS.

## Status

v1 boilerplate. State machine, edges, persistence, MCP wiring, dev-process scaffolding, and tests are in place. Node bodies are stubs awaiting integration with the live MCP tools (mobile-automator, iOS-GraphRAG, Atlassian, Figma).

## Setup

**Fastest path** — one command does prereq checks, dep install, entry-point install, and a config checklist:

```bash
bin/setup.sh
```

Re-runnable, idempotent. Flags any missing tool, unset env var, unreachable service, and tells you exactly what to do about each one.

**Manual setup** (if you prefer to do it yourself):

```bash
# 1. Install Python + deps
uv sync --group dev                 # +tests/lint/types
uv sync --group dev --group trace   # +LangSmith trace alignment (optional)

# 2. Install `mo` and `mobile-orchestrator` as global commands
uv tool install --editable .

# 3. Configure
cp .env.example .env
$EDITOR .env

# 4. Verify CVE-safe pins (run after every dep change)
uv run pip-audit

# 5. Install pre-commit hooks
uv run pre-commit install

# 6. Confirm gh + git auth
gh auth status
```

## tmux layout

A 4-pane workflow (automator bridge / commands / artifact tail / diff review):

```bash
bin/tmux-orchestrator.sh           # session name 'mo'
bin/tmux-orchestrator.sh my-name   # custom session name
```

Overrides via env: `MO_DIR`, `AUTOMATOR_DIR`, `ARTIFACT_DIR`.

## Running

After `bin/setup.sh` (or `uv tool install --editable .`), use the `mo` shortcut from anywhere:

```bash
mo --help                                          # all subcommands
mo inspect-graph                                   # dump compiled graph topology
mo run --ticket MOB-1234                           # start a run (halts at review_tests gate)
mo run --ticket MOB-1234 --wall-clock-minutes 45   # override the 30-min default budget
mo approve-tests --ticket MOB-1234                 # approve proposed tests → impl loop runs → halts at push
mo reject-tests --ticket MOB-1234 --feedback "..." # ask test_writer to redraft
mo approve --ticket MOB-1234                       # approve PR → push + gh pr create
mo reject --ticket MOB-1234 --feedback "..."       # reject PR → loop re-enters with feedback
mo cleanup --ticket MOB-1234                       # remove worktree + DerivedData
```

(`mobile-orchestrator <cmd>` is the long form — identical behavior.)

Before running for real, start the mobile-automator HTTP bridge in its own terminal:

```bash
cd ~/dev/mobile-automator-mcp
MCP_TRANSPORT=http npm run dev:http
```

## Graph topology

Rendered live by GitHub. Two dashed edges are `interrupt_before` gates: `apply_patch → review_tests` (TDD test-review pause) and `preflight → push` (PR pause). Source files are in [`docs/graph.mmd`](docs/graph.mmd) (flowchart) and [`docs/sequence.mmd`](docs/sequence.mmd) (interrupt-resume sequence) — render standalone with `npx -p @mermaid-js/mermaid-cli mmdc -i docs/graph.mmd -o docs/graph.svg`.

```mermaid
flowchart TD
    START([▶ Start]) --> intake

    intake["<b>intake</b><br/>fetch JIRA · provision worktree<br/>· allocate simulator<br/><i>Atlassian + mobile-automator</i>"]
    intake --> router

    router{{"<b>router</b><br/>categorize ticket<br/><i>Haiku 4.5</i>"}}
    router -- "category = non_actionable" --> human
    router -- "any other category" --> ast

    ast["<b>ast_context</b><br/>semantic code lookup + existing_tests<br/>(iter-1 only)<br/><i>iOS-GraphRAG</i>"]
    ast -- "category = ui" --> figma
    ast -- "category = docs" --> reset
    ast -- "category = logic|networking" --> twriter

    figma["<b>figma_context</b><br/>design refs<br/><i>Figma MCP</i>"]
    figma --> twriter

    twriter["<b>test_writer</b><br/>draft failing tests +<br/>files_to_modify whitelist<br/><i>Sonnet 4.6 / Opus 4.7</i>"]
    twriter --> apply

    rtests{{"<b>review_tests</b><br/>2nd human gate<br/>(interrupt_before)"}}
    rtests -- "approved" --> reset
    rtests -- "rejected (within budget)" --> twriter
    rtests -- "wall-clock / iter exhausted" --> human

    reset["<b>reset</b><br/>clear ephemeral keys<br/>(preserves seen_diff_hashes,<br/>stuck_counter, ast_context,<br/>files_to_modify, test_plan)"]
    reset --> coder

    coder["<b>coder</b><br/>emit unified diff or NOCHANGE<br/>append SHA-256 to seen_diff_hashes<br/><i>Sonnet 4.6 / Opus 4.7</i>"]
    coder --> apply

    apply["<b>apply_patch</b><br/>git apply (whitelist-checked<br/>for coder-origin diffs)<br/>or skip on NOCHANGE"]
    apply -- "_diff_origin = test_writer" -. "interrupt_before review_tests" .-> rtests
    apply -- "category = docs (coder)" --> commit
    apply -- "else (coder)" --> build

    build["<b>build</b><br/>start_build → poll → result<br/>++iteration_count<br/><i>mobile-automator</i>"]
    build --> test

    test["<b>test</b><br/>run_unit_tests<br/>update stuck_counter +<br/>error_signature_history<br/><i>mobile-automator</i>"]
    test -- "green &amp; UI" --> uival
    test -- "green &amp; non-UI" --> commit
    test -- "fail · retry possible" --> reset
    test -- "fail · oscillation / budget / wall-clock" --> human

    uival["<b>ui_validation</b><br/>start_flow · verify_network_*<br/>take_screenshot<br/><i>mobile-automator</i>"]
    uival -- "ok" --> commit
    uival -- "fail · retry possible" --> reset
    uival -- "fail · oscillation / budget / wall-clock" --> human

    commit["<b>commit</b><br/>create orchestrator/&lt;id&gt; branch<br/>git commit"]
    commit --> preflight

    preflight{{"<b>preflight</b><br/>$PREFLIGHT_CI_CMD<br/>(unset → skip)"}}
    preflight --> reviewer
    preflight -- "ci failed" --> human

    reviewer["<b>reviewer</b><br/>red-team audit of final diff<br/>(advisory · populates review_findings)<br/><i>Sonnet 4.6</i>"]
    reviewer -. "interrupt_before push" .-> push

    push{{"<b>push</b><br/>check human_decision"}}
    push -- "approved" --> pushed["git push + gh pr create<br/>+ notify success"]
    pushed --> ENDOK([✅ END])
    push -- "rejected<br/>Command goto=reset" --> reset

    human["<b>human_intervention</b><br/>write run-summary.json<br/>preserve worktree<br/>+ notify failure"]
    human --> ENDBAD([🟥 END])

    classDef terminal fill:#e8f4ff,stroke:#3b82f6,stroke-width:2px;
    classDef gate fill:#fff7ed,stroke:#dc2626,stroke-width:2px;
    class ENDOK,ENDBAD terminal;
    class rtests,preflight,push gate;
```

### Conditional-edge logic (the four gates)

The branches labeled `oscillation / budget / wall-clock` from `test` and `ui_validation` collapse into one decision function. Four independent reasons to bail before the 5-iteration budget runs out:

| Gate | Trigger | Rationale |
|---|---|---|
| Wall-clock | `(now - run_started_at) > wall_clock_limit_seconds` | Hard ceiling on engineer-wait time. 30 min default; CLI override `--wall-clock-minutes`. Checked first so users see "ran too long" instead of oscillation noise. |
| Duplicate diff | last two `seen_diff_hashes` match | Action-bias defense (FixedBench: 35-65% over-edit rate) |
| Stuck counter | `stuck_counter ≥ 2` (same error sig twice) | Verifier hasn't moved the agent forward — strengthen verifier, not retry |
| Iteration budget | `iteration_count ≥ MAX_ITERATIONS` | Hard ceiling. Conservative vs the 8-15 published plateau |

### Human-review protocol (sequence view)

Two `interrupt_before` gates: **review_tests** (TDD — engineer approves the proposed tests before the Coder writes the impl) and **push** (engineer approves the PR before it opens).

```mermaid
sequenceDiagram
    participant Eng as Engineer
    participant CLI as mobile-orchestrator
    participant Graph as LangGraph
    participant PF as Preflight
    participant RV as Reviewer (LLM)
    participant N as Notify (osascript)
    participant CP as Checkpointer

    Eng->>CLI: run --ticket MOB-1234 [--wall-clock-minutes N]
    CLI->>Graph: ainvoke({jira_issue_id, run_started_at, wall_clock_limit_seconds})
    activate Graph
    Graph->>Graph: intake (pulls acceptance_criteria)<br/>→ router → ast_context (+existing_tests) → [figma_context]
    Graph->>Graph: test_writer drafts test_diff<br/>+ files_to_modify whitelist
    Graph->>Graph: apply_patch (test diff)
    Graph->>CP: persist state at review_tests boundary
    Note over Graph: halts (interrupt_before review_tests)
    deactivate Graph
    CLI->>N: kind=pause (test-review gate)
    CLI-->>Eng: "paused for test review"

    Eng->>Eng: review proposed tests + plan locally
    alt Approve tests
        Eng->>CLI: approve-tests --ticket MOB-1234
        CLI->>Graph: aupdate_state(human_decision_tests=approved) + ainvoke(None)
        Graph->>Graph: reset → coder → apply_patch (whitelist-checked)<br/>→ build → test → [ui_validation]
        Graph->>Graph: commit
        Graph->>PF: $PREFLIGHT_CI_CMD (if set)
        alt Preflight passes (or unset)
            Graph->>RV: audit final diff
            RV-->>Graph: review_findings (advisory, never blocks)
            Note over Graph: halts (interrupt_before push)
            CLI->>N: kind=pause (push interrupt)
            CLI-->>Eng: "paused at push interrupt"
            alt Approve PR
                Eng->>CLI: approve --ticket MOB-1234
                Graph->>Graph: push_node builds PR body<br/>(test_plan checklist + screenshots)
                Graph->>Graph: git push + gh pr create
                Graph->>N: kind=success(pr_url)
                Graph-->>CLI: PR URL
            else Reject PR
                Eng->>CLI: reject --ticket MOB-1234 --feedback "..."
                Graph->>Graph: push_node → Command(goto=reset)<br/>oscillation primitives cleared
                Note over Graph: loop re-enters with human_feedback
            end
        else Preflight fails
            Graph->>Graph: human_intervention_node (writes run-summary.json)
            Graph->>N: kind=failure(reason)
        end
    else Reject tests
        Eng->>CLI: reject-tests --ticket MOB-1234 --feedback "..."
        CLI->>Graph: aupdate_state(human_decision_tests=rejected,<br/>human_feedback_tests="...") + ainvoke(None)
        Graph->>Graph: test_writer redrafts with feedback
        Note over Graph: bounded by TEST_WRITER_MAX_ITERATIONS (default 3)
    else Wall-clock breach / oscillation / budget
        Graph->>Graph: human_intervention_node (writes run-summary.json)
        Graph->>N: kind=failure(reason)
    end
```

## Test gates

- **Primary**: 100% transition coverage of conditional edges + scenario matrix (every (category × failure-mode) combo has a test).
- **Secondary**: line coverage ≥ 80% (`src/mobile_orchestrator/`, excluding `__main__.py`).
- **Nightly**: MCP contract parity — re-records real MCP responses and diffs against committed fixtures.

```bash
uv run pytest                                       # default suite
uv run pytest -m "not slow and not contract"        # fast subset (pre-commit)
uv run pytest -m contract                           # nightly only
uv run ruff check && uv run ruff format --check
uv run mypy
```

## Design

Full plan: `~/.claude/plans/role-you-are-a-happy-spring.md`.

Research backing the iteration budget, coverage paradigm, and CVE pins: `~/.claude/research_logs/mobile_orchestrator_2026_05_12/`.

## Iteration + wall-clock budget rationale

5 iterations on the impl loop (configurable via `MAX_ITERATIONS`); 30 min wall-clock cap on the whole run (configurable via `mo run --wall-clock-minutes N`). 3 test_writer redrafts on rejection (configurable via `TEST_WRITER_MAX_ITERATIONS`). Conservative vs the published 8–15 plateau on impl, but adequate when paired with the four gates:

- **Wall-clock**: hard ceiling on engineer-wait time, checked first.
- `seen_diff_hashes`: duplicate Coder diff → early `give_up`.
- `stuck_counter`: 2 consecutive identical error signatures → early `give_up`.
- `NOCHANGE` sentinel: Coder may return "no change needed" and short-circuit on a green build.
- **On human rejection at the push gate, all three oscillation primitives reset** so the next attempt with fresh feedback isn't immediately killed by stale signals.

## Intentional drift from the original plan

A small set of decisions in the implementation diverge from the approved plan; they're listed here so reviewers don't trip over them.

| Plan said | Implementation does | Why |
|---|---|---|
| `router: docs → commit` directly | `router: docs → ast_context → reset → coder → apply_patch → commit` (skips `build`/`test` AND `test_writer`) | Docs tickets still need someone to write the diff, but no unit tests are warranted for a markdown change. `apply_patch` routes straight to `commit` via the `after_apply_patch` conditional, and `ast_context.maybe_figma` routes docs to `reset` (skipping `test_writer`). |
| `should_continue` single function | Two functions: `route_after_test` + `route_after_ui_validation`, shared `_retry_or_giveup` helper | Functionally equivalent. Keeps the conditional-edge functions small and readable; the shared helper owns all four gates (wall-clock + three oscillation). |
| `apply_patch` retry "once on malformed diff" | Up to `APPLY_MAX_RETRIES=2` re-asks of the Coder within the same iteration | The plan's intent was bounded retry; we kept that and made the bound explicit + configurable. |
| `commit → push` directly | `commit → preflight → push` | Preflight catches lint/style/coverage issues before consuming engineer review time. `PREFLIGHT_CI_CMD` unset → silent pass-through. Failure routes to `human_intervention` (not the Coder — preflight failures aren't the Coder's job to fix). |
| Iteration budget = 5 only | Iteration budget = 5 **and** wall-clock budget (30 min default) | Wall-clock prevents an engineer from waiting on a stuck run that hasn't yet hit iteration 5. CLI override via `mo run --wall-clock-minutes`. Checked first in `_retry_or_giveup`. |
| Single human gate at push | Two human gates: `review_tests` (TDD test review) + `push` (PR approval) | TDD inversion — engineer approves *what to test* before the Coder writes the impl. The whole point of closing the agentic loop. Subcommands `mo approve-tests` / `mo reject-tests --feedback ...`. |
| Coder may touch any file | Coder restricted to `files_to_modify` whitelist (emitted by `test_writer`) | Scope-creep guardrail. `apply_patch` parses the diff, computes touched files, and bounces the Coder for a redraft if any are out of scope. test_writer diffs are exempt (the test_writer authored the whitelist). |
| `commit → preflight → push` | `commit → preflight → reviewer → push` | v2 addition. The reviewer is an advisory LLM-as-judge that audits the final diff for security / performance / state-management / error-handling / Apple anti-patterns surviving build+test+preflight. Findings populate `review_findings` and render in the PR body, but never block — the engineer at the push gate has final say. Backed by the 2026 "Red-Team Auditor" pattern. |
