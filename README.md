# Architrave

**Research. Decide. Build. Challenge. Deliver.**

Architrave is **a well-tested steering mechanism based on experience gained over a year of spec-driven development**.
It helps an agent stay aimed at the owner's goal: make the smallest useful
change, run real checks, keep independent work moving and recover from mistakes
without losing task state. It is not a formal specification-development
framework or a new agent runtime.

"Well-tested" refers to repository source tests and retrospective observation.
Those checks do not prove behavioral causality, universal agent compliance,
lower token cost or reliable autonomous delivery on every host.
See [evidence and limits](docs/lifecycle-evidence.md),
[observed trials](docs/domain-release-evidence.md) and the
[retrospective audit](docs/orchestration-audit.md).

## Steering workflow

1. **Goal and outcomes.** Keep the original request, scope and 2-4 lightweight
   outcome milestones in existing task criteria or notes. Reuse settled design
   decisions and ordinary user specification documents; do not generate SPEC/REQ
   declarations, a second plan authority or a new approval gate.
2. **Smallest real slice.** Take the shortest real executable action against the
   requested target, implement the owned behavior before scaffolding and run focused checks.
   Journeys define deliverables/evidence; build technically connected cases as
   coherent slices. Exercise an early representative real path for consequential
   in-scope integration, and a risky dependency discriminator only when it can
   materially change implementation; bounded/source-only work needs focused checks.
   Keep original journey counts separate from code readiness/live qualification.
   Preserve existing tests; do not fabricate provider results. Code ready records
   written implementation, not successful runtime qualification.
3. **Owners and parallel work.** Keep one writer per mutable scope and one
   integration owner. Dispatch eligible independent work to actual host capacity;
   missing optional fields and pending tests are not automatic blockers.
   Use the smallest useful team: coupled/local work stays with one owner;
   disjoint verifiable slices can start early without a forced serial trial.
   Diagnose the exact obstacle, check its owner and authority, and continue
   unaffected work. Real refusals, stops and uncertain effects still bind.
4. **Review and delivery.** Apply the owner's review count and risk requirements.
   Mechanical work can rely on deterministic evidence when it covers every
   criterion and no higher floor applies. Return fixes to authorized implementers
   and recheck affected behavior and cross-impact.
   Merge, packaging, release and installed behavior are separate outcomes.

