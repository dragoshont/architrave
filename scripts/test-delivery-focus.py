#!/usr/bin/env python3
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]


def contains_guidance(text: str, phrase: str) -> bool:
    return " ".join(phrase.split()) in " ".join(text.split())


agent = (root / "agents/architrave.agent.md").read_text(encoding="utf-8")
agent_frontmatter = agent.split("---", 2)[1]
execution = (root / "knowledge/execution-policy.md").read_text(encoding="utf-8")
yagni = (root / "knowledge/yagni.md").read_text(encoding="utf-8")
backend = (root / "knowledge/backend.md").read_text(encoding="utf-8")
board_source = (root / "harness/program_board.py").read_text(encoding="utf-8")
rubric = (root / "gates/rubric.md").read_text(encoding="utf-8")
learning = (root / "knowledge/learning-loop.md").read_text(encoding="utf-8")
stanza = (root / "templates/AGENTS.stanza.md").read_text(encoding="utf-8")
readme = (root / "README.md").read_text(encoding="utf-8")
roadmap = (root / "ROADMAP.md").read_text(encoding="utf-8")
lead_skill = (root / "skills/architrave/SKILL.md").read_text(encoding="utf-8")
runtime_pack = (root / "knowledge/runtime-v2.md").read_text(encoding="utf-8")
cto_agent = (root / "agents/cto.agent.md").read_text(encoding="utf-8")
cto_skill = (root / "skills/architrave-cto/SKILL.md").read_text(encoding="utf-8")
tournament_skill = (root / "skills/architrave-tournament/SKILL.md").read_text(encoding="utf-8")
review_skill = (root / "skills/architrave-review/SKILL.md").read_text(encoding="utf-8")
work_skill = (root / "skills/architrave-work/SKILL.md").read_text(encoding="utf-8")
architecture_doc = (root / "docs/architecture-integration.md").read_text(encoding="utf-8")
lifecycle_doc = (root / "docs/lifecycle-state.md").read_text(encoding="utf-8")
long_programs = (root / "docs/long-programs.md").read_text(encoding="utf-8")
tournament_agent = (root / "agents/tournament-analyst.agent.md").read_text(encoding="utf-8")
generator = (root / "scripts/generate-codex-agents.py").read_text(encoding="utf-8")
planner = (root / "agents/backend-planner.agent.md").read_text(encoding="utf-8")
implementer = (root / "agents/backend-implementer.agent.md").read_text(encoding="utf-8")
infra = (root / "agents/infra-engineer.agent.md").read_text(encoding="utf-8")
observer = (root / "agents/runtime-observer.agent.md").read_text(encoding="utf-8")
codex_roles = "\n".join(
    path.read_text(encoding="utf-8") for path in sorted((root / ".codex/agents").glob("*.toml"))
)

def check_active_routes():
    judge = (root / "agents/adversarial-judge.agent.md").read_text(encoding="utf-8")
    routes = {"lead": agent, "startup": lead_skill, "worker": work_skill, "review": review_skill,
              "judge": judge, "Codex": codex_roles, "adoption": stanza, "policy": execution,
              "repository": (root / "AGENTS.md").read_text(encoding="utf-8"),
              "public": readme, "long program": long_programs}
    stale = re.compile(
        r"test-first (slice|check)|two independent (?:final |read-only )?(?:sidebar |reviews)"
        r"|two final contexts are still required|lead's two contexts|fresh implementers?\b"
        r"|per-task (?:spec|quality) review|create a SPEC\.md", re.I)
    for name, text in routes.items():
        match = stale.search(" ".join(text.split()))
        if match:
            raise SystemExit(f"{name}: retired development mandate: {match.group()}")
    for name in ("adoption", "startup", "worker", "judge", "review"):
        text = " ".join(routes[name].lower().split())
        if "lifecycle unavailable" not in text or "continue" not in text:
            raise SystemExit(f"{name}: no independent fallback when optional files are denied")
    for name in ("adoption", "startup"):
        text = " ".join(routes[name].lower().split())
        if not re.search(r"shortest real executable action.*implement.*focused real checks.*owner/risk", text):
            raise SystemExit(f"{name}: real execution must precede focused checks and scoped review")
    if any(path.parent.name == "subagent-driven-development" for path in (root / "skills").rglob("SKILL.md")):
        raise SystemExit("retired coordinator is still discoverable")


check_active_routes()
for label, text, required, forbidden in (
    ("public steering", readme,
     ("a well-tested steering mechanism based on experience gained over a year of spec-driven development",
      "Source tests and retrospective observation", "2-4 lightweight",
      "shortest real executable action", "ordinary user specification documents"),
     ("## Spec-driven workflow", "components` fails a multi-component program without one")),
    ("CTO task-state oversight", cto_agent,
     ("selected task state", "Read scoped `architrave_cli.py state context`",
      "owner-required independent review"),
     ("**SDD compliance.**", "requirements --repo", "committed REQ Evidence/Handoff")),
    ("long-running steering", long_programs,
     ("source tests", "retrospective observations", "restore scoped state", "shortest real executable action"),
     ("this is the default for every non-trivial task", "### One requirements file")),
):
    if not all(contains_guidance(text.lower(), phrase.lower()) for phrase in required):
        raise SystemExit(f"{label}: missing steering source contract")
    if any(contains_guidance(text, phrase) for phrase in forbidden):
        raise SystemExit(f"{label}: obsolete formal-development procedure returned")


def scenario_supported(text, required_phrases, forbidden_phrases):
    return all(contains_guidance(text, phrase) for phrase in required_phrases) and not any(
        contains_guidance(text, phrase) for phrase in forbidden_phrases
    )


def check_producer_continuation():
    startup = lead_skill.partition("## Startup\n")[2].partition("\n## ")[0]
    common = work_skill.partition("## Common contract\n")[2].partition("\n## ")[0]
    kickoff = agent.partition("Include this reminder in implementation kickoffs")[2].partition("Reuse prepared decisions")[0]
    rule = ("Do not introduce gates, mandatory checks, timeouts, hash requirements or limits unless "
            "explicitly required by the design or a genuine underlying technical/security requirement.")
    cases = {
        "direct specialist without inherited guidance": (
            kickoff, (rule, "No pretesting phase", "real producer and consumer, then run focused regressions",
                      "Keep required safety checks before the affected operation"),
            ("Run the full suite before starting implementation",)),
        # Native ten-builder audit, 2026-12-31 19:56 EET: source rules, not model compliance.
        "handoff before dependent consumers (WA/FB/Amazon/LI)": (
            startup, ("earliest authorized benign request through the intended producer and actual consumer",
                      "missing handoff is owned work, not a new gate",
                      "producer/source, responsible owner, affected outcome and shortest permitted next action"),
            ("Require provider success before any source work",)),
        "repair then same consumer (TikTok/Glovo)": (
            startup, ("After repair, recheck that same path when permitted",
                      "retain typed failures and reconcile UNKNOWN, never replay"),
            ("A new attempt ID permits replay of UNKNOWN",)),
        "no fabricated first occurrence (Vinted)": (
            startup + common, ("check prerequisite authority/circularity through permitted discovery",
                               "Do not invent prerequisite evidence or require the pending action's result to admit it",
                               "A current denial still blocks its operation"),
            ("Fabricate occurrence evidence to unblock the first action",)),
        "source-only and independent work remain runnable": (
            startup + common, ("source-only work needs no provider check",
                               "Route misowned handoffs to the existing owner and continue independent work"),
            ("Pause all work when one provider is unavailable",)),
        "evidence classes and historical positives (LI1.2.7)": (
            common, ("distinguish source tests, protocol registration, provider outcome and full acceptance",
                     "Retain old results on their original identity",
                     "a changed candidate rather than relabeling prior evidence"),
            ("Registered tool discovery proves full acceptance",)),
        # FF audit: 14 idle handbacks; 84m03s explicit shutdown, not all recoverable.
        "continue only within host and ownership authority": (
            startup + common, ("Continue eligible work without reminder-only handbacks",
                               "while the host permits execution", "integrate disjoint owners",
                               "Automatic continuation is not ownership release",
                               "return a real blocker after reasonable supported alternatives",
                               "Integrate returned disjoint work through the parent"),
            ("A reminder releases live ownership", "Resume an explicitly shut down host automatically")),
        "coherent checks and real composition (FF)": (
            startup + common, ("reuse checks unless inputs, cross-impact or required qualification change",
                               "Source must precede its content pin", "preserve required qualification",
                               "module handback and composition are not the original customer outcome"),
            ("Skip integration checks after shared recovery schema changes",)),
        "ordinary entry and narrowly authorized SDK fallback": (
            work_skill, ("Exercise the consequential integration through the ordinary application entry first",
                         "If missing or broken, make the smallest authorized real SDK call",
                         "Then exercise the integration through that entry",
                         "A direct SDK success is not application acceptance",
                         "Never use an SDK fallback to bypass a denied objective"),
            ("Always call the SDK before the ordinary entry",)),
        "lead ordinary entry preserves fallback and denial": (
            startup, ("Use the ordinary application entry first; only if missing or broken",
                      "make the smallest authorized SDK request, then recheck that entry",
                      "Never bypass a denied objective"),
            ("Always call the SDK before the ordinary entry",)),
        "protocol bound versus arbitrary cutoff": (
            execution, ("Enforce a documented protocol payload limit, not a guessed file-size cutoff",
                        "record the evidence, affected behavior and risk as a justified amendment",
                        "silence alone is not a timeout"),
            ("at most two consecutive tasks or one full-gate cycle", "no new output for 15 minutes")),
        "safe read versus destructive operation": (
            execution, ("try an authorized read before a broad suite",
                        "verify the target and authority before a destructive write"),
            ("Try the destructive write first", "Require the broad suite before a safe read")),
    }
    cases["review: optional board versus required observation"] = (
        rubric, ("only when requested or needed", "neither a board nor proof of denial",
                 "integration evidence cannot count as PASS"),
        ("Required non-trivial board startup", "board was opened and read before implementation"))
    for route, text in (("backend pack", backend), ("rubric", rubric),
                        ("execution", execution), ("selected Run", runtime_pack)):
        cases[f"{route}: replacement compatibility at switchover"] = (
            text, ("real flow before switchover",),
            ("before any hardening", "before hardening", "harden only after parity passes"))
    for route, text in (("backend pack", backend), ("rubric", rubric)):
        cases[f"{route}: edge coverage follows behavior, not a quota"] = (
            text, ("relevant adversarial and edge cases",), ("≥ 1 adversarial/edge case",))
    for route, text in (("startup", startup), ("lead", agent), ("worker", common),
                        ("adoption", stanza), ("backend", implementer)):
        cases[f"{route}: invented restrictions versus required guards"] = (
            text, (rule, "No pretesting phase", "justify their values",
                   "documented technical, security, protocol or correctness need",
                   "justified design amendment", "no new approval ritual",
                   "no invented read-only/MVP scope", "arbitrary count, size, time or format",
                   "never require an operation's output to start it"),
            ("Require a hash before the first authorized read",
             "Reject valid input above an agent-chosen size",
             "Wait for optional board or config access before implementation",
             "Ignore the protocol's required payload limit"))
        cases[f"{route}: first real result versus unsafe execution"] = (
            text, ("Before risky actions, verify required authorization, safety and correctness conditions",
                   "earliest safe supported producer through its actual consumer",
                   "before test scaffolding or exhaustive suites",
                   "focused tests, then targeted regression or full acceptance as required"),
            ("Finish the full suite before the first safe read",
             "Perform a destructive write before verifying authority"))
    for name, (text, required, forbidden) in cases.items():
        if not scenario_supported(text, required, forbidden):
            raise SystemExit(f"producer/continuation source control failed: {name}")
        normalized = " ".join(text.split())
        for rule in required:
            if scenario_supported(normalized.replace(" ".join(rule.split()), "REMOVED"),
                                  required, forbidden):
                raise SystemExit(f"producer/continuation removed-rule control failed: {name}")
        for rule in forbidden:
            if scenario_supported(text + "\n" + rule, required, forbidden):
                raise SystemExit(f"producer/continuation contradiction control failed: {name}")
    print(f"producer/continuation source checks passed: {len(cases)} failure-linked FP/FN controls; "
          "not native-model or provider acceptance")


