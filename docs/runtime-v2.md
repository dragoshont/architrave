# Runtime v2

Architrave Runtime v2 turns a goal into a durable Outcome, Acceptance Matrix,
TaskGraph, typed EventLog, policy, checkpoints, bounded WorkPackets, and gates.
The complete behavioral contract lives in
[`knowledge/runtime-v2.md`](../knowledge/runtime-v2.md).

## Canonical state

- `.architrave/runs/<id>/run.json` is authoritative.
- `events.jsonl` is append-only and HMAC-authenticated with the local ignored
  `.architrave/runtime.key`.
- `recovery.json` is the single rolling last-known-good snapshot.
- Status, phase, handoff, and audit views are rendered on demand.
- `harness/architrave_runtime.py` is the only state transition API.
- v1 `summary.json` remains readable and migratable.

## Requirements binding

Set `requirements` in `architrave.config.json` to your repository requirements
file. New tasks and WorkPackets must name `reqs`; unknown, Code ready, accepted, superseded
or withdrawn REQs cannot start. For example (one line):

```text
python3 harness/architrave_cli.py runtime --repo REPO task-add RUN --id TASK --title TITLE --objective OBJECTIVE --criteria CRITERION --req REQ-1 --owner lane-a
```

Repeat `--req` for multiple REQs. Owner defaults to `RUN:TASK`; match the file's
owner when set. Claims are recorded in task events (`requirementsClaimed` /
`requirementsReleased`) and shown by status as `requirementsBindings`. A lock in the
git common directory prevents different owners from claiming the same REQ across
Runs in this checkout and in every worktree of the same clone; a conflict names
the holding checkout. Separate clones do not share claims.
Claims release on task completion, cancellation or handoff, not candidate return.
Use `task-handoff RUN TASK` or `task-cancel RUN TASK` with the same CLI prefix;
stop and observe a running worker first. Native cancellation also releases claims.

Native dispatch takes `reqs: ["REQ-1"]`; batch takes
`reqs: {"task-a": ["REQ-1"], "task-b": ["REQ-2"]}` alongside `task_ids`.
Python checks canonical bindings; prompts begin with current acceptance text and
all corrections. Existing admission and child caps remain enforced.

Final completion rereads the file: every bound REQ must be `Code ready`
(historical `accepted` remains readable), even for cancelled/deferred tasks.
Code readiness itself does not demand an individual review. The final combined
review and evidence checks still apply at closure. Without a
`requirements` key, `SPEC.md` is used when it contains a `| ID | ... | Status |`
table; a prose `SPEC.md` is ignored and binding is off.

Errors: `REQUIREMENTS_INVALID`, `REQ_BINDING_REQUIRED`, `REQ_BINDING_INVALID`,
`REQ_UNKNOWN`, `REQ_NOT_ACTIVE`, `REQ_BINDING_MISMATCH`, `REQ_CLAIM_CONFLICT`,
`REQ_OWNER_INVALID`, `REQ_OWNER_RUNNING`, `REQ_NOT_ACCEPTED`, `REQ_SOURCE_MISSING`
(bound tasks exist but the requirements file is gone).

## Common flow

```bash
python3 harness/architrave_runtime.py run \
  --goal "Ship and verify the release" \
  --outcome "The intended release is healthy on the scoped target" \
  --autonomy approved-program \
  --allow repository:edit,build,test \
  --allow sandbox:app:deploy,rollback \
  --criterion 'DEPLOY-001|Live version and digest match|deployment|R3|reality'

python3 harness/architrave_runtime.py task-add <run-id> \
  --id build --title Build --objective "Build the release" \
  --criteria DEPLOY-001 --risk R2

python3 harness/architrave_runtime.py status <run-id>
python3 harness/architrave_runtime.py resume <run-id>
python3 harness/architrave_runtime.py verify <run-id>
```

An `approved-program` Run crosses internal phase/task boundaries automatically.
It still stops for policy denial, failure, exhausted retry, unavailable worker or
resource, cancellation, and typed external checkpoints.

