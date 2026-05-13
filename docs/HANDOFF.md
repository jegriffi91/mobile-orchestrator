# Work-machine handoff

Everything in this doc is what you need to do on the **work MacBook** to take this branch the rest of the way. The personal-laptop side is feature-complete (graph + tests + diagrams) but a few things have to be wired up against your real org tooling. Copilot CLI is the only LLM backend you have at work, so prompts and JSON-parsing get a fresh validation pass there.

## What's new in this branch

### v1 (TDD inversion + two-gate HITL)

| Change | Where | Why it matters |
|---|---|---|
| **TDD inversion** — new `test_writer` node drafts unit tests + a `files_to_modify` scope whitelist before the Coder writes anything | [`src/mobile_orchestrator/nodes/test_writer.py`](../src/mobile_orchestrator/nodes/test_writer.py), prompts in [`prompts/test_writer_*`](../src/mobile_orchestrator/prompts/) | The whole point of closing the agentic loop. Engineer approves *what to test* before any impl runs. |
| **Second `interrupt_before` gate** — `review_tests` halts the graph after the test diff is applied, before the impl loop | [`src/mobile_orchestrator/nodes/review_tests.py`](../src/mobile_orchestrator/nodes/review_tests.py), [`graph.py`](../src/mobile_orchestrator/graph.py) | Two human gates total (`review_tests`, `push`). |
| **Whitelist enforcement** — `apply_patch` rejects Coder diffs that touch files outside `files_to_modify` | [`apply_patch.py`](../src/mobile_orchestrator/nodes/apply_patch.py) | Scope-creep guardrail. Bounces the Coder for a redraft on violation. test_writer's own diffs are exempt. |
| **`existing_tests` per snippet** — `ast_context` heuristically finds related test files (filters dep-tracer upstream + scans worktree for `*Tests.swift`/`*Spec.swift`) | [`ast_context.py`](../src/mobile_orchestrator/nodes/ast_context.py) | test_writer needs to know where tests already exist. |
| **New CLI subcommands** | [`__main__.py`](../src/mobile_orchestrator/__main__.py) | `mo approve-tests` / `mo reject-tests --feedback "..."` for the first gate. Existing `mo approve` / `mo reject` unchanged. |
| **Diagrams + README synced** to the final topology | [`docs/sequence.mmd`](sequence.mmd), [`docs/graph.mmd`](graph.mmd), [`README.md`](../README.md) | Public-facing surfaces match the actual graph. |
| **6 new state fields** | [`state.py`](../src/mobile_orchestrator/state.py) | `files_to_modify`, `test_plan`, `test_writer_iterations`, `human_decision_tests`, `human_feedback_tests`, `_diff_origin`. Lifecycle constants updated. |

### v2 (from the Gemini Deep Research architecture critique — see `~/.claude/research_logs/2026-05-12_mobile_orchestrator_architecture_critique/`)

