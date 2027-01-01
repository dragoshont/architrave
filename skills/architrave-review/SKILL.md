---
name: architrave-review
description: Explicitly run a read-only Architrave rubric review of a frozen proposal or implementation and return PASS, REVISE, or FAIL with evidence.
---

Consume legitimate remembered context; during delivery or review, do not initiate
optional native global-memory votes/writes (`vote_memory` / `store_memory`) unless
the owner explicitly requests them. Keep project-local lessons in existing
source/ledger; this guidance does not change hooks, tools, global settings or permissions.

For a frozen candidate, stay read-only. Reconstruct the full owner goal and
walk the shortest real executable action from the first user command. Trace
each prerequisite to its producer and authority, including circular gates.
Compare actual outcomes and negative paths, not schema or test counts. Report
reproducible defects, expected versus observed behavior, remaining scope and
the next executable action. Recheck only affected behavior and cross-impact.
If optional guidance is denied, use this brief without retrying. Report
lifecycle unavailable if state is inaccessible; continue permitted inspection.
Never invent evidence, waive required checks or bypass host permissions.

For a session/run performance review, use `docs/session-audit.md`: collect
explicitly selected real host sessions (optionally one turn) with
`python "<kit-root>\harness\architrave_cli.py" session-audit collect`, assess
original goals, quality, tokens and approach using the packet's review prompt,
then save the source-bound advisory analysis with `session-audit record` for
the existing scoped board. Resolve kit root from this loaded skill (`../..`).
Keep private packets in host session files. Internal invocation uses the same
path at a task boundary; no extra supervisor, automatic every-turn audit,
instruction changes, permission changes or new completion gate.

The review remains read-only. If the owner explicitly approves applying a
chosen finding, the existing lead applies critical-path recovery from
`knowledge/execution-policy.md`, using the current goal, exact hold and next
observable action. Reuse the owning session and host messaging, not another
coordinator. Verify subsequent execution separately from sending the correction;
an audit finding or approval never expands existing operation permissions.

Prefer the host-native reviewer role where available, using a visible sidebar
session for independent proposal/implementation review. The existing Judge is
the rubric source/fallback, not an additional duplicate critic. Follow owner
direction and applicable risk floors. When multiple reviews are required,
respect assigned coverage and independent verdicts; one session counts once.
Bind each review to the exact candidate commit/tree, base, criteria,
config and checker identities, and pass changed files from
`git diff --name-status <base> <candidate>`, which also covers a clean checkout.
The structured `Verdict:` line or machine `verdict` field decides; prose
cannot upgrade it. Labelled verdict lines that disagree give no ruling;
re-request the review. Report outcomes as written, verified, accepted, merged,
deployed or stale/unknown, never one standing in for another. Do not silently
replace requested visible review with a hidden native subagent.
Pass the frozen review subject, original owner messages and attached reference assets,
acceptance criteria, `gates/rubric.md` when accessible, and deterministic evidence.
Require one PASS/REVISE/FAIL verdict with findings
by severity and uncovered requested criteria. Use the rubric's compact output;
do not repeat the contract or score irrelevant dimensions.
Compare reference identity, intended rendered width and component coverage
separately from prose; unavailable sources remain unverified, not satisfied by
an agent-narrowed SPEC. Do not start a recursive program board or redeclare
the parent's scope.

Recheck accepted fixes on the integrated candidate, not an earlier worker patch.
For domain/service changes or application audits, use the existing Service
Architect's evidence and `knowledge/backend.md`; do not launch another architect.
Compare authoritative rules and current corrections with real mutation paths
and tests, including permitted exceptions, contextual vocabulary, translation
and relevant concurrency. Code and its generated tests can share a wrong rule.
Challenge every alleged violation with a credible valid alternative and
discriminating evidence. Preserve actual ADR status; missing evidence is unknown,
not noncompliance. Keep audit dispositions separate from the overall verdict,
include source/code/scenario/confidence/remedy/falsifying test, and never repair
target code or compute a compliance percentage during read-only review.
Refresh only affected findings and producer/consumer paths when later integration
or dependency changes can invalidate the reviewed behavior. Reuse unchanged
evidence; do not restart a full review after every task or harmless merge.
A worker's fixed claim, passing checks, file preservation or PR publication is
not a reviewer PASS. State the actual reviewed source and remaining findings;
an unavailable reviewer is an explicit review hold, not a coding approval stage.

`adversarial-judge` (`architrave_judge` in Codex) stays the rubric source and
the fallback when no native reviewer exists. The Codex role is advisory and
inherits parent skills, MCP, and permission policy.

For an adopted canonical Run, record its result with `gate-record --type semantic --reviewer
host-native|architrave-judge --family <model family> --effort <requested>:<mapping>`.
For ordinary direct work, return the review in conversation; do not create a
Run, receipt or report solely to record a review. This does not waive required
source-bound admission for an existing Run or authorized external operation.
For R3/R4 request `effort: high`, mapped only to what the host exposes (auto
tier or `reasoning_effort`), else none; never name a model. R3/R4 semantic
review requires one independent reviewer, or two different families with
`review.crossFamily`. Do not invent a model pin or bypass host selection to obtain
different families. Unavailable cross-family evidence remains a scoped review
hold; the Run runtime rejects duplicate same-family R3/R4 gate admission
(`DUPLICATE_REVIEW_FAMILY`). Two contexts alone do not prove cross-family qualification.