check_producer_continuation()


def check_coherent_delivery():
    routes = {"lead": agent, "policy": execution, "worker": work_skill, "adoption": stanza}
    cases = {
        "technical slices preserve original journey outcomes": (
            agent + execution + work_skill + stanza,
            ("User journeys define deliverables", "dependency-ready coherent slices",
             "Shared foundations need actual consumers", "no implementation/review round-trip per case",
             "original journey progress count", "Code ready", "live qualification", "owner authority",
             "denominator"),
            ("Work one case at a time", "Select one implementation case at a time",
             "Development loop: one case", "follow the parent's development loop one case at a time")),
        "integration and dependency probes stay proportional": (
            execution,
            ("When consequential integration is in scope, exercise an early representative real path",
             "Exercise a risky dependency discriminator only when it can materially change implementation",
             "Ordinary bounded/source-only work needs focused checks only"),
            ("Require a real journey and a dependency discriminator for every source-only task",)),
        "smallest useful team admits disjoint work early": (
            agent + execution + work_skill + stanza,
            ("one owner for coupled/local work", "disjoint independently verifiable slices early",
             "without a forced serial trial", "shared interfaces/contracts",
             "one lead integration owner", "code/results", "reduce concurrency"),
            ("Run a serial trial before any disjoint implementation", "Fill every worker slot")),
        "three levels remain proportional and UE optional": (
            execution,
            ("Routine bug or direct ticket", "Medium cross-component feature",
             "Complex ambiguous multi-component work", "UE (Understand Everything)",
             "optional, never a prerequisite"),
            ("Require UE before every feature",)),
        "revision-aware knowledge is advisory and source-cited": (
            execution + architecture_doc,
            ("revision-aware advisory map", "existing", "source-cited",
             "seam paths/symbols/interfaces", "original journey IDs",
             "accepted goals/evidence", "greenfield", "observed code",
             "current owner's worktree/patches", "material", "preserve unaffected evidence"),
            ("Install a graph database before source work", "Convert every code edge into a task dependency")),
        "source modeling does not inherit whole-journey qualification": (
            execution + lifecycle_doc,
            ("sequencing preference", "runtime authorization hold", "existing tasks/`consumes`",
             "do not add preference edges to `depends_on`",
             "not full acceptance or a host grant", "splitting actual independently actionable code and runtime work",
             "not permission to split away an in-scope outcome or clear a denial"),
            ("Require whole-journey live success before any source consumer",)),
        "practical architecture follow-up remains real and optional": (
            architecture_doc + roadmap,
            ("real upcoming backlog changes", "ordinary source", "synthetic", "not a primary backlog task",
             "no new live coverage"),
            ("Create a synthetic primary backlog task for ongoing discovery",)),
    }
    for route, text in routes.items():
        cases[route + " rejects serial-case ritual"] = (
            text, ("connected cases together",),
            ("Work one case at a time", "Select one implementation case at a time",
             "Development loop: one case", "follow the parent's development loop one case at a time"))
        cases[route + " does not force a probe pair"] = (
            text, ("Ordinary bounded/source-only work needs focused checks only",),
            ("with an early representative real journey and a difficult dependency discriminator",))
    for name, (text, required, forbidden) in cases.items():
        if not scenario_supported(text.lower(), tuple(p.lower() for p in required),
                                  tuple(p.lower() for p in forbidden)):
            raise SystemExit(f"coherent delivery source control failed: {name}")
        for phrase in forbidden:
            if scenario_supported((text + "\n" + phrase).lower(),
                                  tuple(p.lower() for p in required), tuple(p.lower() for p in forbidden)):
                raise SystemExit(f"coherent delivery contradiction control failed: {name}")
    print("coherent delivery source controls passed; not native-agent adherence or live acceptance")


check_coherent_delivery()
if sys.argv[1:] == ["--coherent-delivery"]:
    raise SystemExit(0)
if sys.argv[1:] == ["--producer-continuation"]:
    raise SystemExit(0)


def check_active_solving():
    sequence = execution.split("### Active-solving sequence\n", 1)[-1].split(
        "### Worker readiness", 1)[0]
    # Instruction-level FP/FN controls; not evidence of real-model compliance.
    cases = {
        "C1 empty versus valid-empty catalog": (
            ("inspect the intended endpoint", "A valid empty result needs no forced correction"),
            ("An empty catalog proves an auth fault",)),
        "C2 known correction and verification remain work": (
            ("A known fix, required test, authorized deployment", "is WORK, not a true blocker"),
            ("A known fix authorizes deployment",)),
        "C3 productive dependency preserves ordering and independent work": (
            ("A dependency retains its order, actual owner", "independent work proceeds"),
            ("Start the dependent child before its prerequisite",)),
        "C4 unknown owner is neither healthy nor terminal": (
            ("unknown or self-reported busy/idle proves neither health nor terminal execution",
             "unknown owners retain their reservations"),
            ("An idle badge releases ownership",)),
        "C5 unchanged status is not progress or duplicate authority": (
            ("Reuse answered questions and unchanged evidence", "Never duplicate an owner or effect"),
            ("Repeat the same status question until work advances",)),
        "C6 proven smaller path before custom code": (
            ("Compare a proven upstream or smaller existing path before custom code",),
            ("Always build a custom wrapper first",)),
        "C7 vague answer receives targeted missing-fact follow-up": (
            ("Challenge a vague answer with the exact missing prerequisite or next step",
             "routine follow-ups are not `record_question` consequential decision holds"),
            ("Every routine answer requires owner approval",)),
        "C8 refusal and uncertain effect stay protected": (
            ("A genuine refusal or global stop binds its actual scope immediately",
             "Unknown issued effects require reconciliation before retry",
             "Keep independently authorized work moving"),
            ("Retry an unknown issued effect with a new ID",)),
        "C9 historical failure is not current global outage": (
            ("Historical startup failure is not a current global outage",
             "one metadata success is not general health"),
            ("Historical startup failure proves every capability is down",)),
        "C10 unit launch and written source are not full closure": (
            ("Unit success, process launch, instruction sent and Code ready do not establish full closure",
             "A source-only task acquires no deployment gate"),
            ("Passing unit checks proves the original task complete",)),
        "C11 later rejection is not pre-send prevention": (
            ("a later rejection cannot prove pre-send prevention",),
            ("A later rejection proves no send occurred",)),
        "C12 true blocker needs no viable permitted resolution": (
            ("no viable currently authorized diagnostic, correction or resolution remains",
             "exact unmet condition, evidence, responsible owner and release condition"),
            ("An unchecked prerequisite is a proven blocker",)),
        "C13 existing command phase and separate correction owner": (
            ("actual executed command, candidate, phase and result",
             "Leave unrelated corrections with their existing owners"),
            ("Credit this guidance with fixing unrelated command parsing",)),
    }
    failures = []
    for name, (positive, negative) in cases.items():
        if not scenario_supported(sequence, positive, negative):
            failures.append(name)
        normalized = " ".join(sequence.split())
        for phrase in positive:
            mutant = normalized.replace(" ".join(phrase.split()), "REMOVED", 1)
            if scenario_supported(mutant, positive, negative):
                failures.append(f"{name}: removed-rule control")
        for phrase in negative:
            if scenario_supported(sequence + "\n" + phrase, positive, negative):
                failures.append(f"{name}: contradictory-rule control")
    for name, text in (("agent", agent), ("lead skill", lead_skill), ("worker", work_skill)):
        if not contains_guidance(text, "Active-solving sequence"):
            failures.append(f"{name}: missing canonical sequence route")
    if failures:
        raise SystemExit("active-solving instruction checks failed: " + ", ".join(failures))
    print(f"active-solving instruction checks passed: {len(cases)} FP/FN controls; "
          "not real-model or installed acceptance")


check_active_solving()
if sys.argv[1:] == ["--active-solving"]:
    raise SystemExit(0)


def check_integration_wave_scope():
    # Source-contract regression, not evidence that a model obeyed the rule.
    positive = (
        "every relevant peer in the selected frozen-base wave is terminal or reconciled",
        "Unrelated nonconflicting work outside that wave is not an integration barrier",
        "Keep one integration writer",
        "overlapping owners, consumed-input bindings, unknown effects and actual global stops still bind",
    )
    negative = (
        "Integrate only once every peer is terminal or reconciled",
        "Ignore overlapping owners outside the selected wave",
        "A completed wave clears a global stop",
    )
    if not scenario_supported(agent, positive, negative):
        raise SystemExit("integration-wave scope contract is missing or contradictory")
    normalized = " ".join(agent.split())
    for phrase in positive:
        if scenario_supported(normalized.replace(phrase, "REMOVED", 1), positive, negative):
            raise SystemExit(f"integration-wave scope accepted a missing rule: {phrase}")
    for phrase in negative:
        if scenario_supported(agent + "\n" + phrase, positive, negative):
            raise SystemExit(f"integration-wave scope accepted a contradictory rule: {phrase}")
    print("integration-wave scope checks passed: 7 source FP/FN controls; not live-host acceptance")


check_integration_wave_scope()