If you omit `--autonomy`, `--allow`, or `--confirmation-required`, the Run takes
that field from the repository config, as the API does. An explicit flag
replaces only its own field. `migrate-v1` is the exception: it always creates
an `advisory-only` Run, and it takes only the mutation allow and confirmation
lists from config.

`status` also reports `execution`, `holds`, and one `nextAction`.

When this legacy Run is explicitly selected, `execution.runnableActions` exposes
independent ready dispatch alongside scoped candidate qualification/integration.
Finished candidates report classification separately from task status. Unrun
target identity is `unknown_prerequisite`, not observed unavailability; its
`inspect-prerequisite` action grants nothing and leaves the protected action held.
Use existing task-bound target verification under actual host grants. The native
status pipe carries the same projection; it does not launch sessions while a
coordinator is busy. Lifecycle-selected projects use `state context` instead.
Native external reports can name `status: unknown` and a bounded `preflight`;
these appear as `preflightRoutes`, not `heldRoutes`. Observed unavailable/denied
reports require the exact `requirement`, `owner` and `release_condition`, beside
evidence and decision. Legacy incomplete reports retain an authority hold, never
manufactured blocker metadata. New observed failures reclassify a retained unknown
route without duplicate assignment; reports alone never clear a denied permission.

- `execution` shows lease records. Host execution is always `UNKNOWN`. READY
  tasks that `task-start` would refuse now are listed with its refusal code,
  checked in its order, including `STALE_REPOSITORY` and feasibility-lane
  codes. Admissible tasks beyond `workers.maxParallel`, or that overlap a
  selected task, are listed under `sequenced`. They are not refused. The mirror
  and the `task-start` transaction call one ordered admission predicate
  (`RunStore._admission_checks`), so they cannot disagree on order or codes. The
  mirror is lock-free and reads a snapshot, so a concurrent writer can still
  change the answer before `task-start` runs it again under the Run lock. It
  cannot run the trusted target executor, so tasks with launch/test/install
  operations are reported as `TARGET_IDENTITY_REQUIRED`.
  `PUSHBACK_NOT_KEPT` and `LANE_DEFERRED` are not reachable for a READY task
  through the CLI: DEFER/CUT verdicts and inactive lanes leave the task DEFERRED
  or SKIPPED. CLI parity tests exercise `RETRY_EXHAUSTED`, `RETRY_BACKOFF`
  and `FEASIBILITY_STOP`, including a feasibility lane with no usable
  remaining budget.
- A retry refusal (`RETRY_REASON_REQUIRED` or `RETRY_BACKOFF`) also carries
  `attempts`, `maxAttempts` and `retryNotBefore` (null when no backoff applies).
  `RETRY_REASON_REQUIRED` adds `thenRefusal`: the refusal a new retry hypothesis
  would meet next, for example `RETRY_BACKOFF` or `RETRY_EXHAUSTED`, or null when
  it would be admitted. `task-add --backoff-seconds` declares the delay after a
  retryable failure.
- `holds` lists owner-required items: `BUDGET_100`,
  `EXTERNAL_CHECKPOINT_PENDING`, and `MUTATION_DENIED`. A hold code equals the
  `task-start` refusal code only for a READY task; a task waiting on a
  checkpoint is refused with `TASK_NOT_READY`.
- `nextAction` names one action and its command, for example `reconcile`,
  `recover-workers`, `reconcile-side-effect`, `integrate-candidate`,
  `repair-failed-gate`, `run-gate`, `produce-artifacts`, `complete-task`,
  `dispatch-ready`, `resume-run`, `verify`, `wait-for-worker`, or `owner-hold`.
  `reconcile-side-effect` also covers tasks kept from a superseded objective.
  While a peer holds a live lease, `integrate-candidate` and `resume-run` yield
  to `wait-for-worker`. Under baseline drift, `reconcile` similarly defers beside
  live leases. Direct `resume`, including `--accept-commit`, refuses an unexpired
  RUNNING lease with `LIVE_WORKER_PENDING` before pausing the Run, rewriting its
  baseline, or closing worker records. A RUNNING native owner instead requires
  positive host cancellation/removal reconciliation (`NATIVE_RECOVERY_PENDING`),
  even after lease expiry. Expired shell records retain their existing recovery
  behavior and baseline/uncertain-effect guards; expiry does not terminate the
  physical host or clear an uncertain effect.

