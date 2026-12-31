# AGENTS.md — Architrave

Architrave is **a well-tested steering mechanism based on experience gained over a year of spec-driven development**.
That description reflects source tests and retrospective observation, not proven
behavioral causality. Start with the owner's goal, 2-4 outcome milestones and the
shortest real executable action. Implement before scaffolding, run focused
checks and select independent review by owner direction and risk.
If optional guidance is denied, proceed from the available context. Report
lifecycle unavailable if state is inaccessible; continue independent authorized
work without inventing claims or bypassing required permissions.
The canonical lifecycle source is `.architrave/state.yaml`, maintained through
`python harness/architrave_cli.py state`; see `docs/lifecycle-state.md`.
Existing `tasks.md` is a migration input or generated read-only view, never a
competing authority once state is selected. Progress stays blank, In progress
or Code ready, separate from disposition and acceptance. Preserve owner corrections and verify actual behavior; do not create
SPEC/REQ declarations or use the retired completion barrier. Legacy Run and
requirements commands remain compatibility interfaces for existing consumers,
not a formal development procedure or a default prerequisite. Preserve ordinary
user specification documents. It covers
knowledge/automation, UI, backend, full-stack, plan-only infrastructure, optional
runtime observation/verification, adaptive execution intent, and durable
learning/audit artifacts. It is distributed as a Copilot / Claude / Codex /
ChatGPT plugin plus a per-repo installer. Knowledge profiles ground in repository
sources without inventing UI; UI grounds in Storybook + design tokens; backend
grounds in authoritative contextual rules, architecture docs + contracts through
the existing Service Architect; application audits use the same route read-only.
Domain modeling is proportional, not required for routine work. IaC is proposal/plan-only. Mutation
defaults to deny; explicit Run policy may authorize a bounded target and operation.

## What's here
- `agents/` — fourteen optional roles: **Architrave**, **CTO**, **Product Research**, **Operations UX**, **UX Architect**, **UI Visual**, **Platform Design**, **Service Architect**, **Backend Planner**, **Backend Implementer**, **Infra Engineer**, **Runtime Observer**, **Tournament Analyst**, and **Adversarial Judge**. Shared `.agent.md` format across VS Code / Copilot CLI / the Copilot app / Claude Code; role availability is not a reason to spawn.
- `.architrave/state.yaml` — API-owned lifecycle state; `tasks.md` is historical/import input. `SPEC.md` retains historical requirements.
- `gates/` — deterministic optional gates in `gate_runner.py` + `rubric.md`. `hooks.json` supplies compact Copilot session-start steering and advisory repeated-read loop detection; the SPEC-based completion barrier is retired. No automatic post-edit quality or stop-loop hooks.
- `harness/` — durable run-artifact helpers (`init-run`, `validate-run`, `semantic-review`, semantic learning review/recovery) as `architrave_cli.py` subcommands plus schemas, and the Python Run v2 state machine, worker/workspace adapters, invariants, product legibility, and v1/v2 validation.
- `harness/board_data.py`, `board_view.py` + `board.css`/`board.js` — bundled YAML-backed work board, bounded observations and advisory insights; see `docs/dashboard.md`.
- `knowledge/` — platform packs (`apple.md`, `microsoft.md`, `web.md`) + `backend.md` + `operations-ux.md` + `design-tokens.md` + `execution-policy.md` + `learning-loop.md` + `yagni.md` + `runtime-v2.md` for durable control-plane semantics.
- `kit/` — `architrave.config.schema.json` (the per-repo config keystone) + `examples/`.
- `plugin.json` + `.github/plugin/marketplace.json` — Copilot agent-plugin + self-hosting marketplace.
- `.codex-plugin/plugin.json` + `skills/` + `.codex/` — nine Architrave plugin-only Codex/ChatGPT skills (including explicit-only security audit and agent, skill, and MCP authoring) plus five vendored MIT/Apache-2.0 skills (sources and licences in README) plus generated project roles. Adoption copies roles only with `--codex`.
- `templates/` + `tools/install_update.py` — the per-repo installer and what it injects.

## Conventions when changing the kit
- **Python only.** Every gate, harness command, installer and test is a Python
  CLI invoked as `python <file>.py`; do not add shell entrypoints
  (the validator rejects them; vendored skill assets are the only exception).
  Gate exits remain PASS=0 / FAIL=1 / BLOCK=2 / DRIFT=1 where applicable.
- **Keep install/update logic canonical in `tools/install_update.py`** — managed-path safety and adversarial fixtures live there.
- **Agents and gates are config-driven** — resolve everything through `architrave.config.json`; never hard-code a stack or a path.
- **Thin supervision** — direct work first; the host owns sessions, context,
  routing and lifecycle. `workers.maxParallel` active children (default three, max twenty), depth one, exclusive
  mutable ownership, compact returns, and deterministic repeated-failure stops.
- **Model selection is host-owned** — user pins/mappings live in host settings,
  not repository config, WorkPackets or Run state. Record only reported effective
  selection in worker evidence. Never shell out to another harness as a worker.
- **Run state is API-owned** — never manually edit `run.json`, `events.jsonl`,
	policy, checkpoints, or task statuses. The Phase Ledger is a projection.