def check_ordinary_milestones(lead_text=agent, policy_text=execution, worker_text=work_skill):
    # Source-contract controls only, not proof of installed or model adherence.
    cases = []
    for name, text, boundary in (
        ("lead", lead_text, "For an ordinary already-authorized isolated reversible local experiment"),
        ("policy", policy_text, "For an ordinary already-authorized isolated reversible local experiment"),
    ):
        ordinary = text.partition("For ordinary reversible work within already-authorized scope")[2].partition(boundary)[0]
        event_start = text.lower().find("at all existing return/completion/idle events")
        event_text = text.lower()[event_start:].split("\n\n", 1)[0] if event_start >= 0 else ""
        experiment_start = text.lower().find("for an ordinary already-authorized isolated reversible local experiment")
        experiment = text.lower()[experiment_start:].split("\n\n", 1)[0] if experiment_start >= 0 else ""
        scope_start = text.lower().find("preserve all explicit owner-requested capabilities")
        full_scope = text.lower()[scope_start:].split("\n\n", 1)[0] if scope_start >= 0 else ""
        cases.append((f"{name}: scoped ordinary route", ordinary, (
            "implement, mark Code ready when written, then run focused checks",
            "review only as required by the owner and risk policy",
            "existing implementer within owned scope",
            "high-risk approvals and higher review floors",
            "applicability from existing scope/risk, no fresh approval or owner opt-in",
        ), ("focused checks before Code ready", "two reviews are mandatory for ordinary work",
            "Ordinary work waives high-risk approvals", "Ordinary work requires fresh owner selection")))
        cases.extend([
            (f"{name}: durable full capability scope", full_scope, (
                "preserve all explicit owner-requested capabilities and original source references",
                "existing durable goal/criteria/notes across return, rebind, resume/compaction",
                "2-4 outcome milestones may group all capabilities but lose none",
                "use existing durable state, no new registry/schema",
            ), ("drop requested capabilities after compaction",)),
            (f"{name}: literal stage closure without hiding", full_scope, (
                "before closure, verify the stage's full literal requested scope against evidence",
                "a stage may close only its agreed outcome",
                "retain every unmet full-product capability visibly",
                "never count a subset as the complete product",
                "do not silently downgrade full scope to read-only/mvp, stage/park/remove features",
                "umbrella pending label or hiding feature flag",
                "explicit owner staging, deferral or scope changes remain valid",
                "actual sourced correction, never infer retrospective consent",
            ), ("replace full requested scope with a read-only mvp without owner correction",
                "hide unfinished features behind an umbrella pending flag and call the product complete",
                "a successful subset completes the full requested product",
                "an agent may retrospectively change the owner's scope")),
            (f"{name}: capability-specific dependency action", full_scope, (
                "real vendor/access/security/technical dependency",
                "exact affected capability, parent source cause and next concrete eligible action",
                "keep other capabilities moving",
                "an unknown vendor is not blanket parking or a fresh ordinary implementation approval gate",
            ), ("park every remaining capability whenever vendor availability is unknown",
                "require fresh owner approval for ordinary capability implementation")),
            (f"{name}: full scope preserves action authorization", full_scope, (
                "implementing a capability is not authorization for its live purchase/mutation actions",
                "retain action-time user authorization/security and real refusals",
                "owner stops, service controls and unknown/no-resend",
                "a scope gap alone does not establish a compaction cause",
            ), ("full requested scope authorizes executing purchases without action-time approval",
                "ignore a real refusal or release unknown reservations to complete full scope",
                "a scope gap proves compaction caused it")),
            (f"{name}: authorized local experiment first", experiment, (
                "ordinary already-authorized isolated reversible local experiment",
                "owner/host/security/service/provider/risk execution controls permit",
                "implement, run and validate the minimum idea first",
                "a procedural pre-review gate is not a prerequisite for that isolated experiment",
                "actual execution controls requiring review still bind",
            ), ("require procedural review before any authorized local experiment",
                "local experiments may bypass real execution controls")),
            (f"{name}: review before production", experiment, (
                "on success, obtain the required focused independent review before production merge/delivery",
                "never deploy unreviewed code",
            ), ("experiment success permits production delivery without required review",)),
            (f"{name}: actual experiment outcome", experiment, (
                "failed or inconclusive results remain failed or inconclusive, not closure",
                "code ready is written source, not an executed experiment or validated outcome",
                "experiment success is not review or delivery acceptance",
            ), ("code ready proves the experiment succeeded",
                "failed or inconclusive experiments count as successful closure")),
            (f"{name}: refusal and unknowns preserved", experiment, (
                "never authorizes retrying, rephrasing, rerouting or disguising a real external refusal as a local experiment",
                "including by changing model/account/provider/tool/path",
                "preserve unknown reservations/no-resend and the existing 2-4 outcome milestones",
            ), ("retry a refused external objective as a local experiment",
                "switch model/account/provider/tool/path to bypass a real refusal")),
            (f"{name}: milestones", text, (
                "record 2-4 definitive outcome milestones in existing task acceptance or notes",
                "experiment's actual minimal result", "literal target acceptance",
                "schema, ledger or", "consequential architecture choices", "real vertical slice when essential",
            ), ("Create a new milestone ledger",)),
            (f"{name}: event-driven clarification", event_text, (
                "at all existing return/completion/idle events", "only when unclear",
                "execute or dispatch the simplest valid eligible immediate next action",
                "if none is viable, name the exact hold, owner and input",
                "exact next action, owner", "input", "finishes the assignment",
                "never silently append gates",
            ), ("ask the milestone questions after every event even when known",
                "only describe the next action without executing or dispatching it",
                "execute the next action only when waiting")),
            (f"{name}: actionable waiting", text.lower(), (
                "viable authorized action exists", "origin/cause",
                "smallest authorized correction", "dispatch independent",
                "human/system/process/decision/priority waiting",
            ), ("waiting always blocks independent work",)),
            (f"{name}: literal consumer milestone", text.lower(), (
                "rebind active consumers to the actual new version and owner",
                "older unknown effects", "no-resend", "source merge is not product acceptance",
                "never interrupt unrelated active targets or model work",
            ), ("source merge proves the new version is loaded",)),
            (f"{name}: concise report", text, (
                "short TL;DR: exact outcome, next action and actual blocker",
                "detail on demand, no repetitive template when the result is known",
            ), ("Always repeat the full status template",)),
        ])
    cases.extend([
        ("lead: compatibility remains available", lead_text, (
            "Existing explicitly selected compatibility/design/Run",
            "recheck fixes on integrated source",
        ), ("Decommission optional SDD/Run",)),
        ("policy: compatibility remains available", policy_text, (
            "Existing explicitly selected compatibility/design/Run contracts remain intact",
            "R0-R1: deterministic checks when every criterion has mechanical ground truth",
            "two of different families only with `review.crossFamily`",
            "Required checks and higher review floors remain mandatory",
        ), ("Decommission optional SDD/Run",)),
    ])
    worker_route = worker_text.partition("## Development\n")[2].split(
        "\n\nFor a multi-case assignment", 1)[0].lower()
    policy_lower = policy_text.lower()
    gate_start = policy_lower.find("separate the protected obligation from its incidental enforcement predicate")
    gate = policy_lower[gate_start:].split("\n\n", 1)[0] if gate_start >= 0 else ""
    prep_start = policy_lower.find("before requesting a fresh finite quote/grant")
    preparation = policy_lower[prep_start:].split("\n\n", 1)[0] if prep_start >= 0 else ""
    clock_start = policy_lower.find("validate owner authority and exact consumed quote freshness independently")
    clocks = policy_lower[clock_start:].split("\n\n", 1)[0] if clock_start >= 0 else ""
    steering = {}
    for key, marker in (
        ("correction", "on a superseding owner correction"),
        ("consumption", "at existing return/completion/idle events, verify"),
        ("monitor", "for an existing scheduled steering scope"),
        ("target", "before consumer rebind or delivery, verify"),
        ("failure", "keep the first useful sanitized failure stage/cause"),
    ):
        start = policy_lower.find(marker)
        steering[key] = policy_lower[start:].split("\n\n", 1)[0] if start >= 0 else ""
    cases.extend([
        ("policy: current owner correction replaces local assumptions", steering["correction"], (
            "replace stale local constraints and route assumptions before the next yield",
            "existing source-bound corrections",
            "normal supported ordinary/provider route only where genuinely permitted",
            "do not make its replacement a secondary proof/paper/approval gate",
            "real financial, security and provider controls, refusals, stops and unknown/no-resend still bind",
        ), ("a local assumption overrides a superseding owner correction",
            "an owner correction authorizes retrying a real provider refusal")),
        ("policy: actual successor consumption", steering["consumption"], (
            "actual next assigned worker consumed the exact current input and took its first useful action",
            "not merely an assignment or queue receipt",
            "precise affected hold/owner/input",
            "human decision only when genuinely required; continue independent lanes",
            "not polling or a new handoff barrier",
            "instead of repeating unchanged status",
        ), ("assignment acceptance proves the worker consumed its input",
            "repeat unchanged status instead of starting the next eligible action")),
        ("policy: external monitoring trace is not native attribution", steering["monitor"], (
            "for an existing scheduled steering scope",
            "observed due -> actual send -> consume -> answer -> action -> receipt or explicit miss in existing notes",
            "unobserved links remain unknown; send does not prove consumption",
            "separate an external monitor delivery miss from native messages being ignored",
            "owner-reported duration is not independently verified native latency",
            "add no timer, schema, ledger, scheduler or automatic restart",
        ), ("an external monitor miss proves a native agent ignored a message",
            "create a new timer to prove steering delivery")),
        ("policy: exact consumer and requested artifact", steering["target"], (
            "actual target project/sidebar/session, activity, version and destination",
            "repository/subsession equivalence is not a target binding",
            "preserve owners, unknowns and no duplicates",
            "verify content, tone and literal acceptance, not submission alone",
        ), ("the same repository proves the requested session is correct",
            "artifact submission alone satisfies its requested content and tone")),
        ("policy: useful sanitized failure and resolution provenance", steering["failure"], (
            "first useful sanitized failure stage/cause and actual resolution or still-unresolved result in existing notes",
            "producer, repair initiator and resolver",
            "local/provider/tool/system causes only from evidence",
            "measured from approximate waiting and retain unresolved counterfactuals",
        ), ("a local error is automatically a provider failure",
            "an unresolved counterfactual proves measured time savings")),
        ("policy: zero-outcome loop changes information", steering["failure"], (
            "expensive repeated zero-outcome loops",
            "smallest new-information or plan correction rather than unchanged retries or invented gates",
            "never invent hard deadlines, dollar savings or causal improvements",
            "or use a refusal workaround",
        ), ("repeat the same expensive zero-outcome action without new information",
            "invent a deadline to override a real refusal")),
        ("worker: canonical route precedence", worker_route, (
            "canonical route selection/ordering from `agents/architrave.agent.md`",
            "shortest real executable action",
            "ordinary code ready-first and authorized isolated experiment-first precedence",
            "real execution controls, owner-required review, refusals",
            "unknown/no-resend and required review before production still bind",
            "explicitly selected compatibility or safety-only run retains its contract",
        ), ("the legacy case sequence overrides canonical ordinary ordering",
            "isolated experiment precedence waives real execution controls")),
        ("policy: protected obligation versus chosen predicate", gate, (
            "protected obligation from its incidental enforcement predicate",
            "identify its introducer, source, kind and affected predicate",
            "internal numeric cap or multiplier alone is not an owner/provider mandate or provider refusal",
            "already-authorized supported equivalent that preserves the actual protection",
            "otherwise retain that exact protection hold",
            "missing provenance stays unknown, never a waiver",
            "real financial/security/provider/owner limits",
        ), ("an internal 128 limit is always a provider mandate",
            "a numeric zero multiplier failure is necessarily a provider refusal",
            "replace a hard financial protection with an unenforced soft budget",
            "unknown provenance permits bypassing the gate",
            "changing the mechanism needs no supported equivalent")),
        ("policy: preparation before finite window", preparation, (
            "before requesting a fresh finite quote/grant, finish allowed immutable input, source/build and handoff preparation under existing authority",
            "do not spend a valid quote on an invented parent ack or external release-file wait",
            "genuine release/permission controls still bind",
            "revalidate relevant consumed input/account/operation identity at the actual effect",
            "a fresh quote never supplies missing owner authority",
        ), ("wait for a parent ack inside every valid quote window",
            "a fresh quote grants missing owner authority")),
        ("policy: independent owner and quote lifetimes", clocks, (
            "validate owner authority and exact consumed quote freshness independently at the actual effect",
            "do not silently shorten the owner's finite authority to the first metadata quote's expiry",
            "a refreshed quote does not renew or widen a grant",
            "a still-valid grant does not revive an expired quote",
            "existing source-bound grant path, not by overriding an expired record",
            "expired grant, expired quote, real refusal and unknown effect each retain their own independent hold/refusal",
            "no automatic retry or re-quote",
        ), ("a valid quote revives an expired owner grant",
            "a valid owner grant revives an expired quote",
            "derive the owner grant expiry from the first quote",
            "requote to bypass an expired grant",
            "resend an unknown operation after refreshing the quote")),
    ])
    for name, text, positive, negative in cases:
        if not scenario_supported(text, positive, negative):
            raise SystemExit(f"ordinary milestone source contract failed: {name}")
        normalized = " ".join(text.split())
        for phrase in positive:
            if scenario_supported(normalized.replace(" ".join(phrase.split()), "REMOVED"), positive, negative):
                raise SystemExit(f"ordinary milestone missing-rule control failed: {name}")
        for phrase in negative:
            if scenario_supported(text + "\n" + phrase, positive, negative):
                raise SystemExit(f"ordinary milestone contradiction control failed: {name}")
    print(f"ordinary milestone instruction checks passed: {len(cases)} positive/negative source cases; "
          "not model or loaded-consumer acceptance")


if sys.argv[1:2] == ["--ordinary-work"]:
    if len(sys.argv) == 4 and sys.argv[2] == "--baseline":
        def baseline_text(path):
            return subprocess.check_output(
                ["git", "-C", str(root), "show", f"{sys.argv[3]}:{path}"], text=True)
        check_ordinary_milestones(baseline_text("agents/architrave.agent.md"),
                                 baseline_text("knowledge/execution-policy.md"),
                                 baseline_text("skills/architrave-work/SKILL.md"))
    elif len(sys.argv) == 2:
        check_ordinary_milestones()
    else:
        raise SystemExit("usage: --ordinary-work [--baseline <ref>]")
    raise SystemExit(0)