| Change | Where | Why it matters |
|---|---|---|
| **Reviewer LLM node** — advisory red-team audit between preflight and push | [`src/mobile_orchestrator/nodes/reviewer.py`](../src/mobile_orchestrator/nodes/reviewer.py), prompts in [`prompts/reviewer_*`](../src/mobile_orchestrator/prompts/) | Catches security / perf / retain-cycle / state-mgmt / error-swallowing regressions that survive build+test+preflight. Findings render into the PR body. Never blocks — engineer at push gate has final say. |
| **Pydantic schemas** on test_writer + reviewer JSON output | [`test_writer.py`](../src/mobile_orchestrator/nodes/test_writer.py), [`reviewer.py`](../src/mobile_orchestrator/nodes/reviewer.py) | Cross-boundary fault propagation defense (DAPLab anti-pattern #4). Catches malformed LLM JSON earlier with structured `loc` + `msg` diagnostics; falls back to safe defaults. |
| **test_writer prompt biased to accessibility-ID Maestro intents** | [`prompts/test_writer_system.md`](../src/mobile_orchestrator/prompts/test_writer_system.md) | Prevents the test_writer from drifting toward visual-description automation flows (the DAPLab #1 agentic failure mode — UI grounding mismatch). |
| **`review_findings` state field** persisted to PR body | [`state.py`](../src/mobile_orchestrator/state.py), [`push.py`](../src/mobile_orchestrator/nodes/push.py) | Reviewer findings grouped by severity in a markdown section of every PR. Engineer sees the same audit summary the orchestrator did. |

**Gates locally**: ruff clean, mypy clean (34 files), pytest 266 passed, coverage 94.20%.

## Step 1 — Pull and sync

```bash
cd ~/dev/mobile-orchestrator
git fetch && git pull             # or whichever branch you land this on
uv sync --group dev
uv run pip-audit                  # confirms CVE pins still hold
```

If `mo` isn't on `$PATH` yet, also:

```bash
uv tool install --editable .
mo --help                         # confirm approve-tests / reject-tests appear
```

## Step 2 — Smoke the gates locally

```bash
uv run ruff check && uv run ruff format --check
uv run mypy
uv run pytest --no-cov -p no:unraisableexception     # the unraisable plugin is noisy on macOS
uv run mo inspect-graph | jq '.nodes | length'        # expect 16
uv run mo inspect-graph | jq '.edges[] | select(.[0]=="apply_patch")'  # expect review_tests/build/commit
```

If all four pass, the topology + types + tests are good. If any fail, **stop here and ping me** — those gates were green on the personal laptop, so a failure points at platform drift, not bugs.

## Step 3 — Configure your work environment

### `.env` additions

```bash
# Already used by the existing setup
LLM_BACKEND=copilot
COPILOT_CODER_EFFORT=medium           # bump to high for the test_writer if quality is shaky

# Optional knobs added in this branch
TEST_WRITER_MAX_ITERATIONS=3          # default; bump if your team's prompts need more redrafts
PREFLIGHT_CI_CMD="<your team CI cmd>" # e.g. make ci-local — runs after commit, before push
PR_BODY_TEMPLATE=$HOME/dev/mobile-orchestrator/templates/pr.md.j2  # optional, or omit for default
```

### Org-tool wiring (still stubs, you'll fill these in on contact with real tickets)

| Stub | File | What to confirm |
|---|---|---|
| `intake._fetch_jira` | [`intake.py:24`](../src/mobile_orchestrator/nodes/intake.py) | Calls `atlassian.getJiraIssue` — verify the tool name + payload shape against your team's Atlassian MCP. Expected response keys: `summary`, `description`, `acceptance_criteria`, `platform`. |
| `figma_context_node` | [`figma_context.py`](../src/mobile_orchestrator/nodes/figma_context.py) | Currently a stub; real impl needs your team's Figma MCP wiring + design-doc URL conventions. |
| `ui_validation_node` | [`ui_validation.py`](../src/mobile_orchestrator/nodes/ui_validation.py) | mobile-automator-mcp `start_flow` works, but the flow IDs are team-specific. |
| `IOS_SCHEME` / `IOS_WORKSPACE_RELATIVE` | `.env` | Set to your iOS app's Xcode scheme / workspace path. |
| `CANONICAL_REPO_PATH` | `.env` | Absolute path to your real iOS repo (worktrees branch off this). |

## Step 4 — Validate the test_writer with Copilot CLI

**This is the riskiest piece** — the test_writer prompt asks for JSON, and Copilot CLI's response format may need a nudge.

Quick check before running a real ticket:

```bash
copilot --version                       # confirm you still have it
echo "Output ONLY a JSON object with keys files_to_modify (list), test_plan (object with unit + automation lists), test_diff (string). Example: {\"files_to_modify\":[\"Foo.swift\"],\"test_plan\":{\"unit\":[\"test A\"],\"automation\":[]},\"test_diff\":\"<<NOCHANGE>>\"}" | copilot
```

If the output isn't valid JSON, the parser falls back to a safe-default `{files_to_modify=[], test_plan={}, test_diff=NOCHANGE}` — the engineer sees an empty test plan at the gate and rejects with feedback. The system keeps moving, but the first gate is wasted.

**If Copilot's JSON is unreliable** (likely on first try), three escalating fixes:

1. Make the system prompt more directive — `prompts/test_writer_system.md`. Add a "Begin your response with `{` and end with `}`. No prose." line at the top.
2. Bump effort: `COPILOT_CODER_EFFORT=high` in `.env`.
3. If neither works, switch to an XML-tagged response and update `_extract_json_obj` in `test_writer.py` to parse tags (Copilot is known to be more reliable with XML than JSON).

A new ticket from your real backlog is the right way to find out. Pick something small for the first run.

## Step 5 — Run a real ticket end-to-end

```bash
# Terminal 1 — mobile-automator HTTP bridge
cd ~/dev/mobile-automator-mcp
MCP_TRANSPORT=http npm run dev:http

# Terminal 2 — the run
cd ~/dev/mobile-orchestrator
mo run --ticket MOB-XXXX                # halts at review_tests gate
# macOS notification fires: "MOB-XXXX — ready for review"
# Inspect: ls -la $ARTIFACT_DIR/MOB-XXXX/iter-0/test.diff.patch
#         cat $ARTIFACT_DIR/MOB-XXXX/iter-0/test.diff.patch
# Engineer reviews the proposed tests + plan
mo approve-tests --ticket MOB-XXXX      # impl loop runs → halts at push
# macOS notification fires again
mo approve --ticket MOB-XXXX            # opens PR

# Or, if the tests look off:
mo reject-tests --ticket MOB-XXXX --feedback "missing edge case for empty input"
# test_writer redrafts (bounded by TEST_WRITER_MAX_ITERATIONS=3)
```

The `bin/tmux-orchestrator.sh` script gives you a 4-pane layout for this — automator bridge, mo commands, artifact tail, diff review.

## Step 6 — What to watch on the first ticket

- **First halt point**: does the graph actually pause at `review_tests` (not push)? Confirm with `uv run mo inspect-graph | jq '.nodes'` — should list both `test_writer` and `review_tests`.
- **test_writer's `files_to_modify`**: when you read `$ARTIFACT_DIR/<ticket>/iter-0/cost_meter.jsonl`, the test_writer's response should populate a non-empty whitelist for any non-trivial ticket. If it's always `[]`, the prompt isn't producing real content.
- **Whitelist enforcement**: pick a ticket where the Coder is likely to want to touch a file *outside* what test_writer listed. Watch `apply_patch.whitelist_violation` log lines — confirm the Coder gets a retry with the violation in scratchpad.
- **Wall-clock**: the default is 30 min. If a stuck run blows past that, you should see `human_intervention.summary_written` with `wall-clock budget exceeded` as the reason.

## v2 #1 (AST-level whitelist) — deferred, cross-repo

The Gemini Deep Research critique called out a v2 hardening for `files_to_modify` enforcement: regex-header parsing in `apply_patch.py` can be bypassed by extensions to external types (e.g., `extension UIView` inside a whitelisted `Foo.swift`) and by top-level module globals.

An earlier draft of this branch added `tree-sitter` + `tree-sitter-swift` directly to `mobile-orchestrator`. **That was the wrong architectural shape** and was reverted. The orchestrator stays language- and platform-agnostic; Swift parsing belongs in **iOS-GraphRAG** (`~/dev/iOS-GraphRAG`), which is itself a tree-sitter-based MCP server and already owns the symbol/dependency graph for the canonical repo.

**Path forward (in iOS-GraphRAG, not here):**

1. Add a new MCP tool to [`engine/core/server.py`](~/dev/iOS-GraphRAG/engine/core/server.py) alongside `swift_dependency_tracer` and the other `@mcp.tool` registrations. Proposed signature:

   ```python
   @mcp.tool(
       name="swift_scope_check",
       description="Given a list of touched files and a whitelist, return scope violations."
   )
   def _swift_scope_check(
       touched_files: list[str],     # repo-relative paths
       whitelist: list[str],         # repo-relative paths
       repo_root: str,               # absolute path to the worktree
   ) -> dict:
       # returns: {"violations": [{"file","line","kind","detail"}, ...]}
   ```

   Two violation kinds to start (matching the Gemini critique): `extension_external` (extends a type not declared in the whitelist) and `module_global` (top-level func/let/var). Reuse the existing tree-sitter machinery in iOS-GraphRAG.

2. Add a wrapper in `mobile_orchestrator/nodes/apply_patch.py` that calls the new tool via the existing `ToolInvoker`:

   ```python
   result = await invoker("ios_graphrag", "swift_scope_check", {
       "touched_files": touched, "whitelist": whitelist, "repo_root": repo_root,
   })
   violations = result.get("violations", [])
   ```

   Wire it post-apply (like the original direct-import draft did), revert the diff on violation, bounce the Coder for a redraft. Same retry semantics as the existing whitelist check.

3. Add a test in `mobile_orchestrator/tests/nodes/test_apply_patch_whitelist.py` that fakes the invoker response and verifies the revert-and-bounce path. The Swift parsing itself is tested in the iOS-GraphRAG repo, not here — orchestrator tests just stub the MCP response.

**Estimated effort:** ~2 hr on the iOS-GraphRAG side (new MCP tool, reusing existing tree-sitter setup) + ~30 min on the orchestrator side (invoker call + revert + tests). Skip this until after a few real tickets have flowed through to confirm the failure mode actually occurs in your team's Coder outputs — the existing regex file-level check is probably catching 90%+ of real cases.

## Open items I deliberately deferred

These are explicitly **not** v1 — listed here so they don't surprise you:

1. **`amend-tests` CLI** — you can hand-edit `$REPO_ROOT/Tests/*.swift` in the worktree before `mo approve-tests` and the orchestrator will respect your edits (the test diff was already applied; you're just modifying the working tree). No new CLI needed.
2. **Reviewer LLM-as-judge node** (item 5 from the original 13-step list) — the TDD human-gate already gives you a quality lever. Defer until you see production signal that an LLM reviewer would catch things humans miss.
3. **Step 9 optimizations** (fail-fast / AC-priority / skip-passing-from-prev-iter for automation tests) — worth doing, but builds on the planner output schema. Queue for v2 after you've run 5–10 real tickets.
4. **Real Maestro YAML generation** in `automation_test_plan` — for now we emit one-line intents only. Wiring real Maestro needs your team's flow conventions, which I couldn't guess from here.
5. **`seen_diff_hashes` for the test loop** — test_writer doesn't oscillation-gate yet. Wall-clock + `TEST_WRITER_MAX_ITERATIONS=3` is the safety net for v1. Revisit if you see test_writer ping-pong on the same draft.

## If something breaks

| Symptom | First place to look |
|---|---|
| Graph halts at push instead of review_tests | `compile_graph` in [`graph.py`](../src/mobile_orchestrator/graph.py) — confirm `interrupt_before=["review_tests", "push"]` |
| test_writer returns empty whitelist every time | Step 4 above — Copilot's JSON output isn't parseable. Try the XML escape hatch. |
| Coder keeps getting bounced for out-of-scope edits | test_writer's `files_to_modify` is too tight. Either the prompt needs to be more inclusive, or the ticket genuinely needs a wider scope — engineer can `mo reject-tests --feedback "include Bar.swift in the whitelist"`. |
| MacOS notifications don't fire | `osascript` permissions — System Settings → Privacy → Automation → Terminal/iTerm needs permission to control "System Events". |
| Wall-clock breach fires too early | Bump via `mo run --ticket X --wall-clock-minutes 60`. If a class of tickets needs more, raise the default in `__main__.py:DEFAULT_WALL_CLOCK_MINUTES`. |

## Next steps after this lands

Once a real ticket round-trips successfully:

1. **Capture the test_writer prompt iteration** — whatever you tune to make Copilot reliable belongs in [`prompts/test_writer_system.md`](../src/mobile_orchestrator/prompts/test_writer_system.md), not in a runbook.
2. **Add a contract test for the Copilot-JSON pipeline** — record a real test_writer interaction once it works, replay it in CI so a Copilot CLI update doesn't silently break parsing.
3. **Decide on the Reviewer node** for v2 — only after you have a handful of "the tests passed but the impl was still wrong" cases. Don't pre-build it.
