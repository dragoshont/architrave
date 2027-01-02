# Optional architecture integration

The `architecture` command is a thin, local Structurizr-first adapter for #88.
It does not select authority, create tasks, dispatch workers, change lifecycle
state or establish product acceptance. Without `--artifact`, it returns
`not applicable` and ordinary Architrave work remains unchanged.

## Inputs and source authority

Select one small repository-relative JSON artifact explicitly. The complete
example is `benchmarks/fixtures/architecture-python/architecture.json`.
Its `model` names the canonical DSL path, edition, source classification
(`accepted`, `observed`, `proposed`) and reported `acceptanceRef`. Reconstruction
and proposals remain observations until the existing parent/source process
accepts them. A string in an artifact is not authenticated authority or a host
permission grant. The synthetic example's reported acceptance is confined to the
owner-requested #88 fixture; it is not production design or deployment approval.

`bindings` map explicit model identifiers to source paths/globs and optional
Python modules. `shared: true` is required on every overlapping binding;
otherwise overlapping ownership is reported as ambiguous/not verified.
`exclusions` require reasons. `relationshipBindings` identify source/contract
references. Missing selected elements/relations, empty mapped globs and missing
sources are visible, not verified. Unselected unmapped topology remains visible
and not applicable.

The behavior-sized `task` preserves original acceptance references, selected
elements/relationships, quality scenarios and mutable paths. The generated
`workPacket` uses the existing packet fields, including **path-only
`contextBundle`**, referencing the artifact, model, contracts and decisions.
Feed that packet/context through the existing planner/host; there is no task per
diagram box or architecture-specific worker. `proposals` are retained as
conflicts/unknowns for the parent, never rewritten into accepted model changes.
Normal backend configuration continues to identify architecture documents and
contracts through `backend.architectureDocs` / `backend.contracts`; this explicit
optional command introduces no mandatory configuration or second authoring store.

## Optional ongoing knowledge

For repeated discovery or ongoing multi-component work, reuse existing
source-cited architecture/profile/spec or notes as a narrow revision-aware
advisory map. Link seam paths/symbols/interfaces, accepted goals/evidence and
affected original journey IDs; distinguish greenfield proposals from observed
code. Reconcile current owner worktree/patches, not just a stale main index.
Refresh affected links on material changes and retain unaffected evidence.
Mature bug fixes read source directly; no map prerequisite, graph database,
graph software, extra ledger or code-graph-to-task-DAG conversion.

The next practical #88 follow-up should use real upcoming backlog changes to
compare useful context and actual delivery against the ordinary source workflow.
The existing synthetic fixture remains parser/conformance regression evidence,
not a primary backlog task or new live coverage. Missing tools or declined
optional discovery leave ordinary source work runnable.

## Real parser and restricted execution

Pinned parser/model API: **Structurizr DSL/core 5.0.2**, obtained from the official
**structurizr-cli v2025.11.09** distribution:
`https://github.com/structurizr/cli/releases/download/v2025.11.09/structurizr-cli.zip`.
The archive SHA-256 is
`f5365a463fc44d539ed19bec00c48ba1e1ecda0ccfd1ba40d2e7472d264eb79a`.
The complete qualified classpath is pinned, not just DSL/core: all **54** jar
filenames and their SHA-256 values must match the distribution's manifest.
Its SHA-256 is
`9968e8c97bd73c0d51f7eb1929c5f7b14f2948753ea54b64515fb2fc10ffff3a`
(UTF-8 JSON filename-to-digest object, sorted keys, compact `,`/`:` separators).
Missing, additional/renamed or changed jars are refused before Java execution.
Both expected and observed manifest digests, individual jar digests, the Java
runtime and helper digest are recorded.
This is a qualified version pin, not a claim to use the latest release.

Supply a trusted **local Java 21+** executable and extracted `lib` directory.
No global install, network service, DSL upload or external account is required.
The Python command launches the small bundled Java source helper using the real
`StructurizrDslParser` and model API. It sets restricted mode and additionally
disables **include, HTTP and HTTPS**, alongside environment/filesystem access,
scripts, plugins, component discovery, documentation and decision loading.
DSL is passed through stdin in a disposable directory with a reduced environment.
`${...}` substitution is unsupported and rejected explicitly. Unsupported
features are surfaced; there is no hand-written DSL parser or trusted-full-DSL
mode. This is a library restriction, not an OS sandbox or a promise of complete
workspace fidelity. Operator-supplied tool binaries/libraries must be trusted.

The disposable index retains DSL identifiers, parser model IDs, canonical names,
parents and explicit/implied relationships with links to their originating
relationship. Anonymous items use their canonical model names, not the parser's
random UUID aliases. The index is reproducible, not an editable governing store.
Syntax/structure validity does not establish design completeness.

## Coverage and separate claims

`verify` reports `pass`, `violation`, `not verified` or `not applicable`, with
reasons, scope, bindings, checker/config/version and exact input identities.
**Model validity**, **bindings**, **dependency conformance**, **contract
compatibility** and **integrated behavior** remain separate. `index` / `context`
do not execute checkers or behavior; their status concerns parsing and bindings
only, with unexecuted claims explicitly not verified.