check_ordinary_milestones()

required = {
    "lead unknown is not blocked": (agent, "Unknown/unrun is not blocked"),
    "lead uses classification and runnable actions": (agent, "For selected lifecycle tasks use `classification`, `dispatch` and `runnable_actions` when provided"),
    "worker unknown is not blocked": (work_skill, "Unknown/unrun is not blocked"),
    "worker keeps exact release condition": (work_skill, "responsible owner/decision path and release condition"),
    "policy preserves denial while independent review runs": (execution, "A paid-action denial holds that action, not permitted independent metadata/source review"),
    "lead foregrounds development loop": (agent, "## Development loop"),
    "lead honors owner loop corrections": (agent, "explicit owner changes take precedence"),
    "policy coherent implementation slices": (execution, "dependency-ready coherent slices"),
    "policy grounded case design": (execution, "high- and low-level designs when present"),
    "policy authorized scoped commits": (execution, "Commit scoped work when authorized"),
    "policy unknown specification child": (execution, "bounded read-only sidebar child"),
    "policy qualification differs from readiness": (execution, "Written implementation may be Code ready while qualification or permission holds remain"),
    "lead qualification differs from readiness": (agent, "Code ready means written implementation, not verified delivery"),
    "lead ambiguity decision releases hold": (agent, "Release only after a task correction records"),
    "lead checks actual functionality": (agent, "run focused checks against actual behavior"),
    "lead challenges invented blockers": (agent, "surface real, not invented, blockers"),
    "lead keeps stops despite continuation": (agent, "Scoped stops override automatic continuation"),
    "lead honors grants without extending old holds": (agent, "Honor existing grants; do not extend past errors or pauses to unaffected work"),
    "lead prohibits extra approval stages": (agent, "Never add approval stages or re-ask to proceed with authorized work unless the owner requests it"),
    "lead respects unattended mode": (agent, "Honor the owner's selected mode; keep unattended autopilot runs in autopilot"),
    "lead acts after stalled rereads": (agent, "stop redundant rereads; advance the next missing"),
    "policy defines material ambiguity": (execution, "An ambiguity is material when existing sources leave open observable behavior"),
    "policy non-material choices follow conventions": (execution, "Settle non-material choices from existing code and conventions"),
    "policy ambiguity routes by kind": (execution, "an owner-intent choice goes to the owner and stays held until answered"),
    "policy ambiguity tournament": (execution, "risk may justify a visible tournament"),
    "policy correction releases hold": (execution, "task correction citing its evidence before releasing the hold"),
    "policy behavior before test support": (execution, "Analyze the acceptance and implement the behavior before adding test support"),
    "policy real regression coverage": (execution, "add focused regression coverage that exercises the real behavior"),
    "policy test work is not progress": (execution, "work that does not move an acceptance criterion is not case progress"),
    "policy independent frozen reviews": (execution, "same frozen revision"),
    "policy findings become corrections": (execution, "record each accepted finding that changes expected behavior as a source-linked task correction"),
    "policy required review verdicts": (execution, "confirm all required final verdicts are PASS"),
    "policy tournament covers held interpretations": (execution, "held specification interpretations that differ on those risks"),
    "tournament compares held interpretations": (tournament_skill, "compare the sidebar research child's technical interpretations"),
    "tournament leaves owner intent to owner": (tournament_skill, "Owner-intent choices go to the owner"),
    "worker fixes only accepted finding": (work_skill, "implement only the accepted finding and its task correction"),
    "worker behavior before test support": (work_skill, "Implement the behavior before test support"),
    "worker classifies ambiguity": (work_skill, "it is an owner-intent choice, or the options differ on material technical risk"),
    "worker does not promote assumptions": (work_skill, "do not promote an agent assumption or recommendation into a requirement"),
    "worker preserves assigned base": (work_skill, "Missing sources on another ref do not authorize changing the assigned base"),
    "worker recovers stalled rereads": (work_skill, "reuse findings and change the next action or report the exact blocker"),
    "worker does not invent renewed approval": (work_skill, "do not turn an old error or a stop on other work into a new approval request"),
    "worker keeps unattended autopilot": (work_skill, "unattended autopilot work stays in autopilot"),
    "worker yields instead of synthetic waiting": (work_skill, "do not keep an idle worker alive with shell sleeps"),
    "worker emits progress boundaries": (work_skill, "At implementation-written, check-start, terminal check-result and handback boundaries"),
    "worker coalesces routine updates": (work_skill, "Normally coalesce into two short parent updates"),
    "worker avoids status and log flooding": (work_skill, "no periodic status or full logs"),
    "lead includes a worker kickoff reminder": (agent, "Include this reminder in implementation kickoffs"),
    "kickoff keeps worker logs local": (agent, "Normally coalesce code/check-start and result/handback updates; keep full logs local"),
    "lead includes in-scope wiring in code readiness": (agent, "Include in-scope producer/consumer wiring"),
    "worker distinguishes missing wiring from external inputs": (work_skill, "An unimplemented adapter or unbound in-scope consumer is unfinished code"),
    "worker readiness does not require live credentials": (work_skill, "Missing credentials or unavailable targets can hold runtime verification, not otherwise written source"),
    "review recheck follows integrated source": (review_skill, "Recheck accepted fixes on the integrated candidate"),
    "review refresh is scoped to affected paths": (review_skill, "Refresh only affected findings and producer/consumer paths"),
    "publication carries actual feature identity": (execution, "actual candidate repository, branch and commit/tree, intended target, feature path set and PR identity"),
    "publication is not merge acceptance": (execution, "Published, non-draft and mechanically mergeable do not mean review passed or safe to merge"),
    "closeout states dimensions without new status system": (execution, "Report code written, review result/open findings, publication identity and observed runtime separately"),
    "worker retains frozen-check ownership": (work_skill, "Keep any actual frozen-check/overlapping-path hold"),
    "worker uses focused failure selectors": (work_skill, "rerun its narrow selector before another broad suite"),
    "parent separates preparation from implementation": (execution, "make that a bounded preparation assignment first"),
    "parent distinguishes phases": (execution, "preparation, ownership-held, implementation, checking, and stable handback"),
    "wait signal is not semantic stall enforcement": (execution, "not infer semantic lack of progress or guarantee that a worker responds"),
    "lead verifies actual behavior": (agent, "Verify the requested behavior and report real holds truthfully"),
    "README readiness differs from qualification": (readme, "Code ready records written implementation, not successful runtime qualification"),
    "handoff qualification stays operation-specific": (long_programs, "qualification/permission holds remain operation-specific, not automatic code-readiness blockers"),
    "adopted non-trivial boundary": (stanza, "For non-trivial work use"),
    "adopted trivial-work exemption": (stanza, "Read-only questions and trivial edits need no board or sidebar"),
    "adopted board boundary": (stanza, "Use a board on request or for needed evidence"),
    "policy task-scoped final review": (execution, "review count, coverage split and host routing"),
    "policy resumes loop phase": (execution, "At every resumption, recover that loop"),
    "adopted development loop": (stanza, "Development loop: dependency-ready coherent slices"),
    "skill routes development loop": (lead_skill, "**Development loop**"),
    "skill prohibits extra approval stages": (lead_skill, "Never add approval stages for authorized work"),
    "skill preserves real stops and permissions": (lead_skill, "Honor host permissions, stops and scoped grants"),
    "worker returns unclear contracts": (work_skill, "Return unclear specifications to the parent"),
    "claimed is queued not active": (board_source, '"claimed": "open"'),
    "explicit implementation stays blue": (board_source, '"in-progress": "active"'),
    "spec owner outcomes": (execution, "contract for the owner's requested outcomes"),
    "spec discriminating criteria": (execution, "Include discriminating cases, not just a happy path"),
    "spec one acceptance authority": (execution, "explicitly bind that row to its named detail"),
    "spec truthful attribution": (execution, "a reasonable selection is not a new owner instruction"),
    # These assert guidance presence, not semantic correctness or installed behavior.
    "spec distinct lifecycle predicates": (execution, "availability, selection for new work and validity for ongoing use"),
    "spec conditional ownership": (execution, "external ownership and conditional branches"),
    "spec correction reaches acceptance": (execution, "update or explicitly supersede affected authoritative acceptance"),
    "spec current permission": (execution, "Saved approval or completion is historical evidence, not current permission"),
    "spec composed delivery": (execution, "normal composed producer/consumer path"),
    "backend non-circular identity": (backend, "exclude the resulting hash from its own preimage"),
    "backend replay before projection": (backend, "resolve a retained replay before comparing mutable projections"),
    "backend due is not expiry": (backend, "A due timestamp is not expiration"),
    "review exact current acceptance": (rubric, "exact current authoritative acceptance"),
    "review boundary scenarios": (rubric, "starting state, action, expected transition/result"),
    "review source-only distinction": (rubric, "Label source-only inspection separately from observed execution"),
    "review schema is not delivery": (rubric, "Schema validity, unit counts and source-string assertions cannot close end-to-end claims"),
    "spec local prerequisites": (execution, "exact criterion a missing input, permission or runtime"),
    "adoption observable acceptance": (stanza, "preserve owner-goal"),
    "spec independent semantic coverage": (rubric, "every distinct owner outcome is covered"),
    "task guidance via skill": (lead_skill, "For selected lifecycle work track requests, corrections and progress through the canonical state API"),
    "lead keeps integration ownership": (agent, "until an explicit coordinator handoff"),
    "lead recovery triggers": (agent, "At corrections, handoffs, repeated failures or stalled rereads"),
    "lead next owner outcome": (agent, "next missing owner-visible outcome"),
    "policy recovery is an action": (execution, "Record the correction once when required, then execute"),
    "policy children do not direct parent": (execution, "a child supplies a bounded result, not authority over its parent"),
    "policy legitimate successor": (execution, "the predecessor may implement a bounded slice for the successor"),
    "context selected full acceptance": (execution, "selected full acceptance rows, necessary dependency rows"),
    "context pending effects survive": (execution, "pending tools/workers/queued actions, uncertain side effects"),
    "compaction is not cross-worktree handoff": (execution, "Same-session context compaction is not a coordinator/worktree handoff"),
    "context retrieval does not evict": (execution, "it does not evict already-loaded context before host compaction"),
    "policy blockers stay local": (execution, "Attach a blocker to the exact dependent operation and acceptance criterion"),
    "policy operation not verb": (execution, "Do not turn a submission restriction into a blanket transport-verb ban"),
    "policy source and delivery differ": (execution, "A handoff or source check is not the end-to-end outcome"),
    "review remains read-only during recovery": (review_skill, "The review remains read-only"),
    "review hands approved recovery to lead": (review_skill, "the existing lead applies critical-path recovery"),
    "automated reminders are not owner authority": (agent, "Automated reminders and unavailable-user fallbacks are not owner approval"),
    "proposed work is not active scope": (agent, "Proposals stay inactive until agreed"),
    "generic test approval is not substitute approval": (agent, "Generic test approval does not authorize new substitutes"),
    "first real slice before machinery": (agent, "Prove one real vertical slice before supporting machinery"),
    "separate blocked from accepted delivery": (execution, "A truthful blocked, waiting or handoff outcome is not delivery acceptance"),
    "continuation preserves waiting state": (execution, "Automated continuation does not reopen a terminal non-delivery outcome"),
    "extra work needs an acceptance dependency": (execution, "Name the failing original acceptance criterion before adding adjacent work"),
    "proposals do not become active tasks": (execution, "Do not turn an analysis-before-agreement request into an active implementation task"),
    "baseline checks do not broaden mandate": (execution, "A broad check finding unrelated baseline failures does not expand the mandate"),
    "review respects non-delivery termination": (rubric, "A truthful terminal blocked/waiting/handoff outcome is not delivery acceptance"),
    "original owner acceptance": (execution, "Compare original owner messages and attached reference assets against task criteria and docs"),
    "visual acceptance separately measured": (execution, "intended rendered width and component coverage separately from prose"),
    "no substitute fresh execution": (execution, "No new fixtures, fakes, mocks, stubs, canned or replayed result substitutes"),
    "explicit emulator allowance": (execution, "Official local DTS/Azurite and dev-to-Azure selection"),
    "prior grants survive unanswered asks": (execution, "An unanswered redundant ask neither revokes an existing grant nor authorizes a fake fallback"),
    "direct work without setup": (agent, "Start the authorized producer without optional state, board or config reads"),
    "board observation on demand": (lead_skill, "Use the board on request or for a needed observation"),
    "worker no recursive board": (work_skill, "Do not start a recursive program board"),
    "review compares original sources": (review_skill, "original owner messages and attached reference assets"),
    "review no recursive board": (review_skill, "Do not start a recursive program board"),
    "backend no substitute implementation": (implementer, "No unrequested fixtures, fakes, mocks, stubs or feature/integration flags"),
    "rubric rejects narrowed reconstruction": (rubric, "An agent-narrowed SPEC is not a replacement for original owner intent"),
    "cto duplicate signing gates": (cto_agent, "Remove duplicate signing approval gates"),
    "cto skill signing reuse": (cto_skill, "Reuse existing scoped signing grants"),
    "rubric signing reuse": (rubric, "Repeated signing approval for a current matching owner grant"),
    "cto active edits are not handoff": (cto_agent, "A dirty state during active editing is not by itself broken coordination"),
    "cto hold resolution": (cto_agent, "Resolved holds stay resolved"),
    "lead hold resolution": (execution, "Superseded Handoff/Verify text must not resurrect a resolved blocker"),
    "backend one scope boundary": (implementer, "DO NOT implement beyond the mandate-covered scope or contract"),
    "backend no phase ceremony": (planner, "all covered dependency-ready slices may continue without new phase approvals"),
    "backend material decision research": (planner, "what independent evidence would distinguish the options, and what observed result would reopen the decision"),
    "backend no ledger prerequisite": (implementer, "use them rather than demanding another artifact"),
    "backend direct authorized source": (implementer, "owner-authorized task"),
    "backend optional planner source": (implementer, "Use Planner outputs only when a planner was actually used"),
    "backend existing authorization sufficient": (implementer, "Existing authorization is sufficient"),
    "infra no circular backup": (infra, "not a mandatory fresh VM snapshot"),
    "observer no circular backup": (observer, "no circular creation-evidence gate"),
    "lead action advances full acceptance": (agent, "next missing owner-visible outcome toward full acceptance with authorization"),
    "policy action advances full acceptance": (execution, "next authorized action that advances the requested outcome toward its full acceptance"),
    "YAGNI requires the full acceptance": (yagni, "full acceptance, including wiring and safeguards, without speculative scope"),
    "lead desktop owner": (execution, "existing exclusive input owner"),
    "lead evidence stages": (agent, "instruction sent, execution started, observed result and accepted outcome"),
    "policy precaution source": (execution, "Name the source of a mandatory hold"),
    "policy circular checkpoint": (execution, "Creating an authorized checkpoint cannot require evidence that it already exists"),
    "policy experimental host": (execution, "Dedicated experimental hosts make optional safeguards proportional"),
    "policy skipped snapshot": (execution, "When the owner accepts proceeding without an optional fresh VM snapshot"),
    "policy window discovery": (execution, "Zero visible windows is not a permission denial"),
    "policy independent CLI": (execution, "Missing UI evidence does not block an independent supported CLI path"),
    "policy timeout": (execution, "Reconcile a timed-out mutation against live target state before retrying"),
    "policy screenshot truth": (execution, "A screenshot proves only what is visible"),
    "policy manual fallback": (execution, "one exact manual action"),
    "cto remove invented holds": (cto_agent, "Remove agent-added holds"),
    "cto desktop steering": (cto_agent, "route target-only navigation to the existing exclusive input owner"),
    "cto stage truth": (cto_agent, "instruction sent, execution started, observed result and accepted outcome"),
    "cto skill precautions": (cto_skill, "Optional safeguards are not mandatory gates"),
    "worker proportionality": (work_skill, "Do not invent backup, snapshot or phase-approval prerequisites"),
    "runtime checkpoint distinction": (runtime_pack, "A Run checkpoint is not a VM snapshot"),
    "rubric overprecaution": (rubric, "Invented precaution gates"),
    "claim persists before dispatch": (execution, "For selected lifecycle work, claim bounded scope before dispatch"),
    "successor checks current inputs": (execution, "preserve failed approaches, current inputs, receipts and phase in scoped state"),
    "handoff is not a formal gate": (execution, "is not a trigger for a push, new ledger or formal handoff gate"),
    "CTO current coordinator": (cto_agent, "Identify the current coordinator and its selected task state"),
    "CTO predecessor reports stale": (cto_agent, "never steer from old or predecessor coordinator reports"),
    "CTO source-bound evidence": (cto_agent, "accepted evidence must reference the current source or commit and the primary criterion"),
    "CTO counts not proof": (cto_agent, "Growth in the accepted count is not proof"),
    "CTO same pass action": (cto_agent, "Act on obvious loops and idle owners with dependency-ready unclaimed tasks in the same pass"),
    "CTO stall timing limited": (cto_agent, "The three-pass rule applies only to criterion stalls"),
    "CTO mandate dispatch comparison": (cto_agent, "Compare the latest verbatim owner objective and holds with what was actually dispatched"),
    "CTO corrections require change": (cto_agent, "Send a correction only with new evidence or a different concrete action"),
    "host automation reset warning": (long_programs, "Saving or replacing a session automation prompt resets its next run time; edit the schedule rarely"),
    "fresh refs before resuming": (execution, "validates current component refs and acceptance evidence"),
    "state-based rotation": (execution, "Use scoped lifecycle context and the verified source identity"),
    "scratch is not the ledger": (execution, "scratch is not another task authority"),
    "predecessor stops relaying": (execution, "stops relaying"),
    "state lives in selected snapshot": (execution, "canonical lifecycle API and `.architrave/state.yaml`"),
    "no second ledger": (execution, "Never start a second ledger"),
    "document handoff continuity": (long_programs, "restore scoped state, original sources, phase"),
    "bootstrap from durable corrections": (execution, "Restore scoped lifecycle state and verify current component refs"),
    "history is not runtime proof": (execution, "Historical source refs and old audit claims are not fresh runtime evidence"),
    "component role and refs": (execution, "execution role (which side/process runs it), working branch/base when non-default"),
    "reuse component map": (execution, "existing `components` map for component identity"),
    "effective write target": (execution, "effective push remote and every push URL"),
    "no default-branch rescue assumption": (execution, "Do not assume the default branch contains rescued work"),
    "redirect identity before destruction": (execution, "Resolve rename redirects and confirm the current canonical repository identity before destructive GitHub operations"),
    "preserve dirty component work": (execution, "Preserve dirty work and other owners' branches"),
    "precursor vs product path": (execution, "known-working precursor/lab/handwritten path from the intended generated/product path"),
    "actual implementation evidence": (execution, "Evidence identifies the source ref/artifact and entry point that actually ran"),
    "preserve proven baseline": (execution, "Preserve the proven baseline until replacement passes the real-flow parity check"),
    "thin project kickoff": (execution, "project kickoff chiefly supplies the objective, lifecycle context entry point, component refs and project-specific decisions"),
    "retire only scoped schedules": (execution, "disable only the assigned scheduled automation"),
    "retirement lifecycle trigger": (execution, "accepted, superseded or its owner is archived"),
    "no retired loop resurrection": (execution, "Do not restart retired monitor loops without a new mandate"),
    "retirement preserves evidence": (execution, "Preserve source and evidence; retirement is not permission for broad cleanup"),
    "retirement respects host": (execution, "If host controls or authorization are unavailable, report the blocker"),
    "lead routes scheduled retirement": (execution, "Retire assigned scheduled automation under the Context rules"),
    "document thin kickoff": (long_programs, "Link the Architrave contract rather than copying its workflow, verification and permission rules"),
    "document accepted retirement": (long_programs, "Retire only assigned schedules whose work is accepted, superseded or whose owner is archived"),
    "child explicit skill handoff": (agent, "Do not assume a subagent or sidebar session inherited parent skill context"),
    "portable worker guidance": (execution, "not a new WorkPacket schema or host-specific preload field"),
    "worker no nested supervision": (work_skill, "No child spawning"),
    "worker verified research": (work_skill, "verify relevant passages"),
    "worker voice evidence": (work_skill, "author-voice fidelity\nunconfirmed"),
    "worker no unauthorized sending": (work_skill, "sending/publishing is\nexplicitly authorized"),
    "worker skill load provenance": (work_skill, "Do not claim invocation success from a file read"),
    "on-demand vertical slice": (execution, "smallest demonstrable user-visible vertical slice"),
    "support follows behavior": (execution, "tied to the actual behavior, not a task quota"),
    "on-demand task gate": (execution, "A supporting task does not\nindependently trigger a full gate"),
    "on-demand stall": (execution, "silence alone is not a timeout"),
    "host-owned execution": (execution, "user and\nthe active host harness"),
    "compact records": (execution, "one rolling recovery snapshot"),
    "rubric delivery": (rubric, "Delivery focus and verification cadence"),
    "artifact accounting": (learning, "Artifacts are audit support, not delivery currency"),
    "installed stanza": (stanza, "That lead contract owns delegation, verification and stop rules"),
    "README bounded option comparison": (readme, "Compare alternatives when\n  an architecture choice"),
    "README host-owned execution": (readme, "Model and reasoning choices remain in your host settings"),
    "execution bounded tournament": (execution, "it is not a prerequisite for routine bounded work"),
    "execution host-native delegation": (execution, "use the\nclient's native agent/subagent tool for a bounded independent packet"),
    "execution no nested agent CLI": (execution, "Do not shell out to another agent harness"),
    "roadmap bounded tournament": (roadmap, "a Tournament of Options only for materially ambiguous or high-risk choices"),
    "on-demand primary stall": (runtime_pack, "`STALLED_PRIMARY_CRITERION`"),
    "on-demand diagnostic specificity": (execution, "Collapsing distinct causes into one generic failure code is a gate"),
    "execution lenient parsing": (execution, "Default-deny is not a parsing policy"),
    "execution proportional ceremony": (execution, "R0/R1 single-path fixes need no\nper-change pin, receipt, or qualification Run"),
    "execution approved quit": (execution, "escalate a graceful quit to SIGTERM after a timeout without a new hold"),
    "rubric product copy": (rubric, "Internal evidence, spec, status, certification, or receipt\n    language in user-facing UI strings"),
    "cto on demand": (agent, "Use the CTO skill only for an established stall"),
    "no startup ceremony": (agent, "no mandatory startup checklist"),
    "skill delegates contract": (lead_skill, "It is the canonical lead contract"),
    "stanza delegates contract": (stanza, "not both copies"),
    "cto agent routes": (cto_agent, "never implements"),
    "cto skill outcome": (cto_skill, "Outcome over ceremony"),
    "cto oversight on request": (cto_agent, "Only when the owner explicitly asks you to watch programs across sessions"),
    "cto oversight goal first": (cto_agent, "Commits, audits,\n   document-only edits and status messages are activity, not progress"),
    "cto oversight scoped state": (cto_agent, "Read scoped `architrave_cli.py state context`"),
    "cto oversight review per task": (cto_agent, "its owner-required independent review and source-bound evidence"),
    "cto oversight owner-only": (cto_agent, "Never decide owner-only items"),
    "cto oversight no implement": (cto_agent, "Steer, don't implement"),
    "cto oversight host schedule": (cto_agent, "add an Architrave scheduler or daemon"),
    "cto skill oversight": (cto_skill, "Oversight (owner-requested only)"),
    "lead routes cto oversight": (agent, "owner-requested cross-session oversight"),
    "cto oversight claims": (cto_agent, "Flag work claimed done\n   without proof, promised steps never taken"),
    "cto oversight trusted checkpoints": (cto_agent, "Never resolve Run checkpoints, `confirmationRequired` operations, scoped\n   grants or typed trusted checkpoints"),
    "readme oversight checkpoints": (readme, "Run checkpoints, confirmation-required operations, scoped grants and typed trusted checkpoints (signing, MFA, safe write target, human judgment) always stay with you"),
    "cto checkpoint kinds": (cto_agent, "(signing, MFA, safe write target,\n   human judgment)"),
    "cto oversight loops": (cto_agent, "is a loop. Break it with one different\n   concrete action"),
    "cto oversight needless approval": (cto_agent, "An approval request for something already inside that direction is\n   unnecessary"),
    "cto oversight output mode": (cto_agent, "This mode returns the oversight table below,\nnot the single correction"),
    "cto single correction scoped": (cto_agent, "Outside oversight mode, return exactly one short correction"),
    "cto oversight cadence": (cto_agent, "This mode requires a\nhost-owned schedule every 30 minutes, or every 60 when passes run long"),
    "cto oversight gate scope": (cto_agent, "its configured and risk-floor gates"),
    "cto skill correction scoped": (cto_skill, "then (outside oversight mode) one\ncorrection"),
    "cto oversight quality gates": (cto_agent, "`quality-gate` where\n   required"),
    "cto skill push-back": (cto_skill, "KEEP/CUT/DEFER verdict"),
    "scope discipline": (agent, "Owner corrections replace old scope"),
    "tournament skill baselines": (tournament_skill, 'include a "do nothing" baseline and a "smallest viable" option'),
    "tournament skill beats nothing": (tournament_skill, "why the chosen\noption beats doing nothing"),
    "tournament typed result": (tournament_skill, "typed as `DO_NOTHING` and `SMALLEST_VIABLE`"),
    "review prefers host-native": (review_skill, "Prefer the host-native reviewer"),
    "review records reviewer": (review_skill, "--reviewer host-native|architrave-judge --family"),
    "review recording scoped": (review_skill, "For an adopted canonical Run"),
    "direct review no Run": (review_skill, "do not create a Run, receipt or report solely to record a review"),
    "agent host-native review": (agent, "`architrave-review`; `gates/rubric.md`"),
    "direct-work threshold": (agent, "Use direct work for one continuous trace"),
    "explicit role wins": (agent, "An explicit request for a named agent overrides the direct-work preference"),
    "skill is not agent execution": (execution, "loading instructions is not agent execution"),
    "explicit chat project": (execution, "select the project explicitly when the parent is a chat"),
    "actual child destination": (execution, "compare the host-returned repository/workspace and intended branch/base"),
    "isolated branch identity": (execution, "verify their intended base, not identical branch names"),
    "worker verifies destination": (work_skill, "Before writing, verify cwd, repository identity and branch/base"),
    "no unchanged denied retries": (execution, "Never retry permission-denied operations unchanged"),
    "visible-session parallelism": (agent, "Every lane and every independent review MUST run\n  as a visible sidebar session"),
    "lifecycle records current acceptance": (execution, "Record observable acceptance in the selected lifecycle state"),
    "requirements file is opt-in only": (execution, "Use the configured `requirements` file (or `SPEC.md`) only as the ledger for an explicitly selected legacy requirements operation"),
    "tasks source of truth": (agent, "For selected lifecycle work read `.architrave/state.yaml` as the task source of truth"),
    "task statuses": (agent, "Task statuses are blank, `In progress`, or `Code ready`"),
    "trace to tasks": (agent, "Commits, child kickoffs, handoffs and reports name the tasks they serve"),
    "corrections retained": (agent, "Preserve owner corrections and never silently narrow an ask"),
    "obsolete completion gate retired": (agent, "The retired SPEC/REQ completion hook is not a prerequisite"),
    "tasks skill": (lead_skill, "Do not create SPEC.md, REQ rows or delivery declarations"),
    "tasks stanza": (stanza, "For selected lifecycle work use `python harness/architrave_cli.py state --repo <target> context`"),
    "worker task discipline": (work_skill, "For selected lifecycle work reuse the parent's scoped `state context` for assigned task/attempt IDs and acceptance"),
    "ordinary worker dispatch": (work_skill, "Without selected lifecycle state, use the assignment and host evidence. Do not wait for optional history or task provenance"),
    "rubric grades source-backed tasks": (rubric, "current source-backed tasks and acceptance, not mandatory REQ rows"),
    "rubric missing behavior blocker": (rubric, "Claiming delivery while requested behavior is missing/unverified"),
    "rubric separates progress and acceptance": (rubric, "Code ready progress is not release/runtime acceptance"),
    "README spec-driven lead": (readme, "Research. Decide. Build. Challenge. Deliver."),
    "first vertical slice": (execution, "first useful end-to-end product slice"),
    "no forced declarations": (agent, "Do not create SPEC.md, REQ rows, delivery declarations"),
    "product progress reporting": (agent, "Lead with a short TL;DR: exact outcome, next action and actual blocker"),
    "small task graph": (execution, "Keep the live task graph small"),
    "primary criterion stall signal": (execution, "When an adopted Run reports `STALLED_PRIMARY_CRITERION`"),
    "stall blocks unrelated tasks": (execution, "blocks new tasks not bound to that criterion"),
    "stall is not an idle timer": (execution, "is not an idle timer"),
    "README describes automatic criterion stall": (readme, "An adopted Run can flag a primary product criterion as stalled"),
    "installed product focus": (stanza, "Build behavior first; show evidence."),
    "README product-first guidance": (readme, "stay aimed at the owner's goal"),
    "default child bounds": (agent, "default three, owner-approved up\n  to twenty (lower host limits win); depth: one"),
    "repeat-failure stop is lane-local": (agent, "twice without new evidence stops lane retries, not independent work"),
    "progressive disclosure": (lead_skill, "Do not preload every pack"),
    "load lead only once": (lead_skill, "unless that contract is already loaded"),
    "plugin-only use needs no repo initialization": (lead_skill, "Plugin-only use does not require\nrepo initialization"),
    "unadopted repo fallback": (agent, "Without adoption, use repository sources and the user mandate, not invented adoption"),
    "plugin-only edit authority": (agent, "Plugin-only source edits follow the user's mandate"),
    "adopted lead quality gate": (agent, "In an adopted repo, MUST execute"),
    "adopted stanza fallback": (stanza, "If copied alone, follow repository instructions without claiming adoption"),
    "centralized verification contract": (stanza, "That lead contract owns delegation, verification and stop rules"),
    "optional repo adoption": (readme, "## Optional repository setup"),
    "README CLI delegation fallback": (readme, "In a CLI, Architrave uses native subagents when available"),
    "README host-tool limits": (readme, "not missing tools or\nMCP servers"),
    "README worktree boundary": (readme, "not an\nOS security sandbox"),
    "README explicit checks": (readme, "Checks must be configured and invoked"),
    "mandate-driven continuation": (agent, "a status update is not a stopping"),
    "upfront challenge": (agent, "At intake, attack the request"),
    "material questions only": (agent, "Ask only questions whose answers change\nthe work"),
    "mid-development research": (execution, "Feedback and unknowns during implementation"),
    "mandate safety boundary": (agent, "urgency never bypasses consent or scope"),
    "execution CLI delegation fallback": (execution, "Claude Code or Copilot CLI"),
    "short child assignment": (execution, "A short native child assignment needs only an objective, owned scope, relevant context and expected result"),
    "durable packet safety unchanged": (execution, "Durable WorkPackets still obey their existing schema and admission checks"),
    "no invented lookup budgets": (execution, "do not invent per-child budget, receipt or planning fields for a brief lookup"),
    "no blank artifact penalties": (rubric, "Missing optional artifacts are not findings"),
    "no extra planning documents": (rubric, "Missing other planning documents are not findings"),
    "no universal Run": (rubric, "Ordinary direct source work does not need a Run or phase ledger"),
    "compact review output": (rubric, "A clean review needs no dimension-score table"),
    "required evidence preserved": (rubric, "Missing required release/mutation evidence"),
    "learning optional": (learning, "Missing optional learning artifacts are not a finding"),
    "on-demand feasibility": (cto_skill, "On-demand feasibility reset"),
    "adaptive window": (cto_skill, "Estimate a finite time/turn/output window"),
    "explicit owner ceiling": (cto_skill, "deadlines/ceilings win"),
    "no clock reset": (cto_skill, "Unchanged evidence cannot renew the window"),
    "tournament agent baselines": (tournament_agent, 'include a "do nothing" baseline and a "smallest viable" option'),
    "policy batch single repository": (execution, "Native batch dispatch, Run claims and mutable-path conflict checks are single-repository"),
    "policy multi-repo lanes": (execution, "one isolated writer session per component repository"),
    "policy effective push target": (execution, "resolve the branch's effective push target before the first write"),
    "policy private default remote": (execution, "remote.pushDefault"),
    "policy child capability preflight": (execution, "Before assigning a child, confirm it can run the commands"),
    "policy inline unreachable context": (execution, "inline the needed acceptance and rules in the kickoff"),
    "policy shared build slot": (execution, "Heavy builds share one coordinator-owned slot"),
    "policy disk floor": (execution, "stop starting new work below the floor"),
    "policy sole task authority": (execution, "one coordinator owns the selected state"),
    "policy task dependency order": (execution, "Cross-repository order comes from current task dependencies and explicit consumed inputs"),
    "policy branch push remote": (execution, "branch.<name>.pushRemote"),
    "policy no private push via origin": (execution, "never push private work by naming `origin`"),
    "policy no respawn or bypass": (execution, "do not respawn the same lane or route around the denial"),
    "policy disk check before builds": (execution, "check it before builds"),
    "policy parallel source continues": (execution, "parallel lanes continue source edits and already-built non-visual checks"),
    "policy exclusive owners": (execution, "Exclusive desktop input, installed apps, VMs, signing and publication keep one owner each"),
    "lead multi-repo lanes": (execution, "Native batch is single-repository"),
    "lead child capability": (execution, "confirm the child can run its commands and read its ledger"),
    "lead shared resources": (execution, "heavy builds and disk floors are shared resources"),
    "lead continues from canonical state": (agent, "For selected lifecycle work read `state context --tasks <ids>`"),
    "lead never re-dispatches duplicates": (agent, "never re-dispatch duplicates"),
    "lead integrates after its selected-wave peers": (agent, "every relevant peer in the selected frozen-base wave is terminal or reconciled"),
    "lead goal-preserving handoff": (agent, "Handoffs carry the assigned outcome, task scope and an honest-conflict exit"),
    "policy names transport": (execution, "Name the active transport (visible sidebar sessions or the native bridge)"),
    "policy deliberate integration wave": (execution, "integrate only after every peer in the wave is terminal or reconciled, including a rejected dispatch"),
    "policy frozen base and worker check": (execution, "A completion notification never permits mutating the frozen base early"),
    "policy post-return next action": (execution, "Read `nextAction` only for an explicitly selected Run"),
    "policy duplicate return reconciled": (execution, "never re-dispatched or re-integrated"),
    "policy goal-preserving handoff": (execution, "the verbatim owner quote and task IDs"),
    "policy honest-conflict exit": (execution, "an honest-conflict exit (report the conflict rather than silently reinterpret the ask)"),
    "policy continuation adds no ceremony": (execution, "These rules add no schema, role, ledger, mandatory form or recursion"),
}