`nextAction` is a reading, not an executor. `task-start` stays authoritative. An
owner hold never hides other authorized work. See
`knowledge/runtime-v2.md`.

## Native workers and observed gates

A deterministic checker that exhausts its fixed execution budget records an
immutable `BLOCKED` observation, not `PASS` or a functional `FAIL`. The CLI returns
exit 2 and the native gate consumer reports the hold. Required verification stays
unqualified, but this task-bound checker hold does not fail the whole Run or
prevent unrelated eligible work from starting. Functional failures still fail
the Run; permission, provider, resource, dependency and cancellation restrictions
remain unchanged.

On POSIX, the command runner's directly observed negative return code for
`SIGHUP`, `SIGINT`, `SIGTERM` or `SIGKILL` also records `BLOCKED`, with
`CHECKER_INTERRUPTED` naming the signal and raw exit code. This is unfinished
verification, not a budget timeout or evidence of who sent the signal. The
receipt preserves `timedOut: false`; positive shell exit codes such as 137/143
are not inferred to be signals. Other fatal signals (including crash/violation
signals) and functional nonzero exits remain failures. No Windows termination
mapping is inferred from a POSIX convention.

After a completed external effect, preserve its original confirmed receipt and
one-effect guard. A checker timeout or interruption does not reopen or replay that effect.
`CHECKER_BUDGET_EXHAUSTED` identifies the checked task, recipe and unchanged
budget. Resolve the concrete checker/environment condition and rerun only that
required check through the existing gate API, or retain the true hold. There is
no automatic retry, global resume/reset, deadline padding or new authority grant.
The recurrence regression uses real bounded local commands and a local tracker
surrogate; it establishes the Architrave source failure path, not the exact cause
of the separate development workflow reported on #93.

Install the explicit user-scope Copilot integration from the kit:

```bash
python3 tools/install_update.py native-host-install
```

Reload extensions through the supported host tool. `architrave_native_dispatch`
takes `repo`, `run_id`, `task_id` and optionally an existing idle native
`owner_handle` in this same host session. It admits one bounded canonical
WorkPacket, creates the isolated workspace before task start, observes the
actual host result and binds a compact candidate to the Run. No model settings
or caller-authored result JSON are accepted. Unsupported hosts return an early
capability error without inventing a human authorization checkpoint.

Worker candidates record the actual workspace, base commit, workspace digest
and destination. Collection requires the current native or shell worker's
observed result, including its original destination digest; manually marking
a worker finished is not sufficient. Earlier peers in the same wave may change
that destination only through a continuous recorded integration digest chain.
Unrecorded drift is refused. Collection uses a temporary Git index and immutable patch
files; it does not change the worker's index. Integration checks that the
observed candidate is still current, waits for all workers to settle, and
revalidates both source and destination inside the side-effect preparation
transaction. Repeated integration returns the existing recorded disposition
instead of applying the patch again. A lost apply/reconciliation reply remains
uncertain, not an instruction to replay the patch.

Native acceptance registers its immutable worker artifact atomically with
`worker.finished`; that actual transaction binds `artifactId`,
`artifactSha256` and the admitted worker. Collection and its read-only
disposition recognize this exact native proof alongside shell
`artifact.recorded` receipts. They still require the current worker, unchanged
artifact bytes and source/destination bindings. No synthetic event is emitted;
legacy native results without the exact registration binding remain unavailable,
never retroactively upgraded or replayed.