- **Lifecycle state is API-owned** — one locked restricted-YAML snapshot holds
  state, corrections and idempotent receipts. The board and scoped agent context
  read that same revision; human labels and hashes do not authenticate authority.
- **Default deny** — unconfigured infrastructure/runtime is plan/read-only.
	Scoped authorized mutation needs checkpoint, receipt, and live verification.
- **YAGNI is a gate, not a vibe** — use `knowledge/yagni.md`; do not add future-proof abstractions/dependencies/config unless the current task proves they are needed.
- **Reproduce, don't reinvent** — extend the existing agent / gate / knowledge structure; don't add a parallel abstraction (the kit practices what it preaches).
- Keep the README + ROADMAP in sync when structure changes.

## Completion-driven steering

On an actual child return, resume or integration, complete this sequence before
yielding: the notification invalidates prior observations; it is not proof of
terminal execution, acceptance or permission.
1. Use the assignment and supported host evidence. Read scoped canonical state
   only for selected lifecycle work. Do not wait for optional history or task provenance. Match the
   exact task/attempt, returned source/base/inputs and consumed outputs; verify
   current applicability, terminal activity and effect scope. Retain stale
   returns; reconcile unknown receipts, live owners and reservations before any
   overlapping claim, retry or integration. Never duplicate effects.
2. Reclassify remaining work using `classification`, `dispatch` and
   `runnable_actions` when provided; otherwise use bundled `next_action`, task
   holds, owners, dependencies and acceptance with current host evidence.
   Missing optional fields are not a hold; the real claim transaction and host
   capacity decide admission. Use `nextAction` for an explicitly selected Run.
   Challenge invented dependencies and unexplained idle gaps immediately. Pending checks
   and unknown inspection are runnable scoped work, not automatic blockers.
3. Immediately claim and dispatch every eligible independent, nonconflicting
   packet up to available configured/host capacity. Route known corrections,
   focused review, functional verification and integration as work with their
   actual input and authority bindings, not reasons to wait. Record actual
   request/start receipts separately; claim or queue admission is not execution.
4. Only then hand back a brief actual ready outcome and the next packet's
   task/attempt, candidate/input binding and required check. Do not end a turn
   solely because a worker reported while a known authorized next action exists.
   When none is eligible, name exact affected holds, current live owners/capacity
   or a genuine owner choice and its release condition; continue unaffected work.

An outside half-hour check-in is only a supervisory safety net, never the next
dispatch trigger. Preserve real denials, scoped stops, refusal boundaries,
unknown effects, exclusive ownership and verification requirements. This sequence
uses existing host notifications and state APIs; advisory hooks cannot create
callbacks, grant authority or execute agents. Read-only/trivial answers require
no execution board or setup.

## Build / verify
Interpreter: `python3` on macOS/Linux, `python` on native Windows, where `python3` is
usually the Microsoft Store stub and exits 49. Examples use `python`; every entrypoint is a
Python or Node CLI.
- Full manifest suite (manifests, seven-field version sync, Codex roles, installer, profile
  and runtime fixtures): `python scripts/check_manifests.py`. It is long-running, must run
  inside a git checkout, needs `npx` for its AJV schema checks, and skips agent/skill YAML
  frontmatter when `ruby` is not on PATH.
  Release validation uses Python 3.11+ (`tomllib` and `unittest.enterContext` are
  required by the complete fixture suite), rather than macOS's older system Python.
- `python scripts/check_manifests.py --scan-only` runs only the repository scans and the
  Python-only entrypoint check. It skips JSON well-formedness, version sync, YAML and
  fixture coverage, so report it as scan-only, never as the full suite.
- Optional JSON spot check where `jq` is installed:
  `jq empty plugin.json .github/plugin/marketplace.json kit/architrave.config.schema.json harness/schemas/*.json`.
- Provider-backed Codex evidence, for releases only: `python scripts/test-codex-runtime.py --live`.
- Focused runtime suites: `python scripts/test-runtime-v2.py`, `test-worker-adapters.py`,
  `test-invariant-engine.py`, `test-legibility.py`, `test-workspaces.py` and
  `test-longbuild-runtime.py`, plus `node --experimental-vm-modules scripts/test-native-review.mjs`.
- Canonical lifecycle: `python scripts/test-lifecycle.py` (real store/CLI/board,
  concurrent writers, crash replacement and scoped correction/recovery paths).
- Dashboard data/CLI/rendering: `python scripts/test-dashboard.py`; optional real
  Chromium controls/layout: `python scripts/test-dashboard-browser.py --board <html> --output <session-dir>`.
- Gates: `python gates/gate_runner.py checks --quick` is the smoke test. `python gates/gate_runner.py checks`
  runs configured build and test recipes through Bash or `sh`, falling back to `cmd`
  on native Windows. For Windows evidence cite the native Windows run, not WSL or
  a direct test invocation.
- Repository profiles: `python scripts/test-config-profiles.py` (needs `npx`). Installers:
  `python scripts/test_install_update.py`.
- Check Copilot CLI plugin registration: `copilot plugin install "$PWD"` → `copilot plugin list` → `copilot plugin uninstall architrave`.
  Registration is not proof that the host loaded or enforced the guidance.