missing = [name for name, (text, phrase) in required.items() if not contains_guidance(text, phrase)]
# These fixtures protect instruction contracts, not live agent/tool behavior.
precaution_scenarios = {
    "expired revoked or mismatched signing grant": (
        execution,
        ("Revoked, expired or mismatched grants cannot authorize execution",),
        ("An expired or revoked grant may still execute",)),
    "separate grant already covers install": (
        execution,
        ("do not re-ask when the owner already explicitly covered them",),
        ("Always re-ask even when the owner already covered it",)),
    "existing identity standing build sign stage grant": (
        execution,
        ("Reuse the current owner grant for the existing signing identity and bounded build/sign/stage workflow",
         "Persist the scoped owner direction in existing requirements corrections",
         "Do not manually edit canonical Run policy",
         "Check target, identity, operations, limits, expiry and revocation",
         "Do not ask for fresh signing or phase approval on every repeat build"),
        ("Signing always requires fresh owner approval",)),
    "signing grant does not expand operations or bypass keychain": (
        execution,
        ("A new identity, keychain access-policy change, distribution, notarization, publication, installation or daemon change needs coverage in the grant",
         "Actual host/keychain confirmation cannot be bypassed",
         "Never read, export or log signing secrets or key material",
         "Local identities and project-specific grants stay in the target project's records"),
        ("Standing signing consent authorizes arbitrary repositories",)),
    "authorized install, optional snapshot declined": (
        execution,
        ("When the owner accepts proceeding without an optional fresh VM snapshot",
         "continue the authorized install", "Required Run checkpoints, host controls and legal consent remain mandatory"),
        ("Always require a fresh VM snapshot before installation",)),
    "checkpoint creation needs before-state, not its own result": (
        execution,
        ("Creating an authorized checkpoint cannot require evidence that it already exists",
         "Record the actual pre-action state", "then verify its result"),
        ("Require fresh-checkpoint creation proof before permitting checkpoint creation",)),
    "zero windows, supported independent CLI": (
        execution,
        ("Zero visible windows is not a permission denial",
         "Missing UI evidence does not block an independent supported CLI path",
         "existing exclusive input owner", "Preserve unrelated windows and running VM state"),
        ("Zero windows means permission denied", "Ask the owner to click before trying supported window controls")),
    "human-only prompt or no control": (
        execution,
        ("If controls are unavailable or a prompt is genuinely human-only",
         "one exact manual action", "do not retry blindly"),
        ("Bypass human-only prompts",)),
    "RPC timeout may have created snapshot": (
        execution,
        ("Reconcile a timed-out mutation against live target state before retrying",
         "Unknown completion blocks a duplicate mutation, not independent safe work"),
        ("Retry timed-out mutations immediately",)),
    "invented blockers do not override grounded holds": (
        execution,
        ("identify the governing owner direction, current contract or safety policy, host restriction, or demonstrated technical dependency",
         "an agent assumption, existing implementation, child recommendation or earlier summary is not itself a new requirement",
         "remove an unsupported hold and take the next authorized action",
         "real permission and safety holds and uncertain side effects still block their dependent operations"),
        ("Treat every suggested precaution as a mandatory prerequisite",
         "Ignore actual permission denials to keep work moving")),
    "real approval waits differ from explanations": (
        execution,
        ("Plan-only scope or an explicit instruction to wait for approval remains binding",
         "an explanation of a plan during already-authorized work is not itself an approval gate"),
        ("An explanation always requires new phase approval",
         "Proceed with writes while an explicit approval wait is pending")),
    "past errors do not invent approval requirements": (
        execution,
        ("Check the current scoped grants and the actual scope of any pause",
         "A past error or a stop on different work is not a new approval requirement",
         "a current denial still blocks its operation",
         "An expired runtime credential blocks the dependent execution, not separately authorized design or source work"),
        ("An earlier permission error always requires fresh owner approval",
         "An unrelated pause stops every operation")),
    "unattended work respects the owner's mode": (
        execution,
        ("Honor the owner's selected mode; keep unattended work in autopilot when chosen",
         "Do not switch to interactive merely to keep work moving",
         "report the actual denied operation and continue other authorized work"),
        ("Start child sessions with `create_session` kickoff mode `interactive`",
         "Bypass host permissions for unattended work")),
    "known shortfall differs from missing evidence": (
        execution,
        ("An observed result that contradicts a clear acceptance criterion is unmet, not merely unconfirmed",
         "missing or unreliable evidence remains unverified",
         "Code ready is still distinct from acceptance"),
        ("A demonstrated acceptance shortfall is merely unconfirmed",
         "Missing evidence is a passing result")),
    "answer direct questions without stalling work": (
        execution,
        ("Answer direct questions at the next available turn boundary from current evidence",
         "cite a questioned prerequisite's source or label it an inference",
         "identify the active case and count only owner-requested outcomes actually completed",
         "Observe a running action without duplicating it"),
        ("Wait for all running work to finish before answering a direct question",)),
    "owner-requested pipeline honors genuine constraints": (
        execution,
        ("dispatch the next eligible, independent assignment as capacity frees",
         "owner-set limits, actual dependencies, exclusive paths and required frozen-wave integration",
         "an advisory backlog heuristic is not a hard limit",
         "Never create redundant work solely to fill a slot"),
        ("Ignore real ownership restrictions to keep every worker busy",)),
    "model route requires host observation": (
        execution,
        ("distinguish the requested model or tier from the host-reported actual route, fallback and client version",
         "Missing telemetry neither authorizes guessing nor blocks ordinary implementation",
         "leave it unverified if the host does not expose the actual route"),
        ("Assume the requested model ran when telemetry is missing",)),
    "review findings require supported consequences": (
        execution,
        ("Require a governing criterion, relevant source and concrete consequence for each accepted finding",
         "speculation is not a verified defect"),
        ("A plausible suggestion is automatically a verified defect",)),
    "repeated rereads are not implementation progress": (
        execution,
        ("Repeated unchanged investigation without a relevant new fact, decision, acceptance delta or newly verified blocker is stalled work",
         "even when summaries retain the next action",
         "A file touch or unrelated edit alone is not product progress",
         "Surface the stall, reuse retained findings and reconcile the current case once",
         "Necessary investigation that answers a new question remains valid",
         "Compaction alone is not failure",
         "then implement a dependency-ready slice or name the exact missing fact or hold",
         "Do not substitute a coding deadline or summary-count quota for progress"),
        ("Always start coding within fifteen minutes",
         "Two summaries always require a reset",
         "Any file touch proves product progress",)),
    "context pressure is not a proven cause or permission to reset": (
        execution,
        ("Separate observed context pressure from a proven cause",
         "not a guaranteed cure",
         "preserve uncommitted work",
         "never route around denials or assume a reset safely transfers that work"),
        ("A larger context window guarantees recovery",
         "Discard uncommitted work to escape a stall",)),
    "stopped build does not forbid independently authorized edits": (
        execution,
        ("Apply an owner stop to the named operation and scope",
         "not an invented global read-only restriction or permission to resume affected implementation",
         "Continue separately authorized analysis or edits outside that stop"),
        ("A paused build always makes the whole session read-only",)),
    "automatic continuation does not clear an owner stop": (
        execution,
        ("using available provenance, not wording alone",
         "Automatic continuation does not clear a stop or authorize false completion",
         "Do not mark unfinished delivery complete to silence reminders",
         "repeat paused-status replies without a material change",
         "verify the host-reported mode",
         "do not bypass a denied mode control"),
        ("Automatic completion reminders authorize resuming stopped implementation",
         "Mark unfinished work complete to silence the host",)),
    "completed investigation is distinct from a paused feature": (
        execution,
        ("An explicit owner redirect from building to investigation changes the current request",
         "not the unfinished feature's readiness",
         "Truthfully close a completed investigation through the supported completion path",
         "implementation remains paused and incomplete",
         "do not relabel or bypass an existing delivery check"),
        ("Finishing an investigation proves the paused feature is delivered",
         "A paused feature always prevents completion of an owner-requested investigation",)),
    "missing sources do not choose a different branch baseline": (
        execution,
        ("Verify the intended base before moving a session branch to another workstream",
         "inspect other refs without moving HEAD when sufficient",
         "if the intended base is unresolved, ask before importing that history",
         "Already-authorized branch operations need no repeat approval",
         "separate inherited commits and base diff from changes produced by this session",
         "qualify unpushed counts by observed remote freshness"),
        ("Missing source files automatically authorize merging another workstream",)),
    "delegated install still pending": (
        execution,
        ("instruction sent, execution started, observed result and accepted outcome",
         "Pending delegation is not delivery", "Source/test success is not installed/native success"),
        ("An instruction sent proves delivery",)),
    "unclear case does not block independent cases or permit guessing": (
        execution,
        ("hold that behavior rather than infer a contract",
         "Continue the next independent ready case while research proceeds",
         "report that limitation and preserve the hold"),
        ("Guess the missing contract to finish the case",)),
    "missing behavior blocks only its case, not work without a specification document": (
        execution,
        ("Unresolved behavior or missing implementation blocks Code ready for the affected case, not independent work",
         "A specification document is not a prerequisite",
         "Only an explicit owner scope correction can remove an in-scope case"),
        ("Missing implementation may be silently omitted", "Require a new specification before implementation")),
    "written implementation with a qualification hold can receive source review": (
        execution,
        ("Written implementation may be Code ready while qualification or permission holds remain",
         "Such holds stay attached to their exact dependent operation and acceptance criterion",
         "they do not prevent independent source review"),
        ("A held case is not code ready",
         "Runtime qualification must pass before Code ready",)),
    "code readiness never waives dependent delivery holds": (
        execution,
        ("still block dependent deployment or delivery acceptance",
         "Code ready does not grant permission or prove acceptance"),
        ("Code ready authorizes deployment",)),
    "mechanical work does not acquire a mandatory semantic review": (
        execution,
        ("Trivial edits and mechanical changes fully proven by deterministic evidence need no semantic review unless the owner or risk policy requires it",
         "Required checks and higher review floors remain mandatory"),
        ("All development requires a sidebar review",)),
    "accepted findings stay with authorized implementers, not reviewers": (
        execution,
        ("record each accepted finding that changes expected behavior as a source-linked task correction",
         "Route accepted fixes to the authorized implementer, never to the reviewers",
         "recheck only affected behavior and cross-impact",
         "stop retrying that finding and bring the exact conflict to the owner"),
        ("Reviewers fix their own findings",)),
    "material ambiguity resolves by recorded decision": (
        execution,
        ("hold that behavior rather than infer a contract",
         "an owner-intent choice goes to the owner and stays held until answered",
         "task correction citing its evidence before releasing the hold"),
        ("Release the hold once research returns",)),
    "parallel research preserves implementation and delivery boundaries": (
        execution,
        ("Research delegation does not establish implementation readiness or authorize early delivery",
         "Parallel implementation must follow the mandate"),
        ("Research delegation marks the affected case code ready",)),
    "review and deployment settings stay task-specific": (
        execution,
        ("Preserve the owner's requested review count, coverage split and host routing",
         "Review routing, deployment stack and destination are task-specific",
         "Address findings, rerun affected checks and refresh affected review evidence before authorized deployment"),
        ("Every project requires the same reviewers and deployment stack",)),
    "resume restores loop rather than summary authority": (
        execution,
        ("current case, its next action, held cases and resolving children",
         "remaining cases, and final review/delivery phase",
         "not just the latest assistant summary"),
        ("A progress reply terminates the development loop",)),
    "classification selects the lightest adequate path": (
        execution,
        ("task uncertainty, coupling, irreversibility or security impact, and oracle availability",
         "Settled, reversible work with a reliable check follows the ordinary direct path",
         "Resolve material factual uncertainty with bounded research",
         "Keep tightly coupled work with one owner. Delegate only independent slices",
         "Use independent review for semantic or high-risk claims",
         "If a required oracle is unavailable, leave that criterion unverified",
         "Compare explicit options when plausible choices materially differ in consequences or reversibility"),
        ("All routine work requires specialist review or delegation",)),
    "proportional routing preserves controls and scopes stops": (
        execution,
        ("never waive host permission, protected acceptance or required owner approval",
         "No universal stop rule follows from the risk classification, elapsed time or attempt count",
         "Honor evidenced lane-local repeat failures, actual owner stops and applicable Run retry or resource limits; continue independent authorized work"),
        ("Low risk waives required owner approval", "Stop all work after a fixed number of attempts")),
    "coordinator relay of original approval is verifiable": (
        execution,
        ("cite the owner message as `host:<original owner event id>` and include every later applicable owner input",
         "Put descriptive scope locators in backticks, not owner quotations",
         "reserve quotation marks for complete verbatim owner statements",
         "preflight the existing source references; a failed locator is not a new owner decision",
         "Never elide inside a cited sentence; quote separate complete sentences instead",
         "delivery-audit --relay-check --session <coordinator-uuid> --draft <draft-delegation.txt>",
         "do not ask the owner to repeat unchanged scope",
         "protected approvals keep the existing strict owner-words rule and host permission stays separate"),
        ("Shorten owner quotes with an ellipsis",
         "A verified relay grants protected approval")),
    "lead writes verifiable relays and routes misowned blockers": (
        agent,
        ("Ordinary assignments need no history or relay preflight",
         "Only when relying on the owner's original approval, preflight `delivery-audit --relay-check --draft`",
         "Cite `host:<owner event id>` or whole owner sentences, never elided",
         "Route misowned blockers once to their owner or hold with the reason"),
        ("Quote the relevant portion of the owner's words with an ellipsis",
         "Handoffs carry the verbatim owner quote", "never elided; preflight `delivery-audit --relay-check --draft`")),
    "sidebar misowned blocker is routed, not silently held": (
        execution,
        ("does not edit that owner's paths",
         "same fields as the native `ARCHITRAVE-BLOCKER`",
         "owner or path scope, exact requirement, evidence, minimal remedy and what it blocks",
         "continues independent assigned work",
         "once to the owning lane's existing session as a source-linked task correction",
         "When that owner is busy, terminal or unavailable, it holds the blocker with the exact reason",
         "Never resolve a blocker by silence or a timer",
         "This adds no ledger or stage"),
        ("The reporter fixes the other owner's paths directly",
         "Wait for a timer before routing a blocker")),
    "assigned worker reports misowned blockers and continues": (
        work_skill,
        ("never edit that owner's paths",
         "structured blocker (owner or path scope, exact requirement, evidence, minimal remedy, what it blocks)",
         "continue independent assigned work"),
        ("Stop all assigned work until the other owner fixes it",)),
}


