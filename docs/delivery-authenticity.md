# Delivery authenticity

Ordinary work uses canonical lifecycle state: `.architrave/state.yaml`, kept
through `python harness/architrave_cli.py state` (see
[lifecycle-state.md](lifecycle-state.md)). Without selected state, an existing
`tasks.md` is a one-time migration input, not a competing authority. The
SPEC/REQ completion barrier is retired. Startup guidance and advisory loop
detection remain; retained pre-tool-use handlers leave old declarations
untouched and return `{}`. Everything below the next section is a **legacy
explicit opt-in** check for a session that chooses to declare REQ delivery. It
is not a prerequisite for closing an ordinary turn.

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

Pause evidence binds each file's SHA256 when it is recorded, so pass an immutable saved
copy (for example under the session's `files/`), never a live kit or repository file that
later work may change. If any bound evidence file changes before the first host completion,
the exact summary is denied (`non-delivery inspection blocked: evidence identity changed`).
`--completion-summary`,
`--resume` and a second `--pause` cannot clear it, because `--pause` accepts only active
work and `--resume` needs the identities unchanged. The supported recovery is a newer
distinct owner message that addresses the paused scope, then `--amend --request <that
owner event id>`, a fresh `--pause` with a saved evidence copy, and the newly printed
summary. Do not edit the managed report, restore old bytes or withdraw from another
repository.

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

The plugin's narrow completion hook checks `task_complete` for declared work.
It does not run full builds after every edit, block unrelated tools, answer
permission prompts or repeatedly force agentStop continuation. A missing/stale/
failed declared check denies that completion request. Report genuine blockers
without calling incomplete work accepted. Read-only/undeclared sessions are
untouched.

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

## Limits

This is not a security sandbox or an assurance that every agent will declare
every non-trivial task. Host hooks can be unavailable/disabled, and documented
host timeouts can fail open. Startup instructions plus the source-bound
completion check reduce ordinary mistakes within the supported declared
workflow; they cannot prevent deliberate forging of writable local logs,
reports or provider observations. Unsupported hosts must disclose which checks
were not run.

A clean lexical scan is never proof of a real integration. Same-category
document references are not semantic entailment; source control identity is
not external-provider authenticity. No universal model-performance improvement
is claimed. Tests must cover false acceptance and false blocking, including
authorized emulator/environment selection, not just suspicious-word counts.
