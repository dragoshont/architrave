# Benchmark Research Notes

## Native builder retrospective (v1.2.6)

Source: owner-supplied independent audit of ten real site builders, not a
controlled trial or a new run of those projects. All ten loaded
`release-v1.2.6-db2894b1486e` (source `db2894b1486ecb75ed4ea8a8a8d28a782c0b88af`).

| Observation | Audit result |
| --- | --- |
| Plugin loaded | 10/10 builders |
| Successful hooks, aggregate events (not distinct sessions) | 35 sessionStart; 2,794 postToolUse |
| Canonical lead/lifecycle path reads denied | 10/10 builders |
| Successful lifecycle CLI calls / sites with local lifecycle state | 0 / 0 of 10 |
| Sites with Architrave-named subagent calls | 4/10 |

Builders repeatedly stopped at partial results or treated a read-only bootstrap
or owner-supplied ID/number as a prerequisite despite full provider scope.
The audit supplies no per-pattern counts. A named child does not establish
lead supervision, and hook success does not demonstrate instruction use,
canonical tracking or enforcement. The evidence does not isolate the cause of
individual scope decisions or measure an improvement from the repair.

**Delivery failure.** `plugin.json` registers agents and `hooks.json` separately.
The host runs `gates/session_guard.py` via `PLUGIN_ROOT`; the old startup output
gave absolute paths, and the native skill still directed a separate lead read.
Plugin registration and skill loading do not extend the agent's file permissions.
Copilot CLI 1.0.130-20 documents working-directory and temporary-directory
access by default. In the repair session the release skill loaded, but a direct
read of its external lead returned permission denied with no interactive
approval available. The isolated checkout's own lifecycle CLI worked. These
observations identify the missing delivery path, not a general CLI outage.

**Retest separately.** In a clean unrelated workspace, load the frozen candidate
with `--plugin-dir` under ordinary permissions, without another Architrave copy.
Record host build, plugin version, source commit and loaded skill and hook
digests; compare delivered context with the candidate, not merely the manifest.
Ask for an end-to-end provider operation with an existing discovery path and
no supplied ID. Inspect the actual caller, discovery, authorized operation and
readback, outstanding gaps and next action. Record real scoped task/attempt and
revision changes if supported, otherwise the exact unavailable capability and
useful work completed without it. Score delivery, behavior and state separately;
a source check, replay or denied launch cannot count as native acceptance.

This benchmark harness follows current practice for agent evaluation:

## What The Field Does

- **SWE-bench / Mini-SWE-agent / SWE-ReX:** use real repositories or sandboxed shell environments, isolate each run, and grade by whether the task is resolved. This is the right model for coding agents because tests and final state are more reliable than transcript-path matching.
- **Terminal-Bench:** focuses on long-running terminal tasks and reports task-resolution success. It reinforces that workspaces need timeouts, isolated sandboxes, and first-class DNF outcomes.
- **OpenAI agent evals:** start with traces while debugging, then promote good/bad examples into datasets and repeatable eval runs. This maps directly to Architrave's run artifacts and benchmark scenarios.
- **LangSmith:** distinguishes offline datasets from online traces, and recommends human, code, LLM-as-judge, and pairwise evaluators. It also recommends starting with 10-20 curated examples and adding failures back into the dataset.
- **Inspect AI:** formalizes evals as dataset + solver/agent + scorer, with sandbox support and transcript review. Architrave's runner mirrors that shape without taking a framework dependency yet.
- **Anthropic agent research:** says coding agents are promising because code has objective tests, but multi-agent systems need end-state evaluation, observability, small initial eval sets, and human review for edge cases.
- **Promptfoo:** frames prompt/agent improvement as test-driven, not trial-and-error: define representative cases, run repeatable comparisons, analyze, then expand from failures.
- **ApprenticeOps:** already uses Copilot CLI/GitHub Models as a frontier judge path when direct API keys are not available. This benchmark keeps that path optional and Copilot-first.

## Design Decisions

1. **Use existing repos, never their working trees.** Every run gets a detached git worktree from a declared `baseRef`.
2. **Benchmark workflow features, not just code answers.** Architrave's value includes Storybook-first, contract-first, YAGNI, tournament, durable artifacts, and judge gates.
3. **Compare arms.** Start with `copilot-baseline` versus `copilot-architrave`; add local-plugin and other-agent arms later.
4. **Keep deterministic checks first.** Quick gates and backend checks run before any LLM judge is trusted.
5. **Capture raw traces.** Copilot JSONL, session markdown, validation logs, diff stats, and prompts are kept under `.architrave/bench/runs/<run-id>/`.
6. **Use LLM/human judges for fuzzy dimensions.** UI quality, implementation clarity, and over-engineering require review. Use blind/pairwise human review for key comparisons.
7. **Measure cost and speed when exposed.** Copilot JSON events expose model id and output tokens; full input/cost may need CLI footer/session logs or provider-specific adapters later.
8. **DNF is data.** Timeout, tool failure, and validation failure are result rows, not reasons to discard a run.

## Planned Loop Engineering

The next feature should convert benchmark failures into loop-engineering inputs:

1. Run benchmark suite.
2. Summarize failures by rubric dimension.
3. Promote recurring failures into `knowledge/*.md`, agent prompts, gates, or scenario additions.
4. Re-run the same frozen scenarios plus new failure-derived scenarios.
5. Require no regression on baseline metrics before release.