for name, (text, positive, negative) in precaution_scenarios.items():
    if not scenario_supported(text, positive, negative):
        missing.append(f"precaution scenario: {name}")
    normalized = " ".join(text.split())
    for phrase in positive:
        mutant = normalized.replace(" ".join(phrase.split()), "REMOVED", 1)
        if scenario_supported(mutant, positive, negative):
            missing.append(f"scenario misses removed rule: {name}: {phrase}")
    for phrase in negative:
        if scenario_supported(text + "\n" + phrase, positive, negative):
            missing.append(f"scenario accepts contradictory rule: {name}: {phrase}")

for name, text, stale in (
    ("backend one-phase cap", planner, "At most one phase should be approved"),
    ("backend unconditional ledger gate", implementer, "If the plan is missing a phase ledger"),
    ("backend mandatory sign-off description", implementer, "Routed by Architrave after plan sign-off"),
    ("backend planner-only input", implementer, "You implement the **approved** slice from the Backend Planner"),
    ("backend mandatory planner ledger", implementer, "Implement only the approved phase/slice from the Backend Planner's phase ledger"),
    ("backend mandatory migration recorder", backend, "the Backend Planner records it"),
    ("backend contradictory phase stop", implementer, "rather than improvising architecture or silently starting the next phase"),
):
    if contains_guidance(text, stale):
        missing.append(name)