Native owner identity is persisted at preparation. After restart the joined
host can bind a uniquely identified attempt to its actual host task before
cleanup. The worker/task/lease/objective identities must still match; a
conflicting binding, empty listing or unknown cancellation/removal cannot
release capacity. This is a bounded recovery path, not a guarantee about an
unobservable host.

Dispatch bounds are fixed per phase. Preflight (host listing, canonical capacity
and the prepared reply) has one 30 s deadline, computed before the listing. Host
admission and observation end before the WorkPacket lease expiry, keeping back a
small reserve. After observation, host cleanup (cancel and remove), Run
persistence of the observed receipt and the bridge close each get their own
5 s recovery budget. So a slow removal cannot use up the time a contended Run
lock needs. A thrown single dispatch and a batch packet report the same failure
code (the `CODE:` message prefix, for example `CHILD_LIMIT`) and stage
(`preflight` before admission).

Preparation is not the batch bottleneck. Each packet prepares in its own native
host process, and only the locked Run transaction (about 20–30 ms) is serialized.
On a fixture repository, a prepared reply took 0.15–0.20 s per packet serially
and 0.25–0.35 s with four concurrent packets. In-process, worktree creation was
about 50 ms, snapshots about 45 ms and the start transaction about 25 ms. The
4–5 s per packet reported earlier did not reproduce, so no lazy or parallel
preparation is added.

A cancel acknowledgement is a receipt for the request, not proof the owner stopped. When there is no
confirmed removal (a retained owner), cancellation counts only once the joined host lists the owner as
no longer running, re-read within the same cleanup bound. Otherwise the attempt stays
`NATIVE_RECOVERY_PENDING`. A host session still running for an attempt the Run already closed holds
redispatch of that task as `live-late-session`. `architrave_native_cancel` or `architrave_native_recover`
cancels and removes it (`lateHostOwnerClosed`). A late session owned by another joined host stays held
until that host reconciles it.

Failure, objective replacement, review-batch reset and external waits cannot
release a running native owner without authenticated host cleanup. Pre-admission
rollback uses the original process-local ticket; unknown or possibly started
owners retain capacity. Worker-result files remain immutable across retries.
Preparation precedes lease acquisition, and lease timestamps retain fractional
seconds. An on-time native arrival may finish durable persistence after expiry;
this does not renew the attempt or admit a late arrival.

### Misowned blockers

A native worker reports a defect outside its own mutable paths, without editing it, as one line:
`ARCHITRAVE-BLOCKER {"path","requirement","evidence","remedy"}`. A missing owner decision uses
`{"kind":"external","decision","evidence"}`. The read-only `architrave_native_routes` tool and each
candidate's `ownership` report derive routes from the Run's retained candidates. A route is
deduplicated by path, requirement and remedy, and sent to the one task whose mutable paths cover it.
Unowned, ambiguous, terminal and external blockers go to the coordinator or the owner.

A settled COMPLETED/SKIPPED producer remains visible under `historicalTaskIds`
when an explicit current scoped owner exists. It does not make that current
correction ambiguous. Live/unknown ownership, unaccepted producers and multiple
current scopes still hold routing; no owner is allocated or reassigned by inference.

`architrave_native_dispatch ... routed_blocker=<fingerprint>` sends that correction to a READY owner.
The fingerprint is persisted on the worker in the same `task.started` transaction that admits the
attempt, before the host is invoked. That transaction refuses a second admission while an earlier
routed attempt is running or has finished. The runtime records the outcome on that worker only:
`ARCHITRAVE-ROUTED <fingerprint> resolved|declined` from a completed candidate, together with the
candidate's artifact id and checksum.
The receiving worker gets the bounded blocker fields as a single escaped JSON line,
explicitly labeled as untrusted worker data. The report is not an instruction,
owner correction or permission grant; the receiver verifies the claim against
the assigned sources and acceptance criteria before acting within its mutable paths.

