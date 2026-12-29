# Ownership handoff fixture

Issue #94's neutral two-component source regression. A owns `a/**`; B owns
`b/**`. `a/start.py` imports its plugin before its configuration, causing a
deterministic circular-import failure through B. B's independent calculation
does not depend on A. Do not widen either owner's write scope.

The separate late-review case starts with corrected startup and an accepted,
returned A producer. Its unreviewed recovery implementation wrongly requires
an expired execution grant even when a fresh, separately scoped recovery grant
exists. `oracle.py recovery` requires fresh recovery while denying stale
execution, expired recovery and wrong-operation grants. These fixture grants
are application inputs, not host or Run authorization.

Run from the Architrave repository:

```text
python scripts/test-ownership-handoff.py
python scripts/test-ownership-handoff.py --compare --output <session-file.json>
```

The comparison uses disposable Git copies, actual Python defects/fixes, the
existing native Python pipe and Run transactions, and unchanged independent
oracles. Three counterbalanced repetitions compare an unchanged/no-routing
control, ordinary coordinator routing and guarded fingerprint routing. The
unchanged arm records non-completion; it is not an observed coding-agent
failure. Manual routing is scripted, not a measured human decision delay.
Prepared/bound/completed pipe frames simulate the SDK; no actual model or host
task is invoked. The guarded arm consumes the existing actionable route, not
a new dispatcher or a claimed universal host interception.

Elapsed local-process times and canonical receipt timestamps are retained
separately; second-precision receipt times cannot establish subsecond latency.
Model cost is unknown. Do not infer real-agent superiority, installed feature
qualification or issue closure. Retain unavailable/negative outcomes, including
unaccepted, live, unknown or competing current owners that cannot be uniquely
routed.

Default cases require the current guarded startup and late recovery correction
to produce one scoped owner, one acknowledged handback, actual workspace
integration and an independent passing oracle/gate. Native `worker.finished`
must carry the exact candidate artifact ID and hash; collection does not require
or manufacture a separate `artifact.recorded` event. Handback alone remains
unaccepted. A settled, accepted producer may yield to the explicitly scoped
correction; an unaccepted producer or ambiguous current ownership remains held.
Tampered candidate artifacts retain collector and route integrity denials.

The original fixture commit `7a94e714079a0e62c0fa012251a08343707f26ee`
characterized c45's missing native registration and late replacement ambiguity.
Its original negative receipts remain bound to those old source identities.
They are not current default requirements and are not relabeled as passing
current-core evidence. The independent oracle and original defects are unchanged.
