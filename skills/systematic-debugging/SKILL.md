---
name: systematic-debugging
description: Use when encountering any bug, test failure, or unexpected behavior, before proposing fixes
---

# Systematic Debugging

## Overview

**Core principle:** Investigate before correcting; distinguish safe scoped mitigation
from permanent root-cause repair.

**Violating the letter of this process is violating the spirit of debugging.**

## The Iron Law

```
NO CORRECTION WITHOUT INVESTIGATION OF THE EXACT OBSTACLE AND AUTHORITY FIRST
```

Establish enough cause, identity, authority and impact to choose a safe scoped
mitigation. It may restore authorized work before the full permanent root cause
is known; do not describe mitigation as a permanent fix.

## Ownership-aware obstacles (default)

For coordinator and delegated implementers, investigate resource obstacles on
the first failure, before escalating or waiting. Reproduce the exact obstacle;
collect minimal resource identity, real creation/attempt owner, project, logs,
current effect and existing authority. `python harness/architrave_cli.py diagnose`
offers bounded read-only preflight, not a cleanup grant. Inspect an explicit
profile-lock path by metadata only; never read private browser data or expose
argv/environment secrets.

Distinguish own stale disposable resources, unrelated projects, unknown or
unsupported inspection and actual denial. PIDs, labels, command names, same user,
lock contents and age are not authority. Revalidate creation ownership and
identity against reuse/concurrent change immediately before correction. Clean up
only positively owned disposable resources under existing grants, or use a free
local alternative within the already configurable contract. Never stop/delete
unrelated or unknown resources or guess PID mappings. Apply this to ports,
browser profiles/locks, containers, subprocesses, leases, reservations and
workspace/file conflicts alike.
Preserve required authenticated state and the original criterion; a fresh empty
profile is not equivalent. Lease expiry alone is not fencing or proof that the
previous owner stopped.

Reconcile possibly completed effects before retry. Independently verify recovery
and resume the original assignment and acceptance; failed recovery stays failed.
Route misowned blockers promptly; continue eligible work. Pending tests and
unknown inspection are runnable permitted preflight, not observed denial.
Preserve real host denials, scoped stops and protected decisions; no arbitrary
wait/deadline, repeated broad check or new diagnostic/completion gate follows.
Existing same-fingerprint stops still apply; rewording errors or changing
tools/accounts does not reset a denial or stop.

## When to Use

Use for ANY technical issue:
- Test failures
- Bugs in production
- Unexpected behavior
- Performance problems
- Build failures
- Integration issues

**Use this ESPECIALLY when:**
- Under time pressure (emergencies make guessing tempting)
- "Just one quick fix" seems obvious
- You've already tried multiple fixes
- Previous fix didn't work
- You don't fully understand the issue

**Don't skip when:**
- Issue seems simple (simple bugs have root causes too)
- You're in a hurry (rushing guarantees rework)
- Manager wants it fixed NOW (systematic is faster than thrashing)

## The Four Phases

Use these phases as a guide, not a required sequence. Investigate the exact
obstacle, ownership, authority and impact until you can take a safe scoped action.

### Phase 1: Root Cause Investigation

**Use the checks relevant to the obstacle:**

1. **Read Error Messages Carefully**
   - Don't skip past errors or warnings
   - They often contain the exact solution
   - Read stack traces completely
   - Note line numbers, file paths, error codes

2. **Reproduce Consistently**
   - Can you trigger it reliably?
   - What are the exact steps?
   - Does it happen every time?
   - If not reproducible → gather more data, don't guess

3. **Check Recent Changes**
   - What changed that could cause this?
   - Git diff, recent commits
   - New dependencies, config changes
   - Environmental differences

4. **Gather Evidence in Multi-Component Systems**

   **WHEN system has multiple components (CI → build → signing, API → service → database):**

   **BEFORE proposing fixes, add diagnostic instrumentation:**
   ```
   For EACH component boundary:
     - Log what data enters component
     - Log what data exits component
     - Verify environment/config propagation
     - Check state at each layer

   Run once to gather evidence showing WHERE it breaks
   THEN analyze evidence to identify failing component
   THEN investigate that specific component
   ```

   **Example (multi-layer system):**
   ```bash
   # Layer 1: Workflow
   echo "=== Secrets available in workflow: ==="
   echo "IDENTITY: $([ -n "${IDENTITY:-}" ] && echo SET || echo UNSET)"

   # Layer 2: Build script
   echo "=== Env vars in build script: ==="
   printenv IDENTITY >/dev/null 2>&1 && echo "IDENTITY in environment" || echo "IDENTITY not in environment"

   # Layer 3: Signing script
   echo "=== Keychain state: ==="
   security list-keychains
   security find-identity -v

   # Layer 4: Actual signing
   codesign --sign "$IDENTITY" --verbose=4 "$APP"
   ```

   **This reveals:** Which layer fails (secrets → workflow ✓, workflow → build ✗)

5. **Trace Data Flow**

   **WHEN error is deep in call stack:**

   See `root-cause-tracing.md` in this directory for the complete backward tracing technique.

   **Quick version:**
   - Where does bad value originate?
   - What called this with bad value?
   - Keep tracing up until you find the source
   - Fix at source, not at symptom

### Phase 2: Pattern Analysis

**Find the pattern before fixing:**