Commands have no adapter-imposed elapsed deadline. Host/user cancellation and
explicitly scoped execution limits remain external controls; cancellation is not
converted into a passing packet. A command launch error or reported timeout is
retained on the affected claim with its known tool/config/source identity,
command and available partial output. Independent claims still run. A missing
Git executable/base is reported separately from the retained content identity;
it does not discard the work packet. An unreadable checker fingerprint similarly
retains the packet and marks dependency conformance not verified. This does not
add a timer or Run policy.

The first language is Python using the real **Import Linter 2.18** CLI, installed
in a task-local virtual environment, never silently replaced by the bounded
invariant scanner. Only explicit root packages and explicit `forbidden` module
contracts in an INI configuration are supported here. The command selects one
contract, disables graph caching and checks that the actual checker reports
exactly one kept or broken contract. Required source patterns must all match.
Mapped/module source absence, empty matches, unavailable/mismatched tools,
unsupported contract types, dynamic imports, star imports and unevaluated checks
are not verified. Import Linter's explicit allowed/ignored imports remain visible.
The bounded preflight rejects imports of `importlib`, `builtins`, `runpy`,
`pkgutil`, `zipimport` and legacy `imp`, including aliases, and explicit
`__builtins__`/`__import__` names, attributes or literal lookup keys. It does not
execute those facilities to discover dependencies; their presence cannot establish
a static pass. This intentionally conservative screen can also reject unused
facility imports or literal keys.
This is bounded static import coverage, not detection of arbitrary runtime
metaprogramming, reflection or all possible dependency mechanisms.

Only explicitly configured forbidden rules are checked. C4 edges do not
automatically create dependency bans; omitted edges outside an explicitly
declared rule do not invalidate a compliant alternate. `closedWorld` records
the rule's declared scope; it does not infer additional prohibitions.

The event check is intentionally narrow: one explicit all-required Python
`TypedDict` against a closed JSON object with primitive, all-required fields.
Unsupported schema/type constructions are not verified. Declaration compatibility
is not runtime payload validation or API compatibility in general.

Source identities bind the model edition/content, artifact, contracts, decisions,
checker configuration, mapped sources, complete checked Python packages (including
new files), required empty patterns, behavior script, repository path and observed
Git base when available. Non-Git fixtures use content identities and report no
base. Tool identities bind the parser runtime/classpath and adapter. `--previous`
reports an old packet current or stale; it never reuses acceptance. Governing-input
changes conservatively invalidate the whole packet. Inputs changing during a
check invalidate its claims. Save outputs in the existing evidence/context
lifecycle, not a second acceptance database.

## Synthetic fixture and commands

Use the interpreter of the virtual environment containing Import Linter:

```text
python -m pip install import-linter==2.18
python harness/architrave_cli.py architecture context --repo benchmarks/fixtures/architecture-python --artifact architecture.json --java <java-21> --structurizr-lib <local-distribution>/lib
python harness/architrave_cli.py architecture verify --repo benchmarks/fixtures/architecture-python --artifact architecture.json --java <java-21> --structurizr-lib <local-distribution>/lib --import-linter <venv>/bin/lint-imports --execute-behavior --output <session>/architecture-evidence.json
python scripts/test-architecture-adapter.py --java <java-21> --structurizr-lib <local-distribution>/lib --import-linter <venv>/bin/lint-imports
python scripts/test-invariants.py
```

On Windows use the corresponding virtual-environment executable paths. No native
Windows qualification is claimed by these commands.

`--execute-behavior` is an explicit request to execute the artifact's local Python
script; an untrusted artifact alone does not trigger code execution. Output cannot
replace checked inputs, the previous packet, `architrave.config.json` or anything
under `.architrave/` (including recovery, policy and checkpoint files).
Unsafe store/config targets are refused before evaluating tools or behavior;
resolved symlink/case aliases and existing hard-linked outputs are also refused.
Use a separate evidence file outside these protected paths. The script
uses a real local HTTP endpoint, SQLite resource/outbox transactions and a separate
notification thread. It checks creation, matching/conflicting duplicates,
reopening persistence, successful notification, no resend, visible delivery
failure and successful retry after reopening. The synthetic failing transport is
an explicitly requested fixture control, not a substitute for a real service.
The integrated claim is **local synthetic behavior**, never live Copilot
qualification, production integration, protected acceptance or deployment.

The regression suite injects a forbidden import and incompatible event field,
missing sources/empty globs, changed governing inputs, a worker proposal,
malformed/restricted input, ambiguous bindings and a permissible alternate.
The legacy invariant probes separately reproduce/harden side-effect TypeScript
imports and Python `from . import module`. Empty declared pattern/dependency/
boundary scopes and skipped binary/oversized required sources now report
`not_verified` (CLI exit 2), with `coverageGaps`; known violations remain `fail`.
This does not turn that best-effort scanner into an architecture checker.

Live same-host/model service-architect comparisons, continuation qualification,
overhead measurements and final independent reviews belong to the owning
integration program. They require actual permitted runs; no benchmark numbers or
universal architecture-completeness claim are inferred from this fixture.
