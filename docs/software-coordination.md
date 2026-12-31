# Software work under portable-coordination v1

Use this only for a team already using the external `portable-coordination`
skill (`skills/portable-coordination/SKILL.md`, `core.ts` and `domain.ts` in
the portable kit). The host maps its operations onto **one** run ledger.
Do not initialize another Team, synchronize boards, or install a background
process. No portable host? Continue ordinary authorized Architrave work;
report unavailable peer delivery or provider operations, not simulated success.

Before loading or reusing the portable integration, the host must run
`python harness/software_coordination.py contract --repo <portable-core-checkout>`
against the actual dependency. Require both the full core commit
`7049c06f5d68debe31bc858a34a6347816a0c366` and the loaded skill's SHA-256
`8cf394c061c2eef97b39a6269f999914df7867645811a91166f4db64810a077b`.
The v1 label alone is insufficient. If either cannot be verified, hold only
the portable integration, not ordinary development.

## Work and ownership

The lead maps the existing outcome and criterion to the task, implementer
to `execute`, independent checker to `verify` and lead to `coordinate`.
Select specialists for an actual need. Keep the selected lifecycle as the
software task authority: read `state context --tasks <id>`, use `claim_task`
and record observed start separately. Preserve the actual attempt, host,
source/base, relevant inputs, consumed outputs and qualification subject.
No selected lifecycle means use the host assignment, not automatic adoption.
Malformed or inaccessible selected state is not absence.

For each dependency identify the exact input, why this operation needs it,
its producer, who can authorize the effect, evidence of readiness and the
shortest action to obtain it. When facts change, invalidate stale evidence
and reassess only affected dependencies and consumers through existing
ownership mechanisms. Do not bypass recorded holds.

For example, exercise an existing provider integration through the application
first. If the entry is missing or broken, the provider owner makes the smallest
authorized real SDK call in the intended runtime immediately while the consumer
owner wires the smallest real entry. Run independent API, consumer, UI and
verification work in parallel under disjoint claims. Verify provider identity,
request and result through the entry once connected. Direct SDK success is not
application acceptance or an MVP stage. Deliver the full requested behavior.
Respect refusals and reconcile uncertain sends before any further effect.

On assignment, message, obstacle, return, receipt, restart or changed check,
refresh affected tasks and consumers. Check terminal activity and current
inputs before integration. Route the next eligible work immediately. At a
useful team boundary (integration changed consumers, repeated failure,
handoff or freed capacity), compare outcomes across owners: what changed,
which proof still applies, who can unblock whom? Include unanswered requests
and unresolved turns at an existing check-in. Combine coincident reviews;
do not add a timer, progress quota or approval step.

Ask the responsible peer directly via `requestHelp` (generation, exact
failure, evidence, bounds); `replyHelp` accepts or declines. Advice may
overlap a writer's files but gives no write access. For handoff, reconcile
attempts and effects, freeze writes while offered and respect refusal.
After acceptance verify the new generation and actual release of the old
claim before a new claim. Use `reconcileHandoff` for an external grant;
uncertain transfer fences both writers. No shared writable index between
owners: lock the checkout/index/ref as well as changed paths, including
rename sources. Use the real lifecycle overlap guard and host `impact` /
`overlaps` / `within` checks, not string prefixes or a different ledger per
worker. Keep independent work moving.

## Trusted host bridge

`python harness/software_coordination.py <operation> --repo <owned-checkout>`
reads one JSON object on stdin (except `subject` and `contract`) and returns JSON. It runs
only local observations, not arbitrary commands, a provider or the ledger.
Use only a dedicated, isolated candidate branch; the host establishes this
and enforces grants, stops and permissions. Never send secrets or private
message bodies. This is a projection, not authentication or an atomic lock.

1. `subject` returns the Git checkout target, full branch ref and
   `commit:tree`. `binding` takes `{task,attempt,actor}` and returns the
   current running assignment or `null` for host-only ownership.
2. Use the portable `Intent` (`id`, `task`, `actor`, `generation`, `before`
   from `subject`, `action`, `args`). Pin `attempt` and `binding` in `args`
   along with the action inputs below. `preflight` takes `{"intent": ...}`;
   exit 0 with `null` means observation matched, not permission. Before
   `dispatch` revalidate host owner/generation and dependencies. Under the
   native guard reserve once and compare prestate again before execution.
   Where lifecycle tracks a mutation, use `record_operation` with the same
   ID, exact target, grant and artifact. Never re-preflight an unresolved
   reservation as a new action.
3. `receipt` takes `{"intent": ..., "event": ...}` for execution or `recover`.
   The trusted host independently reads the operation by ID; supply its
   original `intent`, exact `after` subject and immutable `reference` in
   `event`. Never construct an observation by echoing the request. Retain
   check input/environment and output evidence at that reference.

| Action | Additional `args` | Required native observation |
| --- | --- | --- |
| `commit` | literal owned `paths`, exact staged `tree` from `git write-tree` | Exact resulting SHA and tree, single original parent, same ref and only owned changes |
| `test` | non-secret `argv` | Run in the exact checkout checked by preflight: no staged, unstaged, untracked or dirty submodule changes, excluding generated root `.architrave/`. Record integer `exit_code` and unchanged subject. |
| `ci` | `provider`, `workflow` | Exact repository/head and workflow run, string `run_id`, positive integer `run_attempt`, terminal `conclusion`, unchanged subject |

`applied` means the effect occurred, **not** that the check passed. Use
independent `verify` and existing lifecycle check evidence/finalization for
qualification. A failed test or CI run needs correction, not another dispatch
of the same ID. A confirmed pending provider run retains its reservation;
wait for its event while doing other work. Before sending, missing provider
access is a scoped host hold. After possible send, missing or conflicting
observations, bridge failure, partial or unknown effects require readback,
never replay. The unknown receipt's `after=before` is a placeholder, not
proof of no change. Bind `observe_operation` to the original receipt and use
explicit reconciliation for an unknown outcome. Retain stale returns without
applying them to a successor. Isolated commits do not authorize push or deploy.

In the full Architrave source checkout only, run
`python scripts/test-software-coordination.py` for local Git, lifecycle and
synthetic provider cases. No live CI or peer service is required.
