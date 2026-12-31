# Delivery authenticity

This is a retained compatibility and evidence reference, not a formal
development procedure. Current work follows [steering](long-programs.md) and
the lifecycle API; ordinary gates do not discover SPEC.md or require a REQ
ledger. Explicit audit consumers and safety/reconciliation paths remain intact.

Ordinary work uses canonical lifecycle state: `.architrave/state.yaml`, kept
through `python harness/architrave_cli.py state` (see
[lifecycle-state.md](lifecycle-state.md)). Without selected state, an existing
`tasks.md` is a one-time migration input, not a competing authority. The
SPEC/REQ completion barrier is retired. Startup guidance and advisory loop
detection remain; retained pre-tool-use handlers leave old declarations
untouched and return `{}`. The declaration workflow from **Declare the original
task** onward is a **legacy explicit opt-in** check for a session that chooses
to declare REQ delivery. It is not a prerequisite for closing an ordinary turn.

The owner's requested outcome is the acceptance target. Working UI, storage or
orchestration is not evidence that an unexecuted provider worked. A test-only
label, an earlier result or a narrower agent-written requirement cannot replace
that outcome.

## Small default, on-demand detail

The plugin's small session bootstrap points to the lead skill; it does not
inject every role or policy. Non-trivial work uses the selected lifecycle
state and its optional board. It does not need a REQ declaration. Read-only
questions and trivial edits need neither. Assigned children follow their
parent scope and board, not a second supervisor. Only a session that opts into
the legacy delivery audit declares REQs and original owner references and
opens/reads the browser canvas board described below.

The detailed rules live in `knowledge/execution-policy.md` and the review rubric.
New fixtures, fakes, mocks, stubs, canned/replayed provider results and
feature/integration flags require a specific owner request for their purpose
and scope, including new test-only substitutes. Existing regression tests and
safety controls stay intact. An explicitly requested official local emulator
and development-to-cloud endpoint/adapter selection are valid targets, not
permission to substitute application behavior. A fixture that arranges a real
test environment is different from a fabricated service result; uncertain
authorization stays unresolved.

## Governance obligations and cheapest honest recovery