Use the [lead contract](agents/architrave.agent.md) and
[active-solving sequence](knowledge/execution-policy.md#active-solving-sequence) for routing,
[ownership-aware problem management](knowledge/execution-policy.md#ownership-aware-problem-management)
for blockers and [final review and publication handoff](knowledge/execution-policy.md#final-review-and-publication-handoff)
for delivery.
No role procession, repeated pre-review or routine phase approval is required.
Routine bugs use direct focused work, medium features targeted existing
skills/notes, complex ambiguous multi-component work optional UE. Reuse
[source-cited knowledge](knowledge/execution-policy.md#task-scale-and-source-cited-knowledge)
only when ongoing work benefits; no mandatory architecture map or graph tooling.
Compare alternatives when
  an architecture choice, migration, security concern or recurring failure
makes the decision material, not for every edit.

## Recorded task state

For selected lifecycle work, read **`.architrave/state.yaml`** through
`python harness/architrave_cli.py state --repo <target> context`. The
[lifecycle API](docs/lifecycle-state.md) keeps goals, tasks, criteria, original
sources, corrections, attempts, scoped evidence and idempotent receipts in one
locked snapshot. Progress is blank, **In progress** or **Code ready**, separate
from acceptance, disposition and permission.

Only for requested migration, import existing `tasks.md` once at a reconciled ownership boundary. After
selection it is historical input or a generated read-only compatibility view,
never a competing writer. Malformed selected state fails explicitly rather
than falling back to another task source. Do not edit the snapshot manually.
Restore the current case, phase, holds, consumed inputs and next action from
scoped context after compaction; the transcript is not the task database.
Recorded state improves recoverability, not authenticated human provenance or
a guarantee that an agent will consume it correctly.

At a child return, check the assignment, supported host evidence and any selected state. Match the
exact attempt, source, inputs, terminal activity and effects before integration
or retry. A notification invalidates old observations; it is not completion or
permission. Reconcile unknown receipts and live owners, then immediately execute
or dispatch eligible work. A half-hour oversight check is a safety net, not the
next dispatch trigger.

The [program board](docs/program-board.md) and
[dashboard](docs/dashboard.md) read the same revision. Use them on request or
for needed observations, not as startup steps. Start the authorized producer
without optional metadata reads. See [session recovery](knowledge/execution-policy.md#session-recovery)
for shared blockers, lost controls and native approvals.
Children reuse the parent's scope. Read-only questions and trivial edits need
no board or initialization.

## What you can use it for

Use the smallest relevant part, not every role for every task.

| Work | Grounding and boundary |
| --- | --- |
| Research, knowledge and writing | Repository sources and verifiable claims; no invented UI or mandatory Storybook. |
| UI and operations UX | Existing components, design tokens, platform guidance, keyboard/accessibility and real loading/error states. |
| Backend and full stack | Authoritative domain rules, architecture and contracts through the existing Service Architect; routine work needs no modeling ceremony. |
| Debugging and maintenance | Reproduce the defect, trace consumers and verify the requested behavior. An unused-looking file is not deletion evidence. |
| Cross-repository delivery | Non-overlapping owned slices, integrated source and current evidence. Sustained autonomous parallel delivery remains separately qualified. |
| Review and recovery | Focused independent challenge, real-session audits and selective CTO/option analysis, not automatic watchdogs. |
| Infrastructure and runtime | Plan/read-only by default; mutation needs exact scoped authority, receipts, reconciliation and live verification. |
| Release and installation | Exact source/package/install identity and actual loading readbacks; source tests alone do not prove installed behavior. |
| Agent, skill and MCP authoring | Explicit authoring requests use the matching focused skill; ordinary tool use adds no framework. |

## Child sessions and resumable work

One lead owns integration. Children receive an objective, owned paths, task and
attempt IDs, current inputs and expected result; return compact evidence rather
than entire transcripts. In the Copilot app, visible coordinated sidebar
sessions are the default for independent lanes and reviews when available.
In a CLI, Architrave uses native subagents when available.
Children do not spawn grandchildren; a continuous trace stays direct.
Model and reasoning choices remain in your host settings.

`workers.maxParallel` defaults to three and can rise to twenty. Managed Run
admission enforces its configured bound, not a global limit on direct host tools.
The lifecycle API records ownership but does not dispatch, cancel, merge or
authenticate an owner grant. Unknown host activity does not release a writer.

Optional adopted Runs retain checkpoint, worker, workspace and recovery paths.
An adopted Run can flag a primary product criterion as stalled, but that control
requires an explicitly selected Run and does not govern all host calls.
See [runtime boundaries](docs/runtime-v2.md) and
[long-running steering](docs/long-programs.md).

### Program oversight (CTO)

Use the CTO for a genuine stall, material scope/budget decision or owner-requested
cross-session oversight. A host-owned schedule may check real goal progress,
claims versus observations, idle eligible work and uncertain effects. It never
implements or grants permission. Run checkpoints, confirmation-required operations,
scoped grants and typed trusted checkpoints (signing, MFA, safe write target,
human judgment) always stay with you.

## Keep useful knowledge between tasks

Learn from observed mistakes: retain the failing approach, actual correction,
source and limits in existing records. Useful repository facts and candidate
lessons can become guidance after validation and authorized review.
Learning helpers check stale facts; they do not automatically rewrite policy or
prove productivity improvement. See the [learning guide](knowledge/learning-loop.md).

## Agents and skills

Fourteen optional roles cover coordination, research, UX, visuals, platform,
service architecture, backend planning/implementation, infrastructure, runtime
observation, option comparison and independent judgment. They are contexts, not
a mandatory team. See [`agents/`](agents/).

For shared software work, the optional [software overlay](docs/software-coordination.md)
uses the external `portable-coordination` skill and existing host records.
Solo development needs neither the skill nor a new ledger.

The plugin exposes `architrave`, `architrave-work`, `architrave-cto`,
`architrave-tournament`, `architrave-review`, explicit agent/skill/MCP authoring
skills and [architrave-security-audit](skills/architrave-security-audit/SKILL.md).
Request the latter explicitly to check documented controls, for example
“Audit export telemetry against our log field policy.” It is read-only and
does not run as part of ordinary review or release checks.

Vendored third-party skills retain their upstream licenses:

| Skill | Source / license |
| --- | --- |
| `systematic-debugging`, `verification-before-completion`, `writing-skills` | [Superpowers](https://github.com/obra/superpowers), MIT |
| `skill-creator`, `webapp-testing` | [Anthropic skills](https://github.com/anthropics/skills), Apache-2.0 |

The retired Superpowers subagent workflow and its MIT license remain in Git
history, not plugin discovery. This does not remove selected Run compatibility.

## Install the plugin

Use your host's plugin manager. This kit is **v1.2.12**; the examples below
target that version once its tagged publication is available.
Tagged publication, local installation and actual loaded context are separate receipts.

```bash
copilot plugin marketplace add dragoshont/architrave#v1.2.12
copilot plugin install architrave@architrave
```

```bash
claude plugin marketplace add dragoshont/architrave
claude plugin install architrave@architrave
```

```bash
codex plugin marketplace add dragoshont/architrave --ref v1.2.12
codex plugin add architrave@architrave
```

Start a conversation and invoke `/architrave` or select the Architrave agent.
Plugin-only use requires no repository adoption. Discovery, loaded instructions
and execution vary by host.

## Optional repository setup

Run the canonical installer from the kit:

```bash
python3 /path/to/architrave/tools/install_update.py install /path/to/your/repo
# For documentation, automation and other non-UI repositories:
python3 /path/to/architrave/tools/install_update.py install --profile knowledge /path/to/your/repo
```

Configure real sources and build/test recipes in `architrave.config.json`.
Add `--codex` for generated project roles; plugin skills remain in the plugin.
UI uses configured design sources/tokens; backend uses architecture/contracts.
Optional infrastructure/runtime configuration never grants mutation authority.

For multiple repositories, use the existing `components` map with each
repository's identity, local path and optional `consumes`, `service` and `ui`
recipes. `python3 gates/gate_runner.py components` validates local identities and
reports unpushed/dirty work; `--test` runs service before UI and skips UI on
service failure. It does not require a REQ ledger. See
[`kit/examples/coordination.architrave.json`](kit/examples/coordination.architrave.json).

## Checks and experiments

```bash
python3 gates/gate_runner.py checks --quick
python3 gates/gate_runner.py checks
python3 scripts/test-components.py
python3 scripts/test-delivery-focus.py
python3 scripts/test-lifecycle.py
python3 scripts/test_install_update.py
python3 scripts/check_manifests.py
```

Checks must be configured and invoked. Ordinary `checks`, `quality-gate` and
`components` do not inspect a formal requirements ledger, even if SPEC.md or
config `requirements` exists. The explicit `requirements` command remains for
compatibility. Preserve ordinary user specification documents unchanged.
The manifest suite requires a git checkout, Python 3.11+ and `npx`; scan-only is
not the full suite. Source-contract checks are not real-model compliance tests.
See [check cadence](docs/quality-check-cadence.md), the
[benchmark guide](docs/longbuild.md) and [audit](docs/orchestration-audit.md).

## Compatibility and safety boundaries

The cleanup removes implicit formal-development gates, not active consumers.
The explicit `requirements` and `delivery-audit` CLIs, legacy board selectors,
Run APIs and native bridge remain compatibility interfaces.
Existing installers, runtime checks, historical evidence and safety-only lifecycle
operation capsules consume these paths. They are not ordinary development
prerequisites, and inspection does not authorize their side effects.

Canonical lifecycle state remains the sole task authority once selected.
Retained Runs preserve default-deny policy, checkpoints, receipts, cancellation
and uncertain-effect recovery; they cannot become a competing task writer.
No blanket deletion of user specifications, active goals, criteria or receipts
is part of this cleanup. Historical release details stay in
[CHANGELOG.md](CHANGELOG.md), not the current development procedure.

## Host boundaries

The plugin adds instructions, roles and skills, not missing tools or
MCP servers. Host-owned session admission, permissions, questions and model
selection remain host-owned. Worktrees are not an
OS security sandbox. Recorded grant labels do not authenticate human approval.

The native `architrave` skill includes essential steering without requiring a
second plugin-file read. A successful hook does not prove the lead ran or that
the lifecycle CLI is accessible. Report missing capabilities and continue
independent authorized work. See the [builder retrospective](benchmarks/RESEARCH.md#native-builder-retrospective-v126).

Source/fixture evidence does not establish universal host support:
Copilot CLI trials are build-specific; Copilot app/VS Code loading and in-place
refresh remain separately qualified. Codex package/role tests are structural
evidence; desktop installation does not prove execution or ChatGPT loading.
Claude registers no equivalent Copilot hooks. OpenCode has an optional adapter
for an already-running local server, not a plugin; Pi is unsupported.
See [observed host trials](docs/domain-release-evidence.md),
[adapter audit](docs/orchestration-audit.md) and
[hook protocol limits](docs/quality-check-cadence.md#host-compatibility).

The optional joined native Run bridge is installed separately with
`tools/install_update.py native-host-install`; it does not govern sidebar
sessions or direct host tools. [Route Ribbon](docs/route-ribbon.md) reads selected
Run snapshots; Session companion observes host activity. These panels do not
dispatch or grant authority. The [native review contract](docs/native-semantic-review.md)
retains source/evidence binding and recovery limits.

## Updates and release boundaries

Update through the host manager, then reconcile copied/customized roles before
an authorized `tools/install_update.py update --agents` (and `--codex` if used).
Plain update preserves local agents/configuration and is intentionally partial.
It names managed roles whose bytes differ, without inferring whether they are
customized or outdated. The kit stamp does not certify those roles.
For a smaller local Copilot install, use the [verified serving projection](docs/delivery-authenticity.md#local-serving-projection);
the repository marketplace still serves the full source.
See [migration](kit/MIGRATION.md).

Never restart active sessions merely to adopt a candidate. Keep their loaded
version and rollback package until a safe coordinated transition; source,
package, installed bytes and actual loaded context are distinct. Use the
[exact refresh recipe](docs/delivery-authenticity.md#repeatable-copilot-plugin-and-native-refresh)
only within its actual grant, with every-file readback and preserved settings.
In-place refresh remains [unqualified](https://github.com/dragoshont/architrave/issues/65).

A candidate is reviewed before integration. Preserve any concurrent release
owner's metadata; use the supported version/CI/tag/archive path only at the
coordinated release boundary. A branch push, local archive or version string is
not a tagged release or installed product acceptance.

## Full capability set

The current entrypoints are the lifecycle/task API, board and dashboard,
configured gates, domain/platform knowledge packs, optional roles and skills,
session audits, learning helpers, installer and optional Run/native adapters.
See [CLI source](harness/architrave_cli.py), [gates](gates/),
[runtime](docs/runtime-v2.md), [architecture integration](docs/architecture-integration.md),
[learning](knowledge/learning-loop.md) and [installer](tools/install_update.py).

## Further reading

- [Lifecycle state and recovery](docs/lifecycle-state.md)
- [Long-running steering](docs/long-programs.md)
- [Execution policy](knowledge/execution-policy.md)
- [Repository adoption and migration](kit/MIGRATION.md)
- [Design tokens](knowledge/design-tokens.md) and [backend guidance](knowledge/backend.md)
- [YAGNI](knowledge/yagni.md)
- [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) · [Releases](https://github.com/dragoshont/architrave/releases)