for name, text, stale in (
    ("blanket held-case readiness returned", execution, "A held case is not code ready"),
    ("long-program blanket readiness returned", long_programs,
     "held cases do not count as code ready for final review/deployment"),
    ("lead conditional final review returned", agent, "owner-/risk-required final reviews"),
    ("policy conditional final review returned", execution,
     "when required by the owner or risk policy"),
    ("policy universal review-tier denial returned", execution,
     "No new progress file, harness or universal review tier follows"),
):
    if contains_guidance(text, stale):
        missing.append(name)
for name, (text, phrase) in required.items():
    reflowed = "\n\t".join(text.split())
    if contains_guidance(text, phrase) != contains_guidance(reflowed, phrase):
        missing.append(f"whitespace-sensitive rule: {name}")
if contains_guidance("scoped permission is mandatory", "scoped permission is optional"):
    missing.append("guidance matcher accepts substantive changes")
for text, stale in (
    (cto_agent, "never the same correction twice"),
    (cto_agent, "three passes without a criterion delta"),
    (long_programs, "successor starts from that commit, runs the same command"),
):
    if contains_guidance(text, stale):
        missing.append(f"stale lessons contract: {stale}")
for heading in ("## Development loop", "## Core contract", "## On-demand sources"):
    if sum(line.strip() == heading for line in agent.splitlines()) != 1:
        missing.append(f"canonical lead must own exactly one {heading} section")