This inventory addresses [#75](https://github.com/dragoshont/architrave/issues/75).
A product can behave correctly while its acceptance, ownership or permission
remains unresolved. Hold the affected operation, not unrelated authorized work.
Unknown or unrun evidence is not a policy denial, and Code ready is written
implementation, not acceptance. These decisions document the existing controls;
they do not relax policy or introduce a global approval or completion gate.

### Current workflow

| Obligation | Purpose | Protected property | Blocking failure | Cheapest honest recovery | Decision |
| --- | --- | --- | --- | --- | --- |
| Selected lifecycle state and one-time task import | Keep one resumable task authority | Original tasks, corrections and command receipts survive migration | Malformed selected state, unresolved import or competing `tasks.md` edits prevent state-dependent work | Report the exact conflict and reconcile through the lifecycle protocol; preserve originals and receipts. Never fall back to SPEC, delete state or start another tracker. | Keep as is |
| Original owner scope and current corrections | Build the requested outcome rather than an agent's reconstruction | Conditions, exclusions, assets and source identities remain binding | Missing owner sources or superseded criteria leave affected acceptance unsupported | Recover available originals and apply the scoped correction through the coordinator/API. Keep unavailable sources explicit; retain unrelated work and unchanged evidence. | Keep as is |
| Consequential unresolved choices | Avoid guessing a materially different outcome or operation | Only the affected decision needs owner direction | An unresolved choice genuinely changes scope, risk or behavior | Inspect facts and reuse applicable answers first; hold only dependent actions. Do not turn routine design or bookkeeping into an approval stage. | Keep as is |
| Scoped board open/read | Make progress visible without fabricating host observations | Board and agent context refer to the same canonical revision | Canvas is unavailable, denied or unobserved; generated HTML alone is not a shown board | Reuse the parent board for assigned work. Report the exact capability limitation and continue independent authorized work; do not invent display evidence or retroactive timing. | Keep the current non-blocking rule |
| Bounded mutable ownership | Prevent competing writers | Frozen literal paths and actual host attempt state determine ownership | An overlapping attempt is active or unknown, even if a worker says it has finished | Reconcile with its actual host; release only on observed terminal execution or supported reconciliation. Continue non-overlapping work; do not create a replacement writer. | Keep as is |
| Consumed output and candidate identity | Keep evidence attached to the implementation it checked | Selected producer output, attempt, candidate/source/base and check inputs remain distinct | A changed consumed output or missing identity makes dependent readiness/proof unavailable | Select the actual integrated output through the coordinator and refresh only affected evidence. Retain equivalent outputs and unrelated checks; never copy a new identity onto old proof. | Keep as is |
| Focused checks, qualification and independent final review | Accept actual integrated behavior | Failed, stale, conflicting or missing checks cannot become a PASS or review | Required check/review is unavailable or contradicts another comparable result | Report implementation-written separately. Execute only the missing/affected check or review on the actual candidate; use linked reruns to resolve comparable conflicts without erasing prior results. | Keep as is |
| Fixture and test-double authorization | Keep execution evidence honest | No new fixture, fake, mock, stub, canned/replayed substitute or suppressing flag without a specific owner request | Proposed proof uses an unapproved substitute or the real required service is unavailable | Preserve existing regressions and real safety controls. Use available real paths or an explicitly approved official emulator/endpoint; report the missing integration criterion, never fabricated success. | Keep unchanged; only the owner may approve a policy change |
| Owner grant, host permission and default deny | Limit consequential effects to the authorized target and operation | Owner intent does not grant host permission; unconfigured infrastructure/runtime stays plan/read-only | Grant is absent, mismatched or revoked, host denies execution, or required scoped Run policy/checkpoint is missing | Reuse a current matching grant and satisfy actual host/Run requirements. Hold the denied or uncovered effect; a relay, board, review or digest cannot authorize it. | Keep as is |
| Scoped stops, retry limits and uncertain effects | Avoid stopped work and duplicate mutations | Requested stop, acknowledgement and observed termination are different; an unknown effect is not safely retryable | Latest implementation is stopped, retry policy is exhausted, or a mutation reply is uncertain | Observe the actual host/target and reconcile before retry or ownership transfer. A new implementation claim needs separate authorization; continuation does not clear a stop. Continue independent safe work. | Keep as is |

### Explicit legacy delivery checks

These obligations apply only when the legacy operation is selected. References
below and later in this document to completion-hook policy describe retained
explicit checker semantics, not an installed automatic completion barrier.

| Obligation | Purpose | Protected property | Blocking failure | Cheapest honest recovery | Decision |
| --- | --- | --- | --- | --- | --- |
| Original REQ declaration | Bind an explicit delivery claim to its actual repository, session, base and owner | Nonempty original scope cannot be silently replaced | Missing, wrong-session or unfinished declaration prevents the selected delivery check | Prepare the actual authorized legacy scope; amend or withdraw an unfinished declaration using newer distinct owner direction. Do not repair it merely to end an ordinary turn. | Keep as is |
| Verified owner references and delegated relay | Transfer original direction without laundering agent text into authority | Whole owner statements, recipient/call identity, attachments and later corrections stay bound | Unsupported relay, clipped quotation or uncited later owner input invalidates the reference | Use `--relay-check` early; cite all missing original inputs identified by the denial and preserve their conditions. Report an unavailable host link once; ask only for a genuinely new decision. | Keep as is |
| Declared source boundary and digests | Bind proof to relevant implementation, dependencies, documents, config and assets | Explicit scope detects drift, additions/deletions and linked-path escape | Changed bound files or invalid paths stale the selected claim, even when the product still works | Inspect the named drift. Re-seal authorized implementation changes and re-observe affected outcomes; boundary changes require owner-bound amendment with every retained path. Never restore bytes or edit hashes to bypass drift. | Keep as is |
| Owner-bound amendment and explicit removal | Preserve history when acceptance or source scope changes | Older intake remains; removed REQs require exact `--drop`; changed outcomes cannot reuse old proof | A stale contract, omitted removal or reused owner event prevents amendment/acceptance | Use newer distinct applicable owner direction, repeat retained source paths and name exact removals. Keep only unchanged outcomes with unchanged bound evidence; changed outcomes need post-capture proof and renewed aggregate review. | Keep as is |
| Owner-bound withdrawal | Retire mis-scoped delivery without accepting it | Withdrawal retains the report and never accepts requirements or Run completion | Missing/newer-owner reference, invalid quotation or changed withdrawn scope blocks the explicit transition | Use a whole verified owner quotation with `--withdraw`; subsequent work needs an authorized new scope. Do not delete the declaration or withdraw someone else's repository. | Keep as is |
| Pause and exact non-delivery summary | Record a genuine blocked/waiting/handoff outcome without claiming delivery | Reason, owner/source/terminal evidence and first completion summary agree | Missing evidence, stale pause or success-shaped summary fails explicit non-delivery validation | Save actual immutable evidence and use `--pause`'s exact summary; retrieve it read-only with `--completion-summary`. Keep requirements NOT DELIVERED and dependent acceptance open. | Keep as is |
| Paused evidence freshness and explicit resume | Prevent mutable historical evidence from being presented as an unchanged pause | Terminal file identities and source/owner bindings survive resume | A bound pause-evidence file changes before first completion; repeating pause/summary/resume cannot clear it | Use immutable saved copies from the start. After drift, retain history and obtain newer distinct direction for `--amend`, then record a fresh pause and its new summary. Resume only unchanged valid scope; do not edit the report or restore old evidence bytes. | Keep as is |
| Legacy board scope and ordering | Prove the selected scope was observed before implementation/seal | Actual successful host open/read IDs, or honest capability failure, not generation alone | Missing/stale board scope, unobserved canvas or a read after the first recorded edit blocks delivery evidence | Open/read early when supported; record actual failed capability or host-tool absence without claiming displayed success. A late read cannot repair timing: report non-delivery and reconcile the authorized scope, never alter event timestamps. | Keep as is for explicit legacy checks |
| Candidate dispositions and owner-requested substitutes | Review suspicious source without treating lexical matches as permission | Purpose, reachability and effective state are resolved; authorization uses complete bound owner words | Unknown/stale candidate, document mention or clipped/negated quote cannot authorize a fixture | Inspect the real wiring and classify existing/not-substitute/owner-requested honestly. Cite a specific whole owner request when applicable; otherwise hold that acceptance. Do not rename candidates or delete tests to clear the scan. | Keep as is; fixture policy unchanged |
| Outcome kind and fresh linked proof | Distinguish source, integration and visual acceptance | Successful tool/proof digest, fresh same-run provider/target/config and actual rendered coverage match the expectation | Unclassified outcome, missing/failed tool, old proof, fake/readback/flag-off output or wrong provider/target cannot pass | Run the actual affected path after capture and bind its useful result. Keep source success separate from unavailable native/provider/visual qualification; no claim that hashes prove semantics or model selection. | Keep as is |
| Independent review digest | Review the exact report against original intent | Reviewer's actual PASS names the current complete report digest | Missing PASS, wrong digest or changed report/source invalidates aggregate review | Have the independent reviewer inspect the current scope and evidence after relevant changes; retain unaffected evidence but never copy an old PASS to a new report. | Keep as is |
| Scoped requirements completion | Avoid demanding unrelated program completion while preserving structural safety | `--delivery-session` checks selected REQs plus relevant findings/lanes; pause/withdrawal is not delivery | Selected evidence fails, or ambiguous/global findings or conflicting mutable owners remain unresolved | Use the explicit selector for a scoped claim and reconcile the actual relevant blocker. Do not suppress global structural conflicts or call paused/withdrawn work accepted. | Keep as is |
| Completed-scope retirement and follow-up | Allow unrelated read-only follow-up without reviving old acceptance | Actual matching host completion retires hook-only historical checks; new edits do not inherit old scope | Missing completion event or recorded new edits prevents explicit follow-up eligibility | Verify the real event; a supported nonempty read-only follow-up need not rehash mutable historical source. New repository work needs newer owner-bound scope; explicit delivery checks still revalidate evidence. | Keep as is |
| Automatic SPEC/REQ completion barrier | Historically checked turn endings for declared work | Current ordinary turns are not governed by old declarations | No current automatic barrier: `hooks.json` has no pre-tool matcher and retained handlers return `{}` | Leave historical evidence untouched. Diagnose actual host behavior from its loaded configuration/logs, not this retired guard; invoke a legacy check only intentionally. | Keep retired |

### Protected implementation and retained regressions

This is a documentation-only inventory, not a new executed qualification result.
The protected implementation and existing negative/positive regressions remain
unchanged:

- [Lifecycle store](../harness/lifecycle.py) and
  [lifecycle regressions](../scripts/test-lifecycle.py): migration/no SPEC
  fallback, frozen ownership, scoped corrections/stops, uncertain operations,
  consumed-output identity and comparable-check conflict/linked-rerun cases.
- [Registered hooks](../hooks.json), [compatibility handler](../gates/session_guard.py)
  and [session-guard regressions](../scripts/test-session-guard.py):
  `test_retired_completion_command_does_not_consult_declarations`,
  `test_retired_adapter_never_invokes_an_old_checker` and
  `test_plugin_registers_only_supported_narrow_copilot_commands`.
- [Explicit checker](../gates/delivery_check.py) and
  [delivery-check regressions](../scripts/test-delivery-check.py): scoped
  inventory/completion, owner-bound amendment/removal/withdrawal, pause drift,
  early board observations, fresh same-run proof and actual review digest.
  Fixture authorization retains
  `test_fixture_permission_needs_the_owners_verbatim_request`,
  `test_fixture_permission_does_not_drop_owner_conditions_or_negation`,
  `test_official_local_emulator_and_environment_selection_allowed` and
  `test_host_permission_is_not_owner_approval`.
- [Source scanner](../gates/delivery_audit.py) and
  [scanner regressions](../scripts/test-delivery-audit.py): unchanged dependency
  binding, test-directory coverage and document mentions that are not permission.
  [Lifecycle protocol](lifecycle-state.md) and
  [execution policy](../knowledge/execution-policy.md#proportional-ceremony)
  define the current recovery/permission boundaries.

Any later implemented denial-text or policy change needs a focused regression
that exercises its real failure/recovery path and proves the protected property
still holds. A proposed narrowing is not authority to implement it. Do not add
substitutes or rerun unchanged passing checks merely to certify this inventory.

## Declare the original task

From the repository root, using the installed kit's Python entrypoint:

```text
python <kit>/gates/gate_runner.py delivery-audit --prepare --repo <repo> --base <reviewed-commit> --session <host-session-uuid> --reqs <REQ-IDs> --request <original-owner-event-id> --source <source-or-dependency-path> --document <design-or-demo-doc>
```

Repeat `--request`, `--source`, `--document` and `--reference` as needed. A reference is an
original image/design file whose identity must survive the work. File
attachments on the referenced owner events are also bound automatically.
The host event must be an attributable original owner message, not an
agent-originated `user.message`, system notification or continuation reminder.
The owner's typed `content` is bound and must not contain host/relay markup.
The host appends its own notification/reminder blocks to `transformedContent`
of genuine owner input. Those blocks are neither bound nor rejected, but a
`<cross_session_message>` envelope there still marks a message from another
session. File attachments on the original owner message remain bound.
No private message contents are copied into source control.

### Owner direction carried from a coordinator

A delegated session can cite the coordinator's kickoff or follow-up message as
`--request` when the owner's own direction can be traced through the actual
supported Copilot relay. It is verified, not trusted, and only when all of
these hold:

1. The host recorded the event with `source: agent-<sender-session-uuid>` and
   prefixed `transformedContent` with a `<cross_session_message>` header. That
   header must name the same sender and its `source_tool_call_id`.
2. The sender's local `events.jsonl` has exactly one successful
   `create_session` (kickoff prompt) or `send_session_message` call with that
   ID, and its text is byte-identical to the relayed content.
3. The host's result for that call names this session as the recipient
   (`(id: <uuid>)` for `create_session`, `Session ID: <uuid>.` for
   `send_session_message`), matching this session's single `session.start`.
4. The delegation names at least one owner source no later than the call,
   one hop only:
   - a quoted passage (curly or straight double quotes, four or more words)
     of whole sentences of a direct owner message. Paragraph and explicit
     list-item boundaries can also separate statements. A semicolon, colon or
     bare line wrap does not end a statement or permit dropping its condition; or
   - `host:<event uuid>` citing a direct owner message or a confirmed choice.
     A confirmed choice is the host's `human_response.recorded` event with
     actor `human_response` and responseKind `ask_user`, tied to exactly one
     successful `ask_user` call. It counts only in a sender no other session
     coordinates, because the host record does not show whether an agent
     supplied an answer relayed into a coordinated session. Any message source
     outside the direct-owner set (absent, empty, `user`, `human`) makes that
     sender ineligible to relay choices. This includes agent sources that the
     verifier cannot itself trace as relays.
5. Each cited source is still current, read live at check time:
   - a confirmed choice must be the latest answer to that exact question and
     options;
   - every later owner input (a direct message or confirmed choice after the
     earliest cited source) must be cited too. A source pointer or a citation
     in a canonical row, decision or correction does not alone prove how the
     later input affects the relayed direction. One failure lists every
     uncited later input's `host:<event id>` in host order, so a draft
     preflight needs one correction, not one rerun per missing citation;
   - every canonical correction (supersede, cancel, retire, defer, revise,
     reorder or activate) of an entity or decision a cited source originated
     must cite its owner sources too. A canonical decision or correction that
     touches no cited source is unrelated and changes nothing.

   Canonical state is read only from the coordinator's host-recorded working
   directory: the `context.cwd` of the sender's single `session.start`, and
   its Git root's selected `.architrave/state.yaml`. The coordinator's
   `--draft` preflight and the receiving session therefore read the same
   store, never their own working directory or a sibling one. A missing or
   unreadable recorded directory fails the check. A readable directory with
   no selected state is reported as such, and no canonical correction is
   visible then.

The reference binds the relay event, sender call, recipient and owner
references (including their attachments). It keeps three things apart:

- `statements`: verbatim owner language only, in host order. That is each
  cited owner message whole, so its conditions, exclusions and order travel,
  plus only the text the owner selected or typed in a confirmed choice.
- `choices`: the agent's question, every option and the selected answer, as
  provenance and display.
- `binding`: generated notes for the applicable canonical corrections, which
  stay actionable negative or current scope.

Only `statements` count as owner words for quotation consumers such as
withdrawals and `session-audit`. An agent question, an unselected option or a
generated note can never serve as verbatim owner approval or revocation. A
quote is only a locator. Other coordinator text stays sender guidance. Any unresolved source
fails the whole reference, as do a paraphrase, a pasted "the user approved"
claim, an assistant message or tool result, a later or system message, a
duplicate owner, choice or call ID, altered relay text, a forged header, a
different recipient, a missing start record and an unavailable sender log
(for example a cloud or remote coordinator). Coordinators should put non-owner
literals in backticks, not quotes. A withdrawal through a relay must quote
words from those verified sources.

Relay acceptance is opt-in per consumer. Delivery declarations, checks,
amendments, withdrawals, pauses and `session-audit` use it. Protected
approvals such as learning policy changes keep the strict same-session owner
rule. A verified relay carries intent scope only: it never grants, implies or
replaces a host permission. A host approval prompt or denial stays binding.
Staleness is decided by host identity and canonical supersession, never by
wording. When the check cannot prove the transfer, it names the unsupported
link once. The coordinator then cites the owner input it already has and
records scoped corrections where applicable. It brings only a genuinely new
decision to the owner, who is never asked to repeat unchanged scope.

### Protected effects: what is and is not enforced

These checks verify recorded evidence; they enforce nothing at the moment a
tool runs. In the observed Copilot surface:

- Owner authority comes only from a direct owner message, a verified relay,
  or a host-recorded `ask_user` answer (`human_response.recorded`). Host
  permission records (`session.permissions_changed`, allow-all mode, or any
  non-`ask_user` response) are host permission, never owner approval. Owner
  approval never grants host permission, and a host prompt or denial stays
  binding.
- A sealed declaration rechecks its owner references live. A relay goes
  stale when later owner input is not cited.
  Replayed, readback, flag-off or canned results, a different entrypoint,
  provider or target (for example a publication target), mismatched runs, and
  changed requirements are rejected.
- The model is not observed here. Model selection is host-owned, and a
  declaration does not bind or verify which model ran. A model change is
  neither detected nor authorized by these checks.
- Direct unmanaged host tools are not enforced. The pre-tool hook is a
  retired no-op and post-tool use is advisory loop detection only. A tool run
  in another session, in a cloud or remote host, or outside Copilot is
  invisible unless the declaration cites its recorded tool call. Only the
  host's own permission prompts and settings gate an effect as it happens.
  Nothing here claims universal enforcement.

Check transfer early with the read-only command (exit 0 verified, 2 blocked):

```text
python <kit>/gates/gate_runner.py delivery-audit --relay-check --session <coordinator-uuid> --draft <draft-delegation.txt>
python <kit>/gates/gate_runner.py delivery-audit --relay-check --session <child-uuid> --request <relayed-event-id>
```

The coordinator runs the draft form before promising delegated execution. When
it blocks, the coordinator states that one limitation in plain language. It
quotes the owner's words, or it asks the owner only for a genuinely new
decision. It does not ask the owner to repeat an unchanged one. The child's
form reports which owner passages it actually carries. Generic
`deliver-scoped-change` guidance is independent of this check and of
Architrave installation.

New declarations require explicit repository-relative source/dependency paths.
Files and bounded directories are supported; directory contents include
nonignored tracked/untracked files and detect additions/deletions. Missing named
files have a bound absent identity, so their later creation changes the evidence.
Traversal, absolute paths, Git metadata and symlink/junction traversal are
rejected. Include all relevant implementation, dependency, build/lock/config and
contract paths; the checker does not infer a dependency graph. The selected
requirement contract, `architrave.config.json` (including absence), and contract
documents are always bound. The default contract document is README when present.
Do not select credential stores; use redacted effective-config evidence.

The report's `source_paths` is one shared boundary for all selected REQs, not a
per-REQ dependency map. A change anywhere in that boundary conservatively affects
every outcome. Only a newer-owner `--amend --source ...` can change the declared
boundary; repeated sources replace the list, so repeat every retained path.
The history preserves previous source/document scope, and final review must
check additions **and removals** against owner intent. A legacy report without
`source_paths` retains full-repository source/full-ledger-contract freshness;
it is never silently upgraded or narrowed. Unscoped audit scans remain repository-wide.

One session-owned `files/architrave-delivery.json` holds this task's evidence.
It is not a second task ledger: REQs and their statuses stay in the repository
requirements file. The report stores the original requirement/acceptance/
correction scope; changing a status or adding evidence does not change it.
Silently shrinking acceptance invalidates the report. Preserve the old intake
and use `--amend --request <new-owner-event-id>` when a task's scope changes.
An amendment requires a newer distinct original owner instruction and retains the
previous requirement scope/digest. It preserves expectations and observations
only for unchanged requirement/acceptance/correction contracts whose previously
captured shared source/document evidence is unchanged. Changed/new outcomes are
unclassified and need proof invoked after amendment capture (`proof_after`), not
merely after a possibly earlier owner message. `owner_anchors` retains each unchanged REQ's
original event cutoff rather than using the latest event for every outcome.
Adding reference assets also invalidates retained outcomes. Aggregate review
always clears; a retained observation is not renewed delivery acceptance. It does not
judge whether that instruction actually authorizes every proposed scope change;
the independent reviewer must compare them. Dropping REQs additionally requires
`--drop <exact-removed-IDs>`; the command prints dropped/changed scope alongside
the delivery digest. Refresh the board scope when REQs change; unchanged scope
retains its original board-owner timing anchor.
A verified, host-completed declaration is archived when `--prepare`
starts the next task; an unfinished declaration cannot be silently overwritten.

An owner can stop or withdraw a mis-scoped declaration with
`--withdraw --request <new-owner-event-id> --reason <verbatim-owner-quotation>`.
This preserves the old report and records a still-declared `withdrawn` state.
The quotation/reference must resolve; semantic interpretation remains an
owner/reviewer responsibility. This retires the session's declaration, not
someone else's repository requirements. A valid withdrawal permits an honest
task-ending response but never integration/delivery acceptance:
`requirements --done --delivery-session` and canonical Run completion reject it.
Do not delete the declaration to bypass a blocker.

For a multi-repository session declared in repository A but now working in B,
withdrawal does not make B a declared repository. A withdrawn scope still cannot
close from B. The denial names A and prints the exact read-only recovery command:

```text
python <kit>/gates/gate_runner.py delivery-audit --repo <declared-repository-A> --session <host-session-uuid> --check
```

Run it from A, then finish the honest non-delivery response from A if validation
succeeds. The check neither changes the declaration nor accepts requirements;
it is not permission to rebind A to B or repeat withdrawal from B. Any new work
in B needs its own applicable owner-bound scope. The existing validated first
paused-handoff and retired-follow-up exceptions remain distinct, not a general
withdrawn-scope exception.

For a genuine blocker, wait or bounded handoff that is **not delivery**, use:

```text
python <kit>/gates/gate_runner.py delivery-audit --pause blocked --repo <repo> --session <host-session-uuid> --reason "<one-line explanation>" --evidence <actual-local-file>
```

`--pause` accepts `blocked`, `waiting` or `handoff`; repeat `--evidence` as needed.
It preserves requirements and prior evidence, records `state: paused` and a
`terminal` object with reason, file identities, current source digest and timestamp,
and clears aggregate review. It grants no permissions and accepts no requirements.
Its exact printed summary is the only `task_complete` summary allowed for this
state. The hook checks source/owner/reference/evidence identities and summary
agreement, not the semantic truth of an arbitrary reason. Extra success claims,
missing summaries or stale evidence fail closed. Automated continuation does not
resume the declaration or create new owner authority. `--check` and
`requirements --done --delivery-session` still reject paused delivery.

Pause evidence binds each file's SHA256 when it is recorded. Use an immutable saved
copy under the session's `files/` directory, never a live kit or repository file that
later work may change. If any bound evidence file changes before the first host completion,
the exact summary is denied (`non-delivery inspection blocked: evidence identity changed: <path>`).
The denial and read-only `--check` identify the changed file and print the newer-owner
amendment and fresh-pause commands, including the saved-copy location; inspection
does not update the report or rebind evidence.
`--completion-summary`,
`--resume` and a second `--pause` cannot clear it, because `--pause` accepts only active
work and `--resume` needs the identities unchanged. The supported recovery is a newer
distinct owner message that addresses the paused scope, then `--amend --request <that
owner event id>`, a fresh `--pause` with a saved evidence copy, and the newly printed
summary. Replace the printed event-ID placeholder only with that actual newer owner
event, and the evidence placeholder with the new immutable saved copy. Do not edit
the managed report, restore old bytes or withdraw from another repository.

`--resume` explicitly resumes an unchanged paused scope as `prepared`, preserving
the terminal history. It is not new authorization or acceptance. Changed scope
requires newer-owner `--amend` (or a new `--prepare` when the prior terminal
identity remains valid); source drift while paused fails closed rather than
silently resuming. `--seal` cannot resume paused/withdrawn work.

Retrieve the currently eligible completion summary without re-pausing,
resuming or editing the report:

```text
python <kit>/gates/gate_runner.py delivery-audit --completion-summary --repo <declared-repository> --session <host-session-uuid>
```

Before the first host completion, the command validates the existing pause and
prints its exact non-delivery summary. Use its complete output as the
`task_complete` summary once. A coordinator's
host cwd can differ from the explicitly declared repository: for this exact
non-delivery termination only, the hook validates the declared repository and
its source/owner/evidence bindings rather than comparing it to the caller cwd.
Active declarations, wrong-session records, stale pauses and success summaries
remain blocked; explicit delivery checks still require the matching repository
and never accept a pause. Do not retry an unchanged denial, delete the report,
or resume stopped work in response to an automated completion reminder.

After an actual host completion event with that exact non-delivery summary,
ordinary nonempty read-only follow-up summaries are permitted. No magic
prefix is required. This closes the later turn, not the prior requirements:
the paused scope remains NOT DELIVERED.
Unrelated follow-ups may optionally use the legacy label
`Unrelated follow-up (prior scope remains NOT DELIVERED): `, and
`--completion-summary` returns a summary with that label, not
the consumed one-time termination summary. For a reviewed delivered scope
with actual host completion, it instead returns the eligible
`Read-only follow-up (no new delivery acceptance): ` summary.
These legacy labels remain available for compatibility, but are optional after
retirement. Both command outputs are checked against the completion-hook policy,
including recorded edits in the command's current and declared repositories.
The command does not print an admissible summary when those checks fail.
This hook-only retirement checks recorded edits in both the current and declared
repositories and rejects new repository edits. Follow-up summary text is not
delivery acceptance and cannot change the prior requirement status.
It does not revalidate mutable historical source merely to end an unrelated
turn, grant permissions for that turn, or resume the paused work. New repository
work requires a newer original owner event and `--prepare`; the prior report is
archived unchanged, not accepted or silently overwritten. No matching host event
means no retirement. Retirement still validates the immutable declaration's
repository, nonempty requirement/owner scope and terminal evidence identities;
it does not rehash mutable historical files. As with delivered read-only follow-ups, shell mutations and
the meaning of arbitrary prose cannot be inferred by this hook.

Previously reviewed delivered scopes likewise permit ordinary nonempty
follow-up summaries after a real host completion, even if the caller repository
changes. Retirement is checked before
caller-repository equality; active delivery and explicit delivery checks still
require that equality. Recorded post-completion edits in either repository
require a new owner-bound scope.

Set each `expected` entry to its actual outcome kind before implementation:

- `source`: a source/tooling behavior proved by the named check, not an installed
  service claim.
- `integration`: explicitly identify the requested entrypoint, provider and
  target. Local emulator and deployed cloud are distinct targets.
- `visual`: intended consumer/width, reference fidelity and component/content
  coverage; prose correctness remains separately reviewed.

The default is `unclassified`, which cannot pass. Record the successful browser
open/read tool-call IDs in `board`. Generation alone does not establish a shown
canvas. A host without the required local log/canvas capability must report that
limitation; it cannot invent a displayed panel. An unavailable board is explicit:
`unavailable: true`, `displayed: false`, a reason and a real failed canvas
`tool_error_call_id`. If the host exposes no canvas tool to call, use
`basis: host-tool-absent` and a precise `capability_observation` instead. That
absence is reviewer-judged through the report digest, not a machine-verified
capability claim. It does not satisfy any requested rendered/visual outcome.
Local event-log evidence is still required for this verifier.

The board read must follow the owner scope and precede the first recorded
repository edit (other than the REQ ledger), and in all cases precede sealing.
The timing check recognizes explicit file-edit tool events; arbitrary shell
mutations and undisclosed work are not inferred.

## Capture, inspect and review

```text
python <kit>/gates/gate_runner.py delivery-audit --seal --repo <repo> --session <host-session-uuid>
```

Preparation captures the intake source identity. After implementation changes,
seal the final source before invoking the fresh checks/provider observations
that will support delivery. Sealing freezes the current source inventory; it
does not declare completion.
The original resolved base commit and declared source-file hashes bind
the evidence, including unchanged dependencies. Unrelated shared-checkout work
does not invalidate a scoped declaration. Requirement status/evidence is
excluded from the source fingerprint; the selected semantic contract is bound
separately. Contract documents, references and effective configuration artifacts
have their own identities. Ignored runtime/credential stores are not scanned;
bind an explicitly selected redacted effective-config observation for integration
acceptance instead of exposing credentials.

Within explicit scope the scanner inspects all declared source/dependency files,
including unchanged files. Without explicit scope it inventories whole changed
files and nonignored untracked source,
including effective dotenv/INI settings, launchers and tests. `--all` deliberately
selects full-repository scanning for unscoped/legacy audits; it never broadens
an explicit source boundary. No selected directory is silently exempted as "test only".
Source candidates have stable digest-based IDs, fixed categories and locations,
not potentially sensitive matched values.

For each candidate, add a disposition in the same report: `purpose`,
`reachability`, `effective_state`, `reason`, and one of `existing`,
`not-substitute` or `owner-requested`. The latter also names a bound
`owner_event_id` and an `owner_quote`: complete sentences that appear verbatim
in that reference's owner words. For a relay, only its verified owner
statements count, never coordinator text, an agent question, an unselected
option or a generated canonical note. An unrelated owner message, a clipped
clause ("use the fake provider" from "Never use the fake provider.") or a bare
event ID does not permit a fixture or substitute. A source/doc word match is
only a review lead; it cannot prove permission or actual runtime wiring. Unknown, changed or undisposed candidates
block acceptance. Do not clear them by changing names or deleting tests.

Each requirement needs an `observations` entry with its kind, `outcome: passed`,
bounded `meaning`, a successful host `tool_call_id` and a `proof` file
identity (`path`, `sha256`). Integration observations additionally bind:

- matching expected entrypoint, provider and target;
- `enabled` and `provider_invoked` true;
- `result_mode: fresh`;
- the same nonempty `run_id`, `provider_run_id` and `result_run_id`;
- a selected effective-configuration file identity.

The cited successful tool result must contain that proof digest, and
come from this session or a child actually created in its host log. This is
artifact/observation linkage, not proof that arbitrary output is semantically
true; the reviewer must inspect what the tool did and what the result entails.

Visual observations require an actual consumer/positive width, rendered output,
reference comparison and coverage inspection. Source/XML validity and image
counts cannot fill those fields honestly.

The checks validate relationships and identities, not arbitrary provider
semantics. An independent reviewer must inspect the original owner messages,
references, actual tool/source/config/adapter observations and useful result.
Put the reviewer's session ID and the report digest in `review`; that reviewer's
actual PASS report must contain `Delivery digest: <sha256>` on its own line.
The digest covers every report field except `review`. Changed observations,
requirements or source require renewed review, not copying a prior PASS.
Sealing changed source, including the first seal after intake, clears old observations and records a `proof_after`
cutoff: copying a proof produced before that capture cannot accept the new
source. Re-observe the outcomes after capture. This deliberately favors a fresh
run over guessing which prior integration result covered changed implementation.
For legacy declarations without an intake snapshot, the first seal establishes
that binding and also clears earlier observations. A later unchanged seal does
not manufacture a new proof identity or renew stale observations.

## Completion

```text
python <kit>/gates/gate_runner.py delivery-audit --check --repo <repo> --session <host-session-uuid>
python <kit>/gates/gate_runner.py requirements --done --repo <repo> --delivery-session <host-session-uuid>
```

With explicit `--delivery-session`, the requirements gate checks the selected
REQs, their linked decisions/evidence, relevant findings and lanes rather than
requiring unrelated program work to finish. Ambiguous/global findings and
unscoped lanes remain conservative blockers; repository-wide structural checks
(including malformed ledgers and conflicting mutable owners) still apply.
Without that explicit selector, `requirements --done` retains program-wide
meaning, while checking the current host declaration when present. Historical
ledgers without declarations retain their old validation scope; this is not
retroactive certification of prior accepted work.

The retained explicit checker has `task_complete` validation semantics for
declared work. The current plugin registers no completion hook, and its
compatibility pre-tool handler returns `{}`. A missing/stale/failed declared
check fails the selected legacy validation, not an ordinary turn ending.
Report genuine blockers without calling incomplete work accepted.

After verified host completion, the hook permits an ordinary nonempty read-only
follow-up summary with no recorded repository edits after the original
completion. Legacy follow-up labels remain valid but are not required.
It does not demand
repair of historical evidence merely because another writer changed the checkout.
This hook-only retirement is not delivery revalidation: explicit `--check` and
`requirements --done --delivery-session` still check current evidence. New work
needs a newer owner-bound declaration. Source-neutral undeclared
work cannot be classified reliably by this mechanism; default-session guidance
still owns that intake decision. Recorded edit detection is limited to explicit
edit/create/apply_patch events, not arbitrary shell mutations. Patch move
destinations count, and relative patch targets fail closed because tool events
do not record the originating cwd. Summary wording
is neither a sandbox nor proof of inactivity or delivery.
Subdirectory hook working directories resolve
to the actual Git root rather than falsely becoming another repository. A
confirmed non-Git hook cwd can still close a retired or first paused scope
against its declared repository; active declarations still require that repository.

## Repeatable Copilot plugin and native refresh

This is the documented manual option for
[#56](https://github.com/dragoshont/architrave/issues/56), not a new installer or
permission grant. Execute only an owner-approved target/source and operation;
finish or safely hand back active work first. Never restart another session,
Root or Freeform to complete this recipe. Commands below use a POSIX shell and
Python 3.12+ (`python` may be `python3`); native Windows needs its own supported
shell/readbacks, not a WSL qualification claim.

### 1. Freeze source, settings and rollback before changing anything

Set `GIT_SOURCE` to the verified checkout, `TAG` to the approved published tag,
`ASSET` to its exact TAR asset name, and `ARCHIVE`/`EXTRACT`/`RECEIPTS` to new
private durable paths. Do not select `latest` or overwrite an earlier package.
Record the intended commit/tree from Git and the release metadata:

```text
git -C "$GIT_SOURCE" rev-parse "$TAG^{commit}" "$TAG^{tree}"
gh release view "$TAG" --repo dragoshont/architrave --json tagName,targetCommitish,assets
gh release download "$TAG" --repo dragoshont/architrave --pattern "$ASSET" --output "$ARCHIVE"
copilot plugin list --json
copilot plugin marketplace list --json
```

The resolved tag must match the approved release commit/tree; compare the asset
hash below with its published or owner-approved digest. Missing assets or identity
disagreement hold that refresh, not independent work.

Save these outputs privately. Record the actual previous Architrave ID/path,
enabled state and marketplace registrations, plus the host's current permission,
trust and hook-enablement settings. Retain the exact old package, native
`extension.mjs`, `installation.json` and referenced runtime directory. Hash the
relevant settings files privately where the host exposes them; do not dump
credentials. The only intended registry delta is the specifically approved
Architrave switch: unrelated registrations, enabled/disabled states, permissions,
hook settings and adopted repository config must remain unchanged.

A local candidate with no approved published tag is a **different source mode**:
retain its exact commit/tree, Git archive and inventory rather than invent a tag
or reinstall a retired beta. It does not satisfy tagged-release execution proof.
No release or publication is authorized by this recipe.

### Local serving projection

For a committed local candidate on POSIX, use this alternative to the full-kit
copy in steps 2–3. Run from the source checkout. `PACKAGE` must be a new
directory under a private parent. The abbreviated registration commands below
are **only for a fresh isolated host home**. First confirm both manager lists
are empty. If either is nonempty or unknown, do not run this sequence.
Packaging reads **HEAD**, not worktree edits. Run the full validator in source,
not in the plugin (the repository's own config and developer commands target
the full checkout).

```text
python scripts/check_manifests.py --package "$PACKAGE"
copilot plugin marketplace add "$PACKAGE/marketplace"
copilot plugin install "$NEW_ID"
copilot plugin list --json
copilot plugin marketplace list --json
python scripts/check_manifests.py --verify-serving "$PACKAGE" --installed "$INSTALLED"
```

Use the printed `id` for `NEW_ID`. Match enabled ID, version and registered local
marketplace root; take `INSTALLED` from the manager's actual absolute plugin
path. Never substitute the predicted path for a missing manager observation.
Only register after a successful build. The generated outer catalog points to
`./architrave`; the unchanged source catalog's `.` is **not** the distribution.
Do not move or edit a registered root. In an isolated trial there is no `OLD_ID`;
when authorized, disable only `NEW_ID` and verify the disabled state. For any
existing installation use step 1 and the authorized switch and rollback in
steps 3–5, substituting this generated marketplace and `NEW_ID` for the copy
and catalog creation. Preserve the prior enabled/disabled preference and
`OLD_ID`; use `--verify-serving` rather than full-source equality for this kit.

`source.tar` is the full Git archive. `inventory.json` binds its SHA-256,
commit/tree, seven version fields, outer catalog digest and separate sorted
source and serving inventories (path, POSIX mode, length and SHA-256).
Verification recomputes from Git and rejects extra files, links and drift.
Use `python -B` and `PYTHONDONTWRITEBYTECODE=1` for installed checks. Run
`scripts/test-delivery-check.py`, `scripts/test-session-guard.py` and
`scripts/test-delivery-audit.py` from the reported root. The installer,
native bridge, ribbon, skills including CTO and explicit Run support stay
intact. This proves neither registration nor loaded instructions by itself.

**2026-12-31 baseline** (`3679afa`): 335 files / 8,185,080 bytes versus
180 / 3,444,174 projected (57.9% fewer bytes). Only root `assets/`,
`benchmarks/` and `scripts/` except the three regressions are omitted.
These are uncompressed file bytes, not a budget or prompt measurement.
The normalized Startup section accounts for 1,270 characters / 130 words of
source overlap with the hook; the manifest marker adds one word. A skill
reference or truncated event cannot establish duplicate loaded context.

### 2. Compare the complete archive with Git and the actual kit path

List the archive first, then extract only into the new private directory using
the standard safe extraction filter:

```text
python -m tarfile --list "$ARCHIVE"
python -m tarfile --filter data --extract "$ARCHIVE" "$EXTRACT"
```

Set `PREFIX` to the archive's single enclosing directory, or the empty string
for an unprefixed archive; set `INSTALLED` initially to that extracted kit root.
The read-only comparison below verifies every tracked release file, rejecting
missing/extra archive files, links and byte/mode differences. It prints a complete
per-file SHA-256 inventory, archive hash, source commit/tree and all seven version
fields. Run it again with `INSTALLED` set to the **actual path returned by the
plugin manager** after the authorized switch, not a guessed `_direct` directory.
Keep both JSON readbacks under `RECEIPTS`. Git/archives must contain only regular
release files for this recipe; a mismatch is a scoped hold, not permission to
rewrite source, hashes or filesystem permissions.

```bash
python - "$GIT_SOURCE" "$TAG" "$ARCHIVE" "$PREFIX" "$INSTALLED" <<'PY'
import hashlib, json, os, stat, subprocess, sys, tarfile
from pathlib import Path, PurePosixPath
source, ref, archive, prefix, installed = sys.argv[1:]
def git(*args):
    return subprocess.check_output(["git", "-C", source, *args])
def sha(raw):
    return hashlib.sha256(raw).hexdigest()
expected = {}
for entry in git("ls-tree", "-rz", "--full-tree", ref).split(b"\0"):
    if not entry:
        continue
    metadata, name = entry.split(b"\t", 1)
    mode, kind, oid = metadata.decode().split()
    assert kind == "blob" and mode in {"100644", "100755"}, entry
    expected[os.fsdecode(name)] = (int(mode, 8) & 0o777, oid)
rows, versions = [], {}
with tarfile.open(archive, "r:*") as bundle:
    files = {}
    for member in bundle.getmembers():
        path = PurePosixPath(member.name)
        assert not path.is_absolute() and ".." not in path.parts, member.name
        if member.isdir():
            continue
        assert member.isfile(), member.name
        name = path.relative_to(prefix).as_posix() if prefix else path.as_posix()
        assert name not in files, name
        files[name] = member
    assert set(files) == set(expected), "archive/release file sets differ"
    for name in sorted(expected):
        mode, oid = expected[name]
        raw = git("cat-file", "blob", oid)
        assert bundle.extractfile(files[name]).read() == raw, name
        assert files[name].mode & 0o777 == mode, name
        path = Path(installed) / name
        assert not any(p.is_symlink() for p in (path, *path.parents)), name
        assert path.is_file() and path.read_bytes() == raw, name
        assert os.name != "nt", "record native Windows mode limitations separately"
        assert stat.S_IMODE(path.stat().st_mode) == mode, name
        rows.append(dict(path=name, sha256=sha(raw), bytes=len(raw), mode=mode))
    for name, keys in (
        ("plugin.json", ("version",)), (".claude-plugin/plugin.json", ("version",)),
        (".codex-plugin/plugin.json", ("version",)),
        (".github/plugin/marketplace.json", ("metadata", "version")),
        (".github/plugin/marketplace.json", ("plugins", 0, "version")),
        (".claude-plugin/marketplace.json", ("metadata", "version")),
        (".claude-plugin/marketplace.json", ("plugins", 0, "version"))):
        value = json.loads(git("show", ref + ":" + name))
        for key in keys:
            value = value[key]
        versions[name + ":" + ".".join(map(str, keys))] = value
assert len(set(versions.values())) == 1, versions
print(json.dumps(dict(commit=git("rev-parse", ref + "^{commit}").decode().strip(),
    tree=git("rev-parse", ref + "^{tree}").decode().strip(),
    archive_sha256=sha(Path(archive).read_bytes()), matched_files=len(rows),
    versions=versions, files=rows), indent=2))
PY
```

Extra manager/cache files are not release files: inspect them separately rather
than deleting them or allowing them to replace a release path. The comparison
does not execute archive code or prove an actual loaded session.

### 3. Switch only the authorized plugin registration

Prefer a new immutable local marketplace root over overwriting a live directory.
Copy the verified kit into a new root, preserving its files and modes:

```text
mkdir "$MARKETPLACE"
mkdir -p "$MARKETPLACE/.github/plugin"
cp -pR "$INSTALLED" "$MARKETPLACE/architrave"
```

Create only `MARKETPLACE/.github/plugin/marketplace.json` outside that kit, using a unique
`architrave-release-<tag>-<commit12>` name and the verified version:

```json
{"name":"<unique-marketplace-name>","owner":{"name":"dragoshont"},
 "metadata":{"version":"<verified-version>"},
 "plugins":[{"name":"architrave","version":"<verified-version>","source":"./architrave"}]}
```

Set `NEW_ID=architrave@<unique-marketplace-name>` and `OLD_ID` to the actual
previous enabled registration. With explicit switch authorization:

```text
copilot plugin marketplace add "$MARKETPLACE"
copilot plugin disable "$OLD_ID"
copilot plugin install "$NEW_ID"
copilot plugin list --json
copilot plugin marketplace list --json
```

If Architrave was disabled, preserve that choice: do not leave the new install
enabled without authority. Retain all old registrations/roots for active sessions
and rollback; do not uninstall unrelated plugins, rewrite registry JSON or clear
the cache. A local marketplace is live source, not a copied installation;
`plugin update` can be a no-op for it. No unsupported `--force` flag is required.
Repeat the every-file comparison against the path actually reported, then compare
the recorded settings/registrations, allowing only the approved target delta.

### 4. Refresh and read back the separate native host

Run exactly one applicable existing installer **from the verified kit**:

```text
python "$INSTALLED/tools/install_update.py" native-host-install
```

That is a user-scope native installation. If the grant is only for the current
existing session directory, use the narrower alternative instead, not both:

```text
python "$INSTALLED/tools/install_update.py" native-host-stage "/absolute/session-state/<actual-own-session-uuid>"
```

Save its JSON stdout as `NATIVE_RECEIPT`. It names the real extension/root,
version, wrapper/Python SHA-256 and every pinned runtime file. Check them against
the full kit, not just a version label:

```bash
python - "$NATIVE_RECEIPT" "$INSTALLED" <<'PY'
import hashlib, json, sys
from pathlib import Path
m = json.loads(Path(sys.argv[1]).read_text())
kit, active, root = Path(sys.argv[2]), Path(m["extension"]), Path(m["root"])
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
assert sha(active / "extension.mjs") == m["extensionSha256"]
assert sha(kit / "extensions/architrave-native/bridge.mjs") == m["extensionSha256"]
assert sha(Path(m["python"])) == m["pythonSha256"]
actual = json.loads((active / "installation.json").read_text())
assert all(actual[key] == m[key] for key in
           ("version", "root", "python", "pythonSha256", "extensionSha256", "files"))
assert m["version"] == json.loads((kit / "plugin.json").read_text())["version"]
for name, digest in m["files"].items():
    path = Path(name)
    assert sha(path) == digest == sha(kit / path.relative_to(root)), name
print(json.dumps(dict(version=m["version"], extensionSha256=m["extensionSha256"],
    pythonSha256=m["pythonSha256"], matched_pins=len(m["files"]), root=str(root)), indent=2))
PY
```

Use the supported host extension reload only for the authorized session; in
the Copilot app these are `extensions_reload`, then `extensions_manage` inspect
for the exact native extension. Retain actual PID/path/ready/import/bootstrap
observations and reconcile them with the same wrapper/manifest hashes.
Staged files, `ready`, builtin agent listing and direct `session.rpc.tasks.list`
are different observations. Never create an empty Run, launch a model or bypass
a denied capability merely to manufacture that proof.

### 5. Run installed checks, then give an honest restart/rollback result

Run the three required installed suites once for this changed candidate,
retaining individual exit codes/output; stop and report a failure rather than
looping or substituting source-checkout success:

```text
python -B "$INSTALLED/scripts/test-delivery-check.py"
python -B "$INSTALLED/scripts/test-session-guard.py"
python -B "$INSTALLED/scripts/test-delivery-audit.py"
```

Recheck release/native hashes afterwards and verify permissions, registrations
and hook enablement are unchanged except for the approved switch. Report
**source/tag/archive/install identity**, **native staged/executing identity**,
**future default**, **installed checks**, and **actual loaded agent/skill/hook**
separately. A fresh supported session must report its actual loaded paths/content;
native reload does not replace retained skill text. An old `1.2.2` version or
generic `hook.end` is not exact loaded-build proof. In-place refresh remains
separate #65 qualification, not an assumption.

Tell the owner: **restart the Copilot app only after active work is safely
settled, settings/readbacks and required checks pass, and the scoped restart is
authorized**. This recipe never restarts it automatically. After the owner
reopens, retain fresh loaded-context evidence; until then say installed/future
default changed, existing sessions may still use the old source.

Rollback is a separate authorized operation: disable only `NEW_ID`, re-enable
the retained `OLD_ID` if previously enabled, and verify all other records/settings.
For native rollback, use the retained verified old kit with the same applicable
installer scope, reload only the authorized host, and read it back again. Reconcile
live owners, external effects and actual ledger/reader compatibility first;
restoring files cannot undo an effect. Never prune/reseal state or reinstall a
retired beta simply to make a reader accept it.

**Retained local example, not tagged-release or whole-session acceptance:**
accepted commit `8b000e626434a334ccd4c713df50a8b551c0a7f3`, tree
`b48b4b7950c06cffdfa0c67a924f44ccd077195e`, version `1.2.2`, recorded 350
byte/mode matches and seven version fields; archive SHA-256
`1aa336275587d2e52573feab38f3cdde08a2f7bce32845bddb358069b3235016`,
inventory SHA-256 `7f00e78562a6f6c2d5c76a73cdce3944b3cf630ad77e3ccffaa98ea8a9ad0f6a`.
Its separately authorized 2026-12-28 native stage/reload recorded wrapper
`5f3f4508c8a61079f7c76a84747c1bfbdeae0faf4a70e878ff3de105af1d8efe`
and all 26 pins; future 8b registration was separately enabled with the prior
registration retained. Those operations are not instructions to replay them.
The later loaded readback still retained Feb-source skill context, lacked exact
hook-source identity and did not establish direct SDK listing. Original #61
feature selection and real multi-wave delivery remain separate, not gates on
writing or adopting this manual recipe.

## Limits

This is not a security sandbox or an assurance that every agent will declare
every non-trivial task. Host hooks can be unavailable/disabled, and documented
host timeouts can fail open. Startup instructions plus an explicitly selected source-bound
delivery check reduce ordinary mistakes within the supported declared
workflow; they cannot prevent deliberate forging of writable local logs,
reports or provider observations. Unsupported hosts must disclose which checks
were not run.

A clean lexical scan is never proof of a real integration. Same-category
document references are not semantic entailment; source control identity is
not external-provider authenticity. No universal model-performance improvement
is claimed. Tests must cover false acceptance and false blocking, including
authorized emulator/environment selection, not just suspicious-word counts.