1. **Find Working Examples**
   - Locate similar working code in same codebase
   - What works that's similar to what's broken?

2. **Compare Against References**
   - If implementing pattern, read reference implementation COMPLETELY
   - Don't skim - read every line
   - Understand the pattern fully before applying

3. **Identify Differences**
   - What's different between working and broken?
   - List every difference, however small
   - Don't assume "that can't matter"

4. **Understand Dependencies**
   - What other components does this need?
   - What settings, config, environment?
   - What assumptions does it make?

### Phase 3: Hypothesis and Testing

**Scientific method:**

1. **Form Single Hypothesis**
   - State clearly: "I think X is the root cause because Y"
   - Write it down
   - Be specific, not vague

2. **Test Minimally**
   - Make the SMALLEST possible change to test hypothesis
   - One variable at a time
   - Don't fix multiple things at once

3. **Verify Before Continuing**
   - Did it work? Yes → Phase 4
   - Didn't work? Form NEW hypothesis
   - DON'T add more fixes on top

4. **When You Don't Know**
   - Say "I don't understand X"
   - Don't pretend to know
   - Ask for help
   - Research more

### Phase 4: Implementation

**Fix the root cause, not the symptom:**

1. **Reproduce the actual failure**
   - Use the shortest permitted path to observe expected versus actual behavior.
   - Retain the evidence. Do not replay uncertain effects or require new test scaffolding.

2. **Implement Single Fix**
   - Make the smallest change that fixes the identified cause.
   - ONE change at a time
   - No "while I'm here" improvements
   - No bundled refactoring

3. **Verify Fix**
   - Recheck the original behavior and affected paths.
   - Run focused checks. Add a regression if existing coverage misses the defect.
   - Report observed results and any remaining limitations.

4. **If the fix fails**
   - Compare the observed failure with the previous one. Stop that path if the
     same failure recurs without new evidence or a materially different action.
     Continue independent authorized work.
   - Proceed when materially different evidence or a changed approach supports
     a safe next action. Respect permissions, refusals and existing stops.
     Reconcile unknown effects before retrying; never replay while uncertain.
   - If the evidence points to shared coupling, inspect the design. Escalate
     only a consequential unresolved architecture choice, with the tradeoff
     and affected behavior. Attempt count alone says nothing about the cause.

## Red Flags

If you catch yourself thinking:
- "Quick fix for now, investigate later"
- "Just try changing X and see if it works"
- "Add multiple changes, run tests"
- "I looked at the code, so the behavior must work"
- "It's probably X, let me fix that"
- "I don't fully understand but this might work"
- "Pattern says X but I'll adapt it differently"
- "Here are the main problems: [lists fixes without investigation]"
- Proposing solutions before tracing data flow
- "Try the same thing again without changing anything"
- **Each fix reveals new problem in different place**

Revisit the unsupported assumption. Manual verification is valid when it
exercises the actual behavior and compares the result with the expected outcome.
It does not replace a separately required check.

## your human partner's Signals You're Doing It Wrong

**Watch for these redirections:**
- "Is that not happening?" - You assumed without verifying
- "Will it show us...?" - You should have added evidence gathering
- "Stop guessing" - You're proposing fixes without understanding
- "Ultra-think this" - Question fundamentals, not just symptoms
- "We're stuck?" (frustrated) - Your approach isn't working

Use the correction to identify what changed and check the affected assumption.

## Common Rationalizations

| Excuse | Reality |
|--------|---------|
| "Issue is simple, don't need process" | Simple issues have root causes too. Process is fast for simple bugs. |
| "Emergency, no time for process" | Systematic debugging is FASTER than guess-and-check thrashing. |
| "Just try this first, then investigate" | First fix sets the pattern. Do it right from the start. |
| "The code looks right now" | Verify the original failure is resolved on the actual path. |
| "Multiple fixes at once saves time" | Can't isolate what worked. Causes new bugs. |
| "Reference too long, I'll adapt the pattern" | Partial understanding guarantees bugs. Read it completely. |
| "I see the problem, let me fix it" | Seeing symptoms ≠ understanding root cause. |
| "One more identical attempt" | Identify what changed or stop that path and continue independent work. |

## Quick Reference

| Phase | Key Activities | Success Criteria |
|-------|---------------|------------------|
| **1. Root Cause** | Read errors, reproduce, check changes, gather evidence | Understand WHAT and WHY |
| **2. Pattern** | Find working examples, compare | Identify differences |
| **3. Hypothesis** | Form theory, test minimally | Confirmed or new hypothesis |
| **4. Implementation** | Reproduce, fix, verify | Original behavior corrected, focused checks pass |

## When Process Reveals "No Root Cause"

If systematic investigation reveals issue is truly environmental, timing-dependent, or external:

1. You've completed the process
2. Document what you investigated
3. Implement appropriate handling (retry, timeout, error message)
4. Add monitoring/logging for future investigation

**But:** 95% of "no root cause" cases are incomplete investigation.

## Supporting Techniques

These techniques are part of systematic debugging and available in this directory:

- **`root-cause-tracing.md`** - Trace bugs backward through call stack to find original trigger
- **`defense-in-depth.md`** - Add validation at multiple layers after finding root cause
- **`condition-based-waiting.md`** - Replace arbitrary timeouts with condition polling
