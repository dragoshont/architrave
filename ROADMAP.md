# Roadmap

- [x] Add an opt-in, plugin-only security control audit with a local telemetry
  example, without changing default reviews, permissions or gates.

## Serving distribution

Keep the verified Git archive and source tests separate from the local Copilot
projection. A physical split of `harness/architrave_runtime.py` (467,859 bytes
at `3679afa`) is future work, not a file exclusion. First isolate shared locking,
atomic persistence and identity helpers; prove lifecycle Run migration,
board snapshots, CLI routing, recovery and native bridge compatibility before
deferring any imports. Measure ordinary lifecycle startup separately from disk size.

## Optional portable coordination

The [software overlay](docs/software-coordination.md) supplies local Git and
lifecycle observations for portable-coordination v1. The host supplies the
shared contract, actual dispatch and provider evidence; no default gate or
new scheduler. Live host and CI qualification remain separate from local checks.

## Steering-only cleanup candidate

Architrave is a well-tested steering mechanism based on experience gained over a year of spec-driven development.
This is a source-test and retrospective description, not demonstrated behavioral
causality. Current work uses lightweight goals and outcome milestones, owners,
the shortest real executable action, parallel eligible work and compaction-resistant
recorded task state. Diagnose real blockers and retain lessons from mistakes.
Retire the vendored per-task review workflow from discovery while preserving
explicit Run safety contracts and owner-authored documents.

Three outcomes govern this cleanup: inventory actual consumers and removal
boundaries; remove implicit formal-development gates and contradictory public
procedure with focused checks; independently review the frozen candidate before
coordinated integration, supported release and safe consumer rollout.
Code ready means written implementation, not qualification or permission.

Preserve user specification documents, active task goals/criteria/state/receipts,
explicit compatibility consumers and safety-only Run recovery. Do not introduce
a new framework, upfront review or approval ceremony. Ordinary checks no longer
discover SPEC.md or require a REQ ledger for multi-repository work; the explicit
compatibility commands remain separately selected.

The versioned sections below are historical release/decision records, not a
formal development procedure or a competing current task board. Their original
evidence and unresolved qualification scope are retained; publication alone does
not settle those obligations. Concurrent release metadata belongs to its release
owner and must be preserved during integration.

## Completion-driven steering (1.2.5)

Include main `1583ad3` on the compatible safe baseline: reconcile actual
completion evidence, classify remaining work, dispatch eligible independent
packets and then hand back the outcome. Missing optional context fields are not
a new hold; preserve richer bundled APIs. The owner's review count governs.
Hooks remain advisory, and a full-app restart is separately coordinated only
after all affected work and effects are safely checkpointed.

## Lean active-solving sequence (#103)

Implement the approved existing-policy/agent/skill sequence first: checked delta,
exact next operation and why, original-task closure challenge, remaining ordered
actions/owners/prerequisites, targeted follow-up, authorized execution and observed
effect. Use current lifecycle references and receipts, not another plan authority.
Known fixes, required checks and progressing dependencies remain work; genuine
authority, ownership, cost and uncertain-effect holds remain scoped and binding.
Source readiness is not functional acceptance. Follow the owner's selected
focused review, functional-test and merge order; packaging/install/release are
separate, not prerequisites for this source slice.

Defer the observation encoder, automatic DAG projection and UI until a concrete
missing requirement justifies them. #104 is optional existing-observation work,
not a delivery dependency. #105 is closed as not planned; no fixed context-reduction
target or new reduction project is required. Instruction checks do not prove
real-model compliance or installed behavior.

## Legacy follow-up reconciliation (#87)