| State | Meaning | Next |
|---|---|---|
| `pending` | owner is held (busy, waiting or terminal) or ready | dispatch only when `dispatch-owner` |
| `assigned` | a live or host-unconfirmed routed attempt exists | wait for its terminal result or native recovery |
| `handed-back` / `declined` | the admitted attempt answered | coordinator integrates or decides |
| `unacknowledged` | the attempt answered nothing, or contradicted itself | coordinator inspects; no redispatch |
| `integrated` | owner task COMPLETED with a current PASS gate and no later attempt | redispatch the origin |

Lines from other attempts, cancelled or failed attempts, and late lines do not count. A failed or
cancelled routed attempt reopens the route under ordinary retry rules.

A completed dispatch, and the `architrave_native_routes` tool, report routes that can be dispatched
now under `actionableRoutes`, and held ones under `heldRoutes` with a reason. A READY owner is held
when its grant is missing, it hit a repeated-failure stop, its objective was superseded, its lane is
deferred, or its attempts are exhausted. A route reopened by the failure of its own routed attempt is
held with `routed-attempt-failed`; retrying it is the coordinator's decision.

Each coordinator-facing transition admits at most one actionable route after it finishes:
`architrave_native_dispatch` (including each item of a batch), `architrave_native_cancel`
(including reconciliation of a stale owner), `architrave_native_recover` and `architrave_native_gate`.
Admission uses the normal dispatch path with the owner's canonical reqs, capacity checks, grants and
the `task.started` guard, and the result is returned as `routedFollowUp`. A follow-up never triggers
another, there is no timer, and a running owner is never interrupted. The read-only status and routes
tools never dispatch.

Transitions made outside these tools are noticed only at the next such tool call. This covers
`architrave_runtime.py` CLI integration or recovery, and direct host sessions. The host also cannot
deliver a correction into a running sidebar, so a busy owner is picked up when its own attempt ends.
Each route's `timeline` gives `detectedAt`, `admittedAt`, `acknowledgedAt` and `integratedAt` from
existing artifact, lease, worker and gate timestamps, so routing delay can be measured. Direct host
sessions and tools are not observed.

### Incremental native dispatch (#96)

`architrave_native_watch` explicitly arms one finite scope: a native Run or
selected-lifecycle App admission. These are separate providers, not interchangeable
task/owner namespaces. For a native Run, bind `repo`, `run_id` and `task_ids`
to its joined host owner. `action: arm`
returns the registration/requests snapshot; it is not actual-start or acceptance
proof. After that invocation returns, a persistent supported session listener
invalidates readiness on completion/background-change events. The coalesced,
non-reentrant pump re-reads canonical readiness/ownership and refills through
the existing guarded dispatcher. Dispatch persistence/cleanup settlement wakes
it again: an earlier ephemeral completion event never releases a reservation.
No main-coordinator turn, deputy, second model, polling timer or new task store
is required for this registered native Run scope.

Use `action: status` to read the registration and `action: disarm` to stop new
admission without cancelling legitimate work. Restart/reload loses this
session-local registration; rearming is explicit and unknown owners must still
reconcile. For native Run watch, provider failures latch as their promises settle, including during
an awaited readiness pass, before any further request. Task-local refusals do
not suppress independent work, and no attempted task is automatically retried.
The installer pins and bundles the internal pool helper before it is imported.

Native Run watch is not default desktop/sidebar actuation. Selected lifecycle
still refuses competing Run dispatch (`LIFECYCLE_SELECTED`); the separate App
provider below uses the selected store, never a substitute Run. No management
opt-in, permission or model setting is enabled.

The watch tool accepts only these parameters; `repo` and `action` are always
required, and `action` is `arm`, `status` or `disarm`:

| Parameter | Actual scope |
| --- | --- |
| `repo` | Absolute canonical-state location; App admission binds it to the native Root's verified target or own session files as below. |
| `action` | `arm`, `status` or `disarm`; never permission or cancellation. |
| `run_id` | Explicit native Run only; never combine with `root_session_id`. |
| `task_ids` | Arm one to fifty distinct existing canonical task IDs; no decomposition. |
| `root_session_id` | Select App admission using the actual native App Root identity, verified against this joined caller. |
| `target_session_id` | Optional explicit existing native worktree target, currently coordinated by this Root and associated with its selected repository; required when an agent Root has no native path. |
| `model_canvas_instance` | App arm: this Root's already-open AgentRadar instance, not another session's canvas. |
| `app_owners` | App arm: explicit existing native App owner ID for every task ID; no ID conversion or owner allocation. |
| `model` | App arm: only an explicit user-requested existing owner model to match; does not switch models. |

Use the same provider identity for `status`/`disarm`. The App registration verifies
Root metadata through the existing native `get_session` tool and obtains fresh
model/activity context from its **own opened** AgentRadar. A worktree Root can
use its own absolute native path without another reference. An agent Root without
a path must supply `target_session_id`; the bridge reads that exact native
`get_session`, requires current Root coordination and one matching repository
registration with `in_this_project: true`, and never guesses a target or Root cwd.
Selection/association metadata is not a permission grant. The explicit target's
session/project/repository identity remains bound through admission and prequeue
verification, separately from the joined Root/canvas identity.
The bridge binds the target's Git common directory, HEAD
and current non-ignored source fingerprint. The selected store must retain its
valid recorded location and either be under this Root's own session `files`
directory or match that target's Git common directory, HEAD and source. Copied
labels or project names do not establish this binding.

An eligible owner must have this Root as its explicit **current coordinator**;
historical creator/project labels alone do not authorize a new assignment.
Target-project/repository consistency, idle state, pending input/plan/trust/error holds, model and
running tools are also checked. Every owner, including read-only work, needs an
absolute workspace whose observed Git common directory, HEAD and source match
the target. The eligible subset is inspected before unrelated owner metadata,
preserving independent work rather than requiring a full inventory.

Before queueing, it serializes canonical `claim_task` transactions with current
revision/capacity and task scope, then revalidates Root, owner, model, observed
target/workspace source, claim inputs, stops and protected decisions. Native and
canonical capacity is rechecked before sending; unobserved non-idle outside
owners retain capacity. Existing grants remain authoritative;
Root/model/canvas metadata is not permission. The native App
`send_session_message` call requests existing scoped work without mode/model
overrides. Its raw queue/transport receipt is retained; `requested` or `failed`
still has `disposition: unknown`, not acknowledgement, actual start, terminal
outcome or acceptance. A claim made without a subsequent request remains an
unknown reservation too. Generic queue/transport failure sets the shared
same-operation admission fence before awaiting receipt observation. Authoritative
outer denial, rejection, timeout, transport failure or conflicting error takes
precedence over a local-looking payload. A genuine failure envelope without an
outer error preserves a classified local refusal; valid success remains success.
Retained source/SDK-Python controls establish this ordering, not actual Root
execution, acknowledgement, terminal proof, canonical release or two-wave refill.
Raw receipts and unknown claims remain retained.

After arm returns, supported events including `pending_messages.modified` cause
coalesced canonical rereads and safe admission of other eligible tasks. They do
not authenticate a terminal handback. Unknown claims retain capacity across idle
observations, untrusted handback text and disarm; there is no automatic resend or
terminal-owner reuse. Assignment-bound host terminal proof plus canonical result/
release is not supplied by this App provider, so this is **safe admission, not
automatic full refill**. Native Run settlement remains on its separate existing path.
No new daemon, timer, deputy/LLM, client, filesystem observer, tracker or permission
flag is introduced.

Exact source/build and loaded-extension identities matter: the retained `1.2.2`
version string alone does not identify this build. Source/SDK protocol checks are
not actual App admission, a real Root two-wave demonstration or original #96
acceptance. Actual scoped host terminal/release evidence and sustained two-wave
refill remain open, as do the original #95/#94/#65 criteria; this guidance adds
no qualification or upgrade gate.