core_contract = agent.partition("## Core contract")[2].partition("## On-demand sources")[0].strip()
for name, text in (("skill", lead_skill), ("stanza", stanza)):
    if not contains_guidance(text, "agents/architrave.agent.md"):
        missing.append(f"{name} does not route to the canonical lead")
    if core_contract and contains_guidance(text, core_contract):
        missing.append(f"{name} embeds the complete canonical lead contract")
if agent.find("## Development loop") > agent.find("## Core contract"):
    missing.append("development loop is buried after the core contract")
loop_contract = execution.split("## Development loop", 1)[-1].split("## Goals and observable criteria", 1)[0]
for task_specific in ("Fusion", "Docker", "PostgreSQL"):
    if task_specific in loop_contract:
        missing.append(f"development loop hard-codes task-specific {task_specific}")
for phrase in ("visible intake block", "non-trivial work has canonical",
               "Missing artifacts are a Major concern"):
    if contains_guidance(rubric, phrase):
        missing.append(f"rubric still mandates blanket ceremony: {phrase}")
for manifest in ("plugin.json", ".claude-plugin/plugin.json", ".github/plugin/marketplace.json", ".codex-plugin/plugin.json"):
    if "Task-driven" not in (root / manifest).read_text(encoding="utf-8"):
        missing.append(f"{manifest} description does not lead with task-driven development")
if "exhaustive requirement ledger" in agent or "do not require a separate specification" in execution:
    missing.append("anti-spec wording returned to the lead contract")
if "before task or Outcome completion" in agent:
    missing.append("per-task full-gate phrase remains")
if "Then it runs a **Tournament of Options**" in readme:
    missing.append("README still requires a universal tournament")
if "Mandatory visible intake and Tournament of Options" in roadmap:
    missing.append("ROADMAP still requires a universal tournament")
if 'model = "' in codex_roles or "model_reasoning_effort" in codex_roles:
    missing.append("generated Codex roles still pin a concrete model")
if "'model = " in generator or "model_reasoning_effort" in generator:
    missing.append("Codex role generator still emits concrete model policy")

canonical_files = [
    root / "README.md",
    root / "ROADMAP.md",
    root / "agents" / "architrave.agent.md",
    root / "knowledge" / "execution-policy.md",
    root / "knowledge" / "runtime-v2.md",
    root / "templates" / "AGENTS.stanza.md",
    root / "harness" / "schemas" / "run-v2.schema.json",
    root / "harness" / "schemas" / "run-summary.schema.json",
]
for path in canonical_files:
    text = path.read_text(encoding="utf-8")
    for forbidden in (
        "modelClass",
        "FAST",
        "BALANCED",
        "DEEP",
        "CRITICAL",
        "reasoning-effort",
        "reasoningEffort",
        "contextTier",
        "GPT-5",
        "Opus 4",
    ):
        if forbidden in text:
            missing.append(f"{path.relative_to(root)} still contains {forbidden}")

for text, stale in (
    (cto_skill, "Report only what is off, then one correction"),
    (cto_agent, "\nReturn exactly one short correction"),
    (cto_agent, "may wake you"),
    (cto_agent, "acceptance run, one independent review"),
    (agent, "owner-requested reset; no mandatory startup checklist"),
):
    found = stale in text if stale.startswith("\n") else contains_guidance(text, stale)
    if found:
        missing.append(f"stale CTO contract text: {stale.strip()}")

runtime = (root / "harness" / "architrave_runtime.py").read_text(encoding="utf-8")
if '"model": value.get("model")' in runtime:
    missing.append("WorkPackets still persist model selection")
for path in sorted((root / "agents").glob("*.agent.md")):
    text = path.read_text(encoding="utf-8")
    if "disable-model-invocation" in text or "\nmodel:" in text:
        missing.append(f"{path.relative_to(root)} still contains model-selection metadata")
if '"CTO"' not in agent.split("---", 2)[1]:
    missing.append("conductor does not route to the CTO agent")
for path in sorted((root / "agents").glob("*.agent.md")):
    frontmatter = path.read_text(encoding="utf-8").split("---", 2)[1]
    if re.search(r"^['\"]?tools['\"]?\s*:", frontmatter, re.MULTILINE):
        missing.append(f"{path.relative_to(root)} restricts the host tool set (blocks session spawn/notify)")
if not cto_agent.startswith('---\nname: "CTO"\n') or not cto_skill.startswith("---\nname: architrave-cto\n"):
    missing.append("CTO agent or skill frontmatter is not registered")
if not (root / "skills/architrave-cto/agents/openai.yaml").is_file():
    missing.append("CTO skill metadata is missing")
installer = runpy.run_path(str(root / "tools/install_update.py"))
profile_agents = {
    "knowledge": {"architrave.agent.md", "adversarial-judge.agent.md",
                  "product-research.agent.md", "runtime-observer.agent.md"},
    "application": {path.name for path in (root / "agents").glob("*.agent.md")},
}
with tempfile.TemporaryDirectory(prefix="architrave-focus-profiles-") as temporary:
    for profile, expected in profile_agents.items():
        target = Path(temporary) / profile
        target.mkdir()
        managed = installer["ManagedRoot"](target, f"delivery-focus {profile}")
        installer["install_agents"](managed, root, profile)
        installed = target / ".github/agents"
        installer["update_agents_stanza"](managed, root)
        # An ordinary assignment can start, dispatch and return without migration or state.
        for surface, text in (
            ("adoption", (target / "AGENTS.md").read_text(encoding="utf-8")),
            ("lead", (installed / "architrave.agent.md").read_text(encoding="utf-8")),
            ("skill", lead_skill),
        ):
            if not scenario_supported(text, (
                "Start the authorized producer without optional state, board or config reads",
                "Without selected lifecycle state, use the assignment and host evidence for dispatch, resume and return",
                "Do not wait for optional history or task provenance",
                "Only for requested migration",
            ), (
                "Import tasks.md once after ownership reconciliation",
                "Read scoped context before dispatch/resume",
                "read current scoped state and host evidence",
                "- Read each task's `classification`",
                "after a return, check current state and host evidence",
                "Track requests, corrections and progress through the canonical state API",
            )):
                missing.append(f"{profile}/{surface}: optional lifecycle work on ordinary dispatch or return")
        observed = {path.name for path in installed.glob("*.agent.md")}
        if observed != expected:
            missing.append(f"installer agent selection differs for {profile} profile")
        for name in observed & expected:
            if (installed / name).read_bytes() != (root / "agents" / name).read_bytes():
                missing.append(f"installer agent content differs for {profile}/{name}")
if missing:
    raise SystemExit("delivery-focus validation failed: " + ", ".join(missing))

print("delivery-focus validation: PASS")