The fifteen entries listed in [#87](https://github.com/dragoshont/architrave/issues/87)
are removed from the old implementation checklists and follow-up paragraphs,
using that issue's removal-with-reason option. The historical notes below retain
each original source and its specific reason; they are not a replacement backlog,
feature acceptance or a transfer to an item's own issue. The original requirements
remain recoverable in source/history. Selected lifecycle state and the owner's
scoped corrections remain authoritative; no selected #95 work is dropped or deferred.

The #87 locators were approximate. Each source link below points to the actual
entry in `9fd0c485076ab41ec35e48c080dd3d3b96df1d4c`. Existing references are retained
from `ROADMAP.md` at `5ba33b17ccbc7864dfc4f1d036982e6652a242e7`, not claimed as
newly created item-specific issues. **#95 is an umbrella reference only**,
including where no narrower issue is identified.

| Original #87 locator / source | Historical item removed | Specific removal reason | Existing references |
| --- | --- | --- | --- |
| [L230 / source L207](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L207) | Live native dispatch smoke, SPEC REQ-08 | Remove the duplicate historical smoke checklist; actual supported-host dispatch/recovery and lane qualification still need their own evidence, not fixture success. | #63, #61 |
| [L259 / source L236](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L236) | Conditional Pi host path | Remove an unselected conditional host option from implementation follow-ups. Pi remains deferred unless a supported in-process host path appears; CLI shell-out remains excluded. No host unavailability or new implementation is inferred. | #95 (umbrella only) |
| [L260 / source L237](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L237) | Deferred SQLite Run store | Remove a storage decision from implementation follow-ups, not the decision itself. SQLite stays deferred; retaining it does not request a backend change or another lifecycle authority. | [Runtime-v2 storage decision](knowledge/runtime-v2.md) |
| [L270 / source L247-L249](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L247-L249) | Partial/truncated and inferred-vs-observed legibility | Remove a second stale legibility checklist. Coverage, missingness and provenance remain required; pass/fail receipts or a rendered passing subset do not establish them. | #84, #95 (umbrella only) |
| [L287 / source L264-L265](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L264-L265) | Existing desktop chat skill-path refresh | Remove the duplicate old-session adoption line. Fresh CLI success still cannot prove in-place refresh; removal neither confirms loading nor authorizes a restart. | #65 |
| [L311 / source L288-L289](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L288-L289) | Fresh-session lifecycle and same-host context delta | Remove the fixture-adjacent qualification checkbox. Real loaded identity and same-host observations remain distinct from fixture success; no native-host or footprint acceptance is granted. | #65, #95 (umbrella only) |
| [L313 / source L290-L292](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L290-L292) | Pristine-project extension discovery/loading | Remove a stale active checklist, retaining the observed discovery boundary in existing records. CLI registration is not app loading; unchanged-evidence retries remain excluded. | #64, #95 (umbrella only) |
| [L318 / source L295](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L295) | Reviewed published-source adoption | Remove the duplicate historical publication-scope line. Reviewed public-source adoption remains separate from candidate installation and separately authorized local delivery. | #54, #56 |
| [L335 / source L312-L313](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L312-L313) | Route Ribbon publication after reviews and CI | Remove the old release checkbox, not its review/verification criteria. Historical no-CI wording is not current CI evidence or release permission; local delivery does not authorize public release or consumer installation. | #57, #60 |
| [L351 / source L328-L329](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L328-L329) | Published-source installation and per-owner adoption | Remove the duplicate release/adoption checklist. Public source, installed bytes, actual per-owner loading and scoped permission remain separate; inactive/deferred owners and unknown loaded-context proof stay explicit. | #56, #65 |
| [L446 / source L423-L424](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L423-L424) | Live Codex/Copilot/Claude LongBuild repeats and human review | Remove the multi-host empirical checklist, not its original evidence criteria or independent human mergeability review. No repeat is marked passed; new paid calls or additional model/host access still require scoped authority. | #61, #95 (umbrella only) |
| [L448 / source L425-L426](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L425-L426) | Real iOS simulator/product legibility dogfood | Remove the stale fixture-adjacent roadmap item. Real simulator/product coverage remains in the original qualification scope; target/access is not invented, presumed blocked or accepted. | #95 (umbrella only) |
| [L450 / source L427](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L427) | Safe-target live deployment dogfood | Remove the sandbox-adjacent roadmap item without removing live deployment/recovery evidence. Planning/read-only work still cannot authorize the exact target and operation. | #95 (umbrella only) |
| [L462 / source L439-L440](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L439-L440) | Public Run cancel/supersede and invalid-intake terminalization | Remove the duplicate v0.11.3 repair checklist. Both original behavior criteria remain; a record change still cannot substitute for observing a live owner's cancellation. | #52, #95 (umbrella only) |
| [L464 / source L441-L443](https://github.com/dragoshont/architrave/blob/9fd0c485076ab41ec35e48c080dd3d3b96df1d4c/ROADMAP.md#L441-L443) | Public trusted external-attestation registration | Remove the stale attestation backlog line, not trusted producer/source/target bindings. Private executor hooks or repository-authored claims still cannot establish factual resource release. | #95 (umbrella only) |

Unknown or unrun qualification is unfinished work, not an observed resource
blocker. Existing #95/#96/#97 work proceeds independently. Local delivery does not
authorize public release, installation on another target, new paid calls or
Windows provisioning; those actions retain their actual scoped permission holds.

## Optional architecture integration (#88, source released in 1.2.5)

Source packaged and released in 1.2.5 (`8bd8af5`): the optional
`architrave_cli.py architecture verify`
adapter, restricted pinned Structurizr parsing, explicit bindings, Import Linter
conformance, declared event compatibility and a synthetic Python fixture, with
the Java helper bundled and hashed in the native-host kit. Ordinary work without
an artifact is unchanged. Packaging does not by itself satisfy #88. Its remaining
original worker-conflict, packet-to-host acceptance and same-host/model comparison
obligations stay tracked in that issue; this release-source note adds no Windows,
production or review prerequisites to ordinary work.
The optional practical follow-up uses real upcoming backlog changes, not another
synthetic primary task: reuse source-cited seam/journey links in existing notes,
reconcile current WIP and selectively refresh material changes. Compare actual
delivery/useful context with ordinary source work; no new live coverage, graph
software, mandatory map or task-DAG conversion is claimed.

## Quantitative domain correction (1.2.2)

PR #91 clarifies the interrupted benchmark's quantity and calculation basis
without changing its executable oracle, and extends the existing backend
guidance with general quantitative checks. A fresh seven-scenario, two-repeat
comparison ran both pinned 1.1.1 and the corrected candidate: both passed
8/8 implementation cells and 2/2 live corrections. Separate real caller checks
covered invalid/cancelled quantities and unchanged insurance behavior.
This resolves the observed corrected task in the small sample, not a causal
improvement claim: the historical ambiguous task and these clarified trials
are not directly comparable. See [evidence](docs/domain-release-evidence.md).

## Unified domain/service guidance (1.2.1 corrective release)

Extend the existing Service Architect in place: authoritative contextual rules
and invariant behavior precede contracts, with proportional tactics and read-only
application audits challenged by the existing Judge. Preserve corrections and
source bindings in the current lifecycle rather than adding state or a second
architecture route. Distribution and runnable audit/correction probes accompany
the instruction changes. The corrective release adds 28 real matched native
trials and four read-only audits of an actual Architrave policy/lifecycle slice,
with retained failures, corrected behavioral oracles and source-bound judging.
The stable channel does not claim generalized improvement or cross-host safety;
see [release evidence](docs/domain-release-evidence.md). Publication
does not complete those requirements; do not promote it to a fully qualified
stable release until the required evidence is demonstrated.

## Bounded lifecycle corrections (1.1.1)

Separate explicitly consumed outputs from ordering, freeze actual producer
bindings, and expose stale qualification transitively. Retain check conflicts and
rerun provenance without refusing true integration observations or inventing
acceptance. Observe filesystem case behavior per affected parent, preserving
known-sensitive work and conservative unknown scopes. Native Windows/Linux,
live host behavior and measured owner-effort benefits remain separately qualified.

## Bundled YAML-backed work board (1.1.0)

Ship the richer board with Architrave first, not a universal plugin rollout.
The shared read-only renderer consumes canonical scoped state and separately
validated observation/advisory YAML. Keep written/current readiness/acceptance,
source coverage, unknowns and clocks separate. Provide task/evidence drill-down,
map/list filtering with stable totals, themes, controlled refresh and offline HTML.
Bounded explicit-session collection persists allowlisted facts before display;
AI commentary is host-authored, optional and never authority or a render-time call.

Existing installer assets and commands own delivery. Standalone distribution
and additional native harness adapters remain deferred. Browser/API checks do
not imply loaded-plugin, Windows or other-host qualification.

## Durable lifecycle state (1.1.0)

Replace writable task rows with a single bounded YAML snapshot behind the Python
state API; deterministic board and scoped agent context consume the same revision.
Stable IDs, sourced targeted corrections, decisions, separate acceptance,
exclusive attempts, relevant input fingerprints, idempotent receipts and external
reconciliation are implemented in source. Deterministic tasks import preserves
originals; generated tasks are read-only and legacy Run commits cannot compete.
See [lifecycle state](docs/lifecycle-state.md) and [qualification](docs/lifecycle-evidence.md).

The strict JSON-compatible YAML 1.2 profile preserves stdlib-only installation.
No daemon, vector service, default REQ barrier or new approval ceremony is added.
Fixture/CLI evidence is not live-host interruption qualification, installed-plugin
loading or measured reduction in owner interventions; those remain separate work.

## Current task-workflow repair (1.0.5)

Use tasks.md, not the historical SPEC ledger, for current task progress.
Retire automatic SPEC-based completion blocking while retaining advisory loop
detection, host permissions and explicit legacy Run/requirements tools. The
board reads the actual Task/Status rows and never silently replaces them with
old REQs. Previous roadmap sections below retain their original release scope;
they do not reintroduce a mandatory SPEC or declaration into current work.

## Approved delivery redesign (REQ-101..108)

Implementation approved on 8 November 2026; not a new release or a declaration
of production readiness. Preserve the existing REQ-95..100 safety and evidence
obligations rather than blanket-superseding unfinished work.

Current task progress uses **Not started**, **Started** and **Code ready**.
Finish every feature's code before the single review of the complete set.
Individual feature reviews are not part of this sequence (SPEC correction C-101).

- REQ-101: a public-safe, accessible use-case SVG and complete README map,
  distinguishing supported work categories from conditional operations.
- REQ-102: remove proven overhead and misleading/no-op wiring without breaking
  consumers, installation or required safeguards.
- REQ-103/104: native visible result-to-action binding, bounded working sets,
  actual candidate identity, safe ownership/capacity/cancellation and recovery.
- REQ-105: code-first task progress, one final source-bound review of all
  features, bounded repairs, selective invalidation and final E2E;
  resolve real nested-scope/installed-interface dead ends.
- REQ-106/107: consume consequential option comparisons without renewed retry
  budgets through native worker evidence; keep procedural learning
  proposal-first, with exact owner-bound application and rollback.
- REQ-108: real early vertical slices and explicit outcome/host/installation
  qualification, with unsuccessful and unobserved cases disclosed.

Native session/history/artifact facilities remain preferred. No second
scheduler, transcript database, compulsory debate or recursive audit board is
planned. Real-program findings inform generic acceptance cases; private session
logs, project identities and account-bearing artifacts are not published here.

## v1.0.0-beta.1 - Completion-path prerelease (REQ-95..108)

The synchronized version fields read 1.0.0-beta.1. Source preparation,
publication, installed bytes and loaded-host behavior are separate evidence.
Unmet requirement criteria remain open rather than being accepted by release.
Make the path from an owner outcome to verified delivery more reliable on
native Windows and macOS (WSL2 is not a target). CLI-created Runs apply the
configured autonomy and mutation-policy defaults like the API (REQ-95). Run
status reports lease-backed execution, owner holds and one `nextAction` from
canonical state as a conservative, best-effort mirror of `task-start`, with no
daemon, polling or forced continuation (REQ-96). A first pass at native dispatch
bounds each stage (one fixed 30 s shared preflight bound, then the lease expiry
with a reserved cleanup budget) and contains uncertain owners
(REQ-97). Lead and handoff guidance covers continuation after each child return,
deliberate integration waves and goal-preserving sub-session handoffs (REQ-98).
Repository verification guidance and the native Windows `checks` recipe name
only commands that exist and run (REQ-99). Version tooling accepts a prerelease;
the automatic release workflow stays disabled; publication is explicit
(REQ-100).

Repairs packaged and released as source in 1.2.5 (`8bd8af5`) add persisted attempt
ownership and recovery through the joined host, real abort handling, shared
preflight timing and retained admission capacity. Empty listings cannot authorize
a replacement. Recovery
binds a uniquely observed owner before cancellation/removal; unknown cleanup
still blocks. That source release does not establish the original native or
empirical qualification below, or prove that a running host loaded those bytes.
Issue closure is not substituted for current source evidence.

The later H1 checker-interruption and Codex smoke-oracle corrections on main
`9b8164a` remain unreleased and are not in installed 1.2.5. Source integration,
plugin deployment and original task acceptance remain separate.

Genuine persistence-hang/lost-reply fixture coverage remains incomplete.
Not demonstrated: a live multi-wave qualification or sustained parallel
delivery, the live native-bridge hang (fixture-tested only), host
loading of a prerelease version, loaded-context refresh after an update, and an
owner and ACL check of the durable Run key on Windows. Audit findings are
tracked as issues: F6 #77, F8 #75, F9 #61 and F10 #76. Every unaddressed item
is an issue (#40 to #87); the handover for continuing on another machine is
#39. MacOS command-level verification does not qualify those live-host cases.
Nothing here claims 1.0 final.

## v0.21.35 - Retire completed scopes, not ordinary replies (REQ-94)

Remove mandatory follow-up labels after verified delivered or non-delivery host
completion. Ordinary read-only replies must not inherit a completed task's
summary-format contract. Preserve active-delivery validation, the exact first
non-delivery termination, immutable history, recorded-edit guards and strict
explicit acceptance checks. Legacy summary-command labels remain compatible,
not required. Publish before refreshing the existing global plugin.

## v0.21.34 - Lifecycle-aware completion recovery (REQ-93)

Make the supported read-only summary command agree with the completion hook
after a genuine host completion. Return an unrelated, explicitly non-delivery
follow-up after a completed pause and a read-only follow-up after reviewed
delivery, rather than replay the consumed termination summary. Preserve the
initial exact pause summary, declaration identity, recorded-edit guards and
strict explicit delivery checks. Publish verified source before refreshing
the existing global plugin; do not rewrite historical session evidence or
claim that a later process check repairs a missed earlier prerequisite.

## v0.21.33 - Cross-repository completion recovery (REQ-91/92)

Validate exact paused/handoff non-delivery summaries against the declared
repository, not an unrelated coordinator cwd. Permit explicitly labeled
follow-ups after actual paused or reviewed-delivery host completion even when
the caller repository changes, while retaining active-delivery identity and
post-completion edit checks. Retrieve an existing pause summary read-only and
archive stopped scopes when newer owner instructions start independent work.
Publish the repair before refreshing the existing global plugin; preserve
hook enablement and host permissions. Restart GHC after the installed version
is verified to reload the plugin's command and skill surfaces.

## v0.21.32 - Bounded recovery, context and specifications (REQ-81..89, #35/#36)

Finite criterion-bound recovery through existing admission/feasibility controls,
with shared spend and retained epochs across task/lane/primary redeclarations.
Preserve genuine successor handoffs, independent safe work, holds and unknown
side effects. Rehydrate selected full requirements/corrections/Handoff after
native compaction rather than reread all history. Separate compaction usage,
outcomes and missingness from ordinary model-call totals.
Require owner-goal coverage and observable acceptance through existing
specification guidance and independent review, without a second ledger or
keyword quality score.
Show claimed/queued work in existing gray Open squares; reserve blue for
explicitly in-progress work rather than imply parallel implementation.

Canonical admission is not a general direct-host guard; hook timeout behavior
and unbound tools remain explicit coverage limits. Local checks and one real
observation do not establish lasting focus or productivity. Publish/install
verified source without resetting already-running sessions.

## Approved critical-path recovery (REQ-81/82, #35)

Extend the existing lead and owner-approved audit application, rather than add
another runtime or monitor. The coordinator retains integration ownership and
turns corrections, handoffs and repeated failures into the next criterion-bound
action. Genuine blockers stay local to dependent operations; original scopes,
grants and input owners remain intact. Apply bounded refocus to the existing
owner-selected sessions without resets and verify actual subsequent actions,
not instruction delivery alone. Instruction checks and a one-time observation
do not demonstrate lasting focus or productivity improvement.

## v0.21.31 - Session delivery audits (REQ-77..80, #34)

On-demand real-session/turn analysis through the existing review and board:
original goals and quality first, observed usage separate from semantic focus
and recovery findings, concrete proposed prompt/instruction/approach changes.
Local private packets, host-owned review and no automatic instruction mutation
or extra completion gate. Research-backed rubric does not itself demonstrate
better delivery; matched real-task outcomes remain necessary.
REQ-79/80 authorize sanitized public delivery and local installation from the
verified public source. Running sessions are not reset or restarted.

## v0.21.30 - Scoped closure (#33, REQ-73..76)

Repair completion amplification in existing delivery commands: explicit
source/dependency boundaries, selected-requirement completion, retained
unaffected amendment evidence and honest terminal non-delivery outcomes.
Preserve provenance, relevant integrity checks and owner control rather than
adding another supervisor or review phase. Compact guidance distinguishes
automated continuation, proposals and specifically authorized test substitutes.
Local validation and public-source installation are required; running sessions
are not restarted or claimed to have reloaded instructions.

## v0.21.29 - Board freshness and owner attribution (REQ-68..72)

Reviewed board repair makes generation time, refresh interval and requirement
scope visible, identifies static or potentially stale snapshots, and preserves
the existing output and coordinator history during delegated maintenance.
Repository-wide ledger evidence diagnostics remain actionable and fully enforced.
Genuine image-bearing owner requests retain image identity without accepting
agent, system or forwarded-message provenance.
REQ-71 covers locally validated public source, archives and remote installation.
REQ-72 separately verifies adoption in the three owner-referenced sessions;
installed bytes alone do not prove updated renderer or loaded-session context.

## v0.21.28 - Context freshness (REQ-66/67, delivered)

Targeted native correction scoping, explicit Run selection and managed-run context
and artifact boundaries; selected ledger source freshness includes index/worktree.
Preserve ambiguous legacy safety context and same-run resume without inheriting
historical grants. Reuse optional source-cited project knowledge and existing
learning tools; no mandatory `out/`, config, sandbox or direct-task worktree.
Published from 1479bf6 after full local validation and independent correction
review PASS; 17 independent probes pass. Downloaded archives/checksums and all
290 installed Copilot/Codex files match the public tag; native source/Python/
extension pins verify. Installed focused suites pass, hosted CI remains disabled.
Fresh sessions/reloaded extensions are needed; disk installation is not proof
that existing sessions loaded new context.

## Current branch: delivery authenticity and compact default startup

- REQ-60..64: source-bound substitute/flag inventory, owner/reference preservation,
  declared-work acceptance checks, compact Copilot bootstrap and mandatory scoped
  board startup for non-trivial work. Reuse requirements/review/board mechanisms.
- Publish and install the verified branch from remote with local validation and
  no hosted CI. Do not equate branch installation with a merged public release,
  or typed observation checks with universal model/provider authenticity.

## v0.21.26 - Session-scoped program board (#32, REQ-53..59)

Session-scoped follow-up (REQ-56): board generation requires selected session
REQs or an explicit repository-wide view; startup reminders supply lane REQs
instead of silently displaying the historical ledger.

History refinement (REQ-57): preserve the compact waterfall while combining each
row's activity bar with its full name, model and exact metrics; remove the
duplicate metrics list without dropping print or per-row log details.
Compact outline rings put current k-context and consumption values inside:
context/model limit, concentric In/Out shares of In+Out, and separate
Cache/(In+Out+Cache). In remains uncached input; blue/green distinguish In/Out.
Rows are tightened to 50px for ordinary desktop names, with full metadata in
the model-label disclosure.
The model label includes reported reasoning effort, with no inference when
unavailable; rows count recorded assistant-turn starts separately from calls.

Overview cleanup (REQ-58): a short task title and deduplicated repository list
replace the audit-style header while preserving the visual tile dashboard
and complete status/evidence/review legend.
Progress, history and review metrics have concise labels; empty warning tiles
are omitted. Provenance and technical explanations move under Board details.
Print/export metadata is print-only, while actionable issues remain visible.

Artifact locator/digest recognition, separate declared review bindings and
placeholder rejection extend the existing board/gates. Snapshot generation,
page/export observations, terminal state, working-tree ledger identity and
plugin-only structural scope are labelled separately. History is cumulative;
synthetic groups are not workers. Print preserves full names/exact values and
all errors, with optional real-browser/PDF acceptance cases. Actor-provenance
and scoped-review semantic fixtures extend evidence-first calibration. Source
delivery accepted with independent review PASS, local manifests and actual
browser/PDF checks. Published v0.21.26 from dd4889f; downloaded public archives
match all 282 tagged files. No new model-performance or installed-behavior claim:
plugin update and fresh sessions/board regeneration are still needed for adoption.

## v0.21.25 - Evidence-first analysis (#31, REQ-48..50)

Issue #31 (REQ-48..50) strengthens
evidence-first analysis in existing contracts and semantic calibration, including
honest compatible question metrics. Independent review PASS; retained synthetic
misses are not proof of eliminated reasoning errors or measured productivity benefit.

## v0.21.24 - Visible lanes and live board (REQ-43 through REQ-46)

- [x] Context flags use current usage and rotate at task boundaries; self-rotation is between waves.
- [x] Visible lanes, independently reviewed deliveries, session-verified review notes, and coordinator-only board startup checks are implemented and released.
- [x] `requirements --done --handoff` passes for Architrave: 46 accepted requirements, one withdrawn.

## Completed - Cross-repository GHC coordination (REQ-29 through REQ-35)

- [x] Lead/CTO/skill behavior preserves owner intent, verifies evidence, rotates at the context budget, answers stream status from one machine-readable lane table, and never resurrects superseded sessions.
- [x] REQ-30's narrowed live mechanics proof is recorded in SPEC.md; the one-day REQ-36 dogfood was withdrawn by the owner (C-35).
- [x] Delivery remained in lead/CTO/skill behavior; no new gate subcommand, runtime, or fixture program was added.

## v0.21.10 - Multi-repository lanes (REQ-25 through REQ-28)

- [x] Policy and lead contract: single-repository batch, one writer per component repository, effective push targets, child capability preflight, shared build/disk slot.
- [x] Public v0.21.10 release (PR #30) and verified local Copilot/Codex/native 0.21.10 reinstall; fresh sessions needed for loaded instructions.

## v0.21.9 - Scoped signing grant reuse (REQ-24)

- [x] Source contracts: lead executes existing-identity authorized signing; CTO removes duplicate gates, not real host/keychain/Run checkpoints.
- [x] Public v0.21.9 release (PR #29) and verified local Copilot/Codex/native 0.21.9 disk reinstall; fresh sessions needed for loaded instructions.

## v0.21.8 - Proportional execution repairs (REQ-20 through REQ-23)

Released at v0.21.8 (PR #28); local Copilot/Codex/native 0.21.8 disk installations verified. Existing sessions need fresh instructions; disk identity is not loaded-session proof.

- [x] Lead and CTO remove invented snapshot, circular checkpoint and duplicate phase-approval gates while preserving real host/Run/consent boundaries.
- [x] Supported target-only window navigation stays with the exclusive input owner; missing UI evidence does not deny an independent CLI path.
- [x] Adjacent worker, backend, infra, observer and rubric contracts distinguish precautions from constraints and activity from observed delivery.

## v0.21.7 - Supervision lessons (REQ-16 through REQ-19)

- [x] Persist gate claims in the coordinator's requirements file before commit/dispatch.
- [x] Bind successor handoff to the predecessor SHA; SDD scratch is only a cache.
- [x] Same-pass loop/idle-owner corrections, current-coordinator and verbatim-mandate checks,
  source-bound evidence rather than accepted-count inflation, rare automation edits.
- [x] Locally verified no-CI release and Copilot/Codex/native installs (PR #27, v0.21.7).

## v0.20.1 - Review hardening

- [x] Cross-worktree requirement claims; prose SPEC.md not adopted; fail-closed missing source.
- [x] Private rotated gate logs; improvement ledger owner gate and compare-and-swap.

## v0.20.0 - Spec-driven core restored

- [x] Spec-first contract by default; `SPEC.md` default requirements file validated by `checks` and `quality-gate`.
- [x] Runtime-owned REQ binding and claims in the Run EventLog; completion refused until bound REQs are accepted.
- [x] Gate output hygiene (tail plus full log on failure).
- [x] Improvement proposals with before/after evidence, human approval and per-model harness pruning review.
- [x] README full capability set.

## v0.18.0 - Long-program requirements ledger

- [x] `requirements` gate: REQ table with testable acceptance, evidence for accepted, typed owner corrections, required Handoff (Next / Failed approaches / Verify).
- [x] `--claim` refuses duplicate or closed lanes and seeds kickoffs; `--done` decides program completion.
- [x] `--handoff` keeps rotation state in the committed requirements file, not a worktree-local SDD ledger.
- [x] Contract: get-bearings start, blocked-to-owner escalation, code outranks notes; executable-first lesson promotion and human-gated skill changes.
- [x] Runtime-owned claims in the Run EventLog; gate output hygiene; per-model harness pruning review (0.20.0).

## Next - OpenCode sessions and upfront challenge

- [x] OpenCode WorkPacket bridge through a running local `opencode serve`
  session API: worktree-bound session, existing agent, bounded poll, interrupt
  on timeout, host permissions reported but never answered; candidate only.
  Fixture tests plus one live local edit; other OpenCode releases unqualified.
- [x] Lead contract challenges contradictions and risky assumptions at intake
  and asks only material questions.
- [x] Optional `components` map and `components` gate: checkouts outside
  session scratch, push target is the component repo and never its upstream,
  service checks before UI checks; lead contract keeps one writer per component.

## v0.14.3 - Authoring skills and benchmark coverage

- [x] Add explicit-only, host-neutral agent-authoring, skill-authoring, and
  MCP-integration skills; keep them plugin-only and permission-neutral.
- [x] Add three repository-fixture benchmark scenarios for agent-role changes, skill authoring,
  and MCP integration design; make no provider-backed or comparative claims.
- [x] Update README Executive Summary, release notes, skill inventory and
  worker-boundary wording.

## v0.14.2 - Host capability inheritance

- [x] Lead-agent tool inheritance, optional adoption and plugin-relative guidance.
- [x] Visible independent tracks with capability-based native subagent fallback.
- [x] Explicit child skill handoffs and one bounded development/research/writing
  skill, with evidence-backed author voice and no nested supervision.
- [x] Mac local 0.14.2 payload enabled through the supported marketplace flow;
  five readable skills resolve to the stable local plugin root.
- [x] Fresh Copilot CLI lead/skill smoke: name-based loading, plugin-relative
  contract access and a source edit in an unadopted repository.
- [x] Fresh installed-lead native child smoke: one bounded writing worker
  invoked `architrave-work`, read supplied facts/voice samples and returned a
  grounded draft without edits, grandchildren or publication.

## v0.14.1 publication scope - Session instrument

- [x] Ordinary-session display in the same portable renderer, without a Run,
  repository or named agent; lightweight discovery does not disclose Run schemas.
- [x] Passive host events for bounded activity and usage, selected vs observed
  model/effort, truthful unknowns, no routine transcript/model traffic.
- [x] Owned SDK-subagent names, roles, lifecycle, explicit assigned slice and
  model details; app-native child-session visibility explicitly unavailable.
- [x] Implement the approved Apple-like Session instrument in the same renderer:
  telemetry rail, context occupancy gauge, quiet indeterminate activity and
  expandable role/slice/model/status lanes; no illustrative stages or counts.
- [x] Batched 1280px light / 360px dark browser contract, host-theme overrides,
  reduced motion, keyboard focus across updates, eight states, long content,
  unknown usage and close/opt-out interactions; synthetic data, not host proof.
- [x] One-shot opening, session dismissal, durable user preference and explicit
  standalone one-file adoption, with no permissions or orchestration changes.
- [x] User-directed default-on Copilot legacy plugin contribution, explicit
  host-reported provider identity and confirmed-open persistence; opt-out and
  existing user/project providers remain intact.
- [x] Live desktop/narrow rendering and exact-source close-this-session followed
  by supported reload/no-reopen; global checkbox was not exercised.
- [x] Preserve committed v0.14.1 corrections through `f8dcf02`; later release
  fixes must still be preserved before eventual landing.

## Milestone 10.1 - Optional Route Ribbon (v0.14.1 candidate)

- [x] One portable, optional Copilot canvas with a segmented route and evidence
  inspector, responsive keyboard navigation and explicit snapshot freshness.
- [x] Bounded Python projection of authenticated Run state/events; scoped done,
  source-bound product observations, superseded history, stops and retry
  fingerprints remain separate. No orchestration or canonical state writes.
- [x] Domain-keyed durable display snapshots, extension-reload rehydration,
  loopback-only serving and opt-in managed project installation/refresh.
- [x] Stacked workstream views grounded in Run/task lanes and work kinds, with
  independent slices/source/owner and explicit BLOCKS vs display-only INFORMS.
- [x] Fresh joined native semantic producer with source/policy/holds/owner/
  challenge binding, actual host family and one-use evidence.
- [x] Retired automatic quality registrations; exact recognized transactional
  retirement, custom-hook preservation and explicit executable check cadence.

## Milestone 10 - Truthful adaptive supervision (v0.14.0)

- [x] Agent-estimated finite on-demand feasibility reset, cumulative observed
  budgets, atomic admission and expiry/unknown-signal regressions.
- [x] Provenance-separated executing/adopted/installed/loaded identities and
  session-scoped native worker visibility; missing observations stay UNKNOWN.
- [x] Exact source/task/criterion product milestones distinct from path-touch
  activity, and one-use owner primary-path correction preserving human holds,
  acceptance, policy, side effects, baseline and budget clocks.
- [x] Product gate registration/completion reject frozen evidence from a
  superseded objective or changed source; path correction rejects junctions.
- [x] Hypothesis/reproduction/verified advice contract and bounded actionable
  handoffs. No generic process manager, daemon or new dependency.

## Milestone 1 — Foundation (this commit)
- [x] Architecture + adoption model (`README.md`)
- [x] Per‑repo config schema (`kit/architrave.config.schema.json`) + example configs for PhonoDeck / Sideport / Tessera
- [x] Platform knowledge packs (researched + cited): Apple HIG, Microsoft Fluent 2 / WinUI, Web + React + component‑driven dev
- [x] Design‑token + design↔code reconciliation backbone (`knowledge/design-tokens.md`)
- [x] Operations/admin UX knowledge pack (`knowledge/operations-ux.md`): onboarding, offboarding, inventories, app catalogs/uploads, RBAC, health, diagnostics, queues/jobs/schedules, and operational state truth.

## Milestone 2 — Agents (port + generalize from PhonoDeck)
- [x] `agents/ux-architect.agent.md` — platform‑agnostic IA/flow/state, grounded per‑repo by config + Storybook.
- [x] `agents/operations-ux.agent.md` — source-backed operational/admin product UX patterns and contract requirements.
- [x] `agents/ui-visual.agent.md` — platform‑agnostic visual hierarchy/tokens; loads the platform pack for specifics.
- [x] `agents/platform-design.agent.md` — **pluggable**: reads `config.platform` and the matching `knowledge/*.md` (Apple HIG / Fluent / Web).
- [x] `agents/architrave.agent.md` — the config‑driven, judge‑gated harness (understand → propose → judge → implement → reconcile → tests → judge → verify).
- [x] `agents/adversarial-judge.agent.md` — LLM‑as‑judge against `gates/rubric.md` (cross‑platform).
- [x] `agents/tournament-analyst.agent.md` — isolated, read-only option comparison for materially risky decisions.
- [x] `agents/cto.agent.md` + `skills/architrave-cto` — on-demand stall, scope/budget and feasibility guidance; no mandatory startup review.

## Milestone 3 — Gates (DONE)
- [x] `gates/rubric.md` — cross‑platform evaluation rubric (spec / design‑language / platform / adversarial / security / a11y / reconcile / tests / verification).
- [x] `python gates/gate_runner.py reconcile` — design↔code drift checker (regenerate from tokens via `config.tokenBuild`, diff against committed code).
- [x] `python gates/gate_runner.py checks` — deterministic gate runner driven by `architrave.config.json` (generate/build/test + designMap/tokens JSON valid; `--quick` for focused validation).
- [x] `python gates/gate_runner.py quality-gate` — lightweight quick gate (fast JSON guard + reconcile/judge reminder).
- [x] No automatic quality-hook registrations, packaged definitions or installer migration machinery.
- [x] Native tool-blocking hooks removed; explicit tool admission/source/evidence checks and passive Ribbon/companion event observation retained.
- [x] `harness/architrave_cli.py init-run` + `validate-run` + `semantic-review` — durable run artifacts, learning notes, and optional judge prompt helper.

> **Cross-platform:** since 0.21.0 every gate, harness command and installer is
> invoked directly as Python. Exit codes stay PASS / FAIL / BLOCK / DRIFT (0 / 1 / 2 / 1). Copied core paths
> support Python 3.9+, while optional Codex role adoption requires Python 3.11+.

## Milestone 4 — Distribution
- [x] **Plugin packaging** — `plugin.json` + `.github/plugin/marketplace.json`. Local and marketplace plugin installation and agent loading were verified on Copilot CLI v1.0.64. Shared packaging does not qualify loading or enforcement in the Copilot app or VS Code; see [Host boundaries](README.md#host-boundaries).
- [x] **Codex / ChatGPT packaging** — `.codex-plugin/plugin.json`, three plugin-only Agent Skills, two generated project roles, opt-in role installation/update, bounded dual-family launchers, and disposable plugin/role/MCP runtime smokes. Normal roles inherit parent MCP/skills/permissions and are documented as advisory contexts, not mandatory security gates.
- [x] `python tools/install_update.py install` — per-repo grounding: copies agents, gates, knowledge and harness, scaffolds `architrave.config.json`, injects the `AGENTS.md` stanza (idempotent), and drops `copilot-setup-steps.yml`. Install and update use transactional, symlink-safe writes without compatibility migrations.
- [x] `AGENTS.md` (kit) + a per‑repo `AGENTS.md` stanza template (`templates/AGENTS.stanza.md`) — the cloud‑agent reach.
- [x] Prove on Sideport (web) — adopted on an isolated worktree (branch `architrave-adoption`, based on the UI branch's committed HEAD). The installer wired the gates to Sideport's real `tsc -b && vite build` + `eslint`; baseline gate green; ran the Feature‑Builder harness for a grounded a11y change (`aria-current` on the primary nav + the onboarding step‑tabs — WCAG 2.2 / web pack), with a consistency sweep; post‑change gate green. The config was corrected to the repo's real scripts (`test`→`lint`, `screenshot`→`test:screens`).

---

**Status: M1–M4 complete.** The kit is built, cross‑platform tested, packaged as a Copilot/Claude plugin, installable per‑repo, and proven on a non‑PhonoDeck repo. The public repo is `dragoshont/architrave`.

## Milestone 5 — SDD + Learning Hardening
- [x] Existing request/contract drives direct work without separate intake or planning artifacts; a Tournament of Options only for materially ambiguous or high-risk choices.
- [x] Compact canonical Run state plus authenticated events and one rolling recovery snapshot; phase/status/audit views are rendered on demand.
- [x] Run v1 migration support retained without requiring legacy projection files for Run v2.
- [x] Validator hardening for canonical state, event integrity, recovery state, and compact artifact receipts.
- [x] Direct validator fixture tests (`scripts/test-validate-run.py`) covering valid and malformed run artifacts.
- [x] Learning artifact validator (`harness/architrave_cli.py validate-learning`) for required learning files, local markdown links, and obvious secret patterns.
- [x] Proposal-only lesson promotion (`harness/improvement.py promote-lesson`), Markdown-only with content/source-bound provenance; `--apply` is retired because caller-supplied approval fields are not authentication.
- [x] Candidate-row lesson promotion picker (`harness/improvement.py promote-lesson-picker`) for `.architrave/learning/repo-lessons.md`.

## Next SDD Phases
- [x] Python execution validation in CI for run-artifact, learning, and promotion harness commands.
- [x] Python execution validation in CI for all gate commands.
- [x] Expanded benchmark scenario suite: representative scenarios across UI, backend, full-stack, plan-only infra, operations UX/read-only runtime, YAGNI, and learning promotion.
- [x] Interactive lesson promotion picker for `.architrave/learning/repo-lessons.md` candidate rows.
- [x] Deterministic stale-learning guard that validates repo-profile and lessons against current repo files before promotion.
- [x] Deterministic stale-fact recovery that marks unsupported local-link facts as `UNVALIDATED` before promotion.
- [x] Semantic stale-fact recovery that checks prose claims beyond local file references via provider-backed JSONL findings plus deterministic exact-line `UNVALIDATED:` recovery.

## Milestone 6 - Repository Profiles
- [x] First-class `kind: knowledge` schema contract with no synthetic UI fields.
- [x] Cross-platform Python knowledge installer profile.
- [x] Profile-aware gates, agent routing, examples, and cross-platform fixtures.
- [x] First-class Codex CLI packaging and role routing (issue #4; release/rollout follows the gated phase ledger).

## Milestone 7 - Durable Outcome Runtime

- [x] `architrave.run.v2` schema with Outcome, Acceptance Matrix, TaskGraph,
	WorkPackets, policy, checkpoints, external checkpoints, artifacts, workers,
	gate results, and explicit Run/task states.
- [x] Atomic Python runtime with hash-chained typed events, interrupted-append
	recovery, repository drift checks, leases, resume, and v1 migration.
- [x] `current-task`, `approved-program`, and `advisory-only` autonomy separated
	from the Phase Ledger projection.
- [x] Default-deny scoped mutation policy, trusted external-checkpoint resolution,
	uncertain-side-effect reconciliation, and deployment receipts.
- [x] Challenge-bound additive mutation-policy amendments for an existing Run,
  enforced by a store-private transaction capability.
- [x] Managed native/command worker adapters with bounded/redacted output and
	coordinator-only Run task completion. Actual subagent dispatch and permissions
	depend on the host; see [Host boundaries](README.md#host-boundaries).
- [x] Isolated git worktrees, mutable-path validation, candidate patch artifacts,
	and coordinator integration.
- [x] Mechanical invariant/dead-control engine and risk-based R0-R4 evaluation.
- [x] Web/Electron/iOS/deployment legibility and compile-only false-PASS tests.
- [x] LongBuild fixture/scenarios, recovery/external/parallel/deployment-policy
	dogfood, repeat metrics, false-PASS and intervention reporting.
- [x] Existing config/plugin/install paths remain compatible; v1 and v2 validators
	run through the Python CLI (`harness/architrave_cli.py`).

## Milestone 8 - Host-owned Execution Policy
- [x] Canonical agents, Run state, WorkPackets, docs, and templates contain no model class, tier, provider, reasoning, or context recommendations.
- [x] Host-native custom-agent/subagent delegation is used only for bounded isolation, parallelism, permissions, expertise, or independent review.
- [x] Durable Copilot WorkPackets use a minimal joined-session tasks RPC extension,
  with independent observed gates, source-bound evidence, orphan cleanup and
  side-effect-free recovery. No nested agent CLIs or provider/model overrides.
- [x] Risk-based verification requires deterministic evidence and independent reviewer identities without constraining host model choice.
- [x] Compact Run v2 artifacts replace eager per-agent plans, reports, status files, and per-transition snapshots.

## Milestone 9 - Thin mission supervisor (v0.13.0)

- [x] Small canonical startup contract and on-demand lane/recovery/review packs;
  existing CTO checklist applies inline.
- [x] Direct-work default; bounded native parallel children, exclusive mutable
  ownership, compact returns and no recursive spawning.
- [x] Event-driven Copilot transport; task-scoped sibling lifecycle commutation
  without weakening policy, human holds, source or ownership checks.
- [x] Three-active limit, finite native turn/time/output bounds, new-evidence/
  hypothesis retries and deterministic two-identical-failure stop.
- [x] Frozen one-run direct A / two-child B baseline and candidate evaluation,
  with unavailable context/cost telemetry separated from byte proxies.
- [x] Current official Copilot/Codex capability investigation and supported
  Codex local marketplace packaging. Desktop execution is not inferred from CLI
  discovery; the audit records the observed boundary and one owner smoke prompt.