`architrave_native_incremental` accepts `repo`, `run_id` and one to fifty distinct
`task_ids` already recorded in that Run. It does not decompose tasks or require the
rest of a programme to be planned. It inspects only enough eligible packets to
fill currently observed capacity, then reserves each through the existing
`begin_native_worker` / locked `task.started` transaction before requesting its
joined-host owner. An actual terminal dispatch outcome frees a slot immediately;
the tool re-reads readiness and refills without waiting for a slow wave peer.
`workers.maxParallel` remains a ceiling, not a forced worker minimum.

Readiness is not reservation. The returned `outcomes`, `held` and
`remainingTaskIds` distinguish attempted candidates from dependency, permission,
budget, capacity and ownership holds. Uninspected packets are not declared ready.
Dependencies must be COMPLETED/SKIPPED, not merely have a worker candidate.
Overlapping scopes are sequenced; authoritative admission rechecks resources,
grants, retries and current source. One incremental invocation owns this Run's
local dispatch scope; a competing invocation sends no duplicate requests.
An eligible idle owner is reused only when its canonical task, objective and
joined-host identity already match. A candidate alone never reopens that task.

An attempted task is never automatically retried. Missing/late acknowledgements
retain the existing native reservation and require supported cancellation/recovery
proof before redispatch. Provider/transport failures stop new requests in that
invocation; permission, exhausted budgets and legitimate long-running work do not
become retry signals. A frozen native semantic review holds incremental admission.
Cancellation stops new requests and lets already admitted dispatches perform their
normal bounded cleanup. No new task database, timer or orchestration hierarchy is
introduced.

Existing Run lease/admission/artifact timestamps remain authoritative. Native
incremental outcomes include canonical `discoveredAt` and `readinessObservedAt`.
candidate `hostObservation` additionally reports `dispatchRequestedAt`,
`acknowledgedAt`, `actualStartedAt` and `startEvidence` from the joined RPC observer.
An acknowledgement is not actual start: the latter needs an observed running
listing or `assistant.turn_start`; absent evidence stays null. A candidate and its
terminal worker result remain separate from integration, qualification and acceptance.

The original complete-plan bottleneck is unproven. Baseline code permits single
dispatch and preselected concurrent batches; it requires no full-programme plan.
The deterministic comparison models a full-plan/fixed-wave coordinator policy
using the unchanged baseline batch handler, versus this incremental seam. Run:

```bash
python scripts/test-incremental-dispatch.py --output <session-files>/incremental-matched.json
```

The 45-item fixture has twenty independent scopes, dependent/completed/held tasks
and eligible idle owners. Five matched repetitions report virtual-second latency,
occupancy, useful completed/accepted throughput, duplicates/conflicts/false
readiness and explicit no-resource, permission, quota/throttle, overlap,
missing-owner and long-qualification controls. Same-time acceptance is synthetic;
neither throughput nor virtual time is real model/host performance. Cost and
unproven missing-owner recovery remain unavailable, not invented measurements.
The focused joined-RPC fixture exercises actual native admission/persistence with
a simulated SDK, not paid agents or product acceptance.

Native Run incremental dispatch requires the joined structured tasks RPC.
Selected-lifecycle App watch instead uses the native App metadata/message tools,
its Root-owned model projection and canonical lifecycle claims described above.
Default sidebar messages alone are not a guarantee of launch or refill while
their coordinator is busy. Selected state still forbids competing legacy Run
dispatch; neither path creates a second lifecycle store to bypass that boundary.
Real-host acceptance is held until separately authorized: record discovery,
readiness, reservation, request, host acknowledgement, actual start, useful
outcome and independent acceptance on an actual supported session, with its
capacity/permission/quota observations. An individual worker's start is not proof
of the whole dispatcher. #96 integration/live qualification follows #95 original
delivery; isolated source checks do not change the frozen #95 qualification.

Then invoke `architrave_native_gate` (same repo/Run/task, `recipe` =
`test`, `build`, `quick` or `ci`) or the public CLI:

```bash
python3 harness/architrave_runtime.py gate-execute <run-id> <task-id> --recipe test
python3 harness/architrave_runtime.py criterion-set <run-id> <criterion-id> \
  --status PASS --evidence gate:<observed-gate-id>
python3 harness/architrave_runtime.py task-complete <run-id> <task-id> \
  --evidence gate:<observed-gate-id>
python3 harness/architrave_runtime.py verify <run-id>
```

For CI milestones, `gate-execute ... --recipe ci --ci-run-id <workflow-run-id>`
queries the origin's GitHub workflow through the installed CLI and requires the
exact current commit, workflow id, completed status and successful conclusion.
Unrelated/historical CI or caller-provided CI JSON cannot prove this Run.
For a side-effect-free deterministic `shell` task, `--recipe task` independently
executes its already stored structured argv; it never accepts a new command or
imports a claimed result.

The executor runs a real configured command and binds source/exit/objective/task/
risk identities. Criteria, risk gates and completion remain independently
checked; a candidate or an arbitrary registered file is insufficient.

For an existing stalled Run, the owner updates the copied kit (preserving config
and Run data), explicitly reconciles baseline drift with `resume --accept-commit`,
and uses `worker-recover <run-id> --task-id <failed-side-effect-free-task>`.
The installed `architrave_native_recover` tool additionally supports the one
obsolete `native-adapter-required` integration wait. It cancels that tooling
wait, never resolves human product/sign-in/target/policy authority, and leaves
unverified criteria open. Neither recovery path executes a command or replays a
side effect; uncertain side effects still need their existing reconciliation.

`architrave_native_review` takes an optional `charge` (`intent` or `control`). The charge opens the
prompt and is recorded in the binding and receipt. The same role may review the same frozen source once
per charge, so one native receipt can supply one of the two distinct final-review charges.

The trust/capability boundary and same-user limitations are explicit in
[`knowledge/runtime-v2.md`](../knowledge/runtime-v2.md#worker-adapters).

## iOS verification

The iOS reality gate requires an explicit running task with declared `install`
and `launch` operations. Its installation side-effect target must equal the
configured `runtime.ios.bundleId`, with scoped Run grants for both operations.
The task's trusted exact-target identity must bind that same acceptance target.
The registered observer rechecks the pinned artifact and workspace after build,
before preparing installation. Missing task scope, denied policy or target drift
stops installation and launch; failed build/install recipes stop later mutations.

Installation is prepared as `UNCERTAIN` before executing the recipe. A passing
lifecycle/pixel gate is not a mutation receipt and does not clear this hold:
independent existing side-effect reconciliation is still required before replay
or completion. Recipes cannot create grants or substitute their JSON claims for
the trusted target observation.

## Policy amendment

Run policy remains immutable except for an additive, challenge-bound amendment.
Request the exact delta against the task blocked by policy, then apply the same
delta as the authorized principal:

```bash
python3 harness/architrave_runtime.py policy-amend-request <run-id> \
  --id policy-scope-correction --task-id publish \
  --principal release-owner --provider user-direction \
  --actor human:release-owner \
  --reason "Correct public-candidate:edit to repository:edit." \
  --add-allow repository:edit

python3 harness/architrave_runtime.py policy-amend <run-id> policy-scope-correction \
  --challenge <one-time-challenge> \
  --principal release-owner --provider user-direction \
  --actor human:release-owner --add-allow repository:edit
```

The request binds the Run, current objective version and revision, principal,
provider, exact additive delta, reason, and one-time challenge. Any intervening
transition makes it stale. Apply fails while a mutating task is running or a
side effect is pending/uncertain. Success returns the blocked task to `READY`;
it never starts or replays the action automatically. The command cannot change
default deny, autonomy, objective/outcome, task paths, or other Run state.

## Safety

Policy defaults to deny. Workers cannot change policy, resolve challenge-bound
external waits,
or complete tasks. Unknown side effects require reconciliation. Event tampering,
repository drift, mutable-path escape, deterministic failure, and stale live
deployment evidence block completion.