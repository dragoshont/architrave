const LOCAL_REFUSALS = new Set([
  "NATIVE_RECOVERY_PENDING", "NATIVE_DISPATCH_ACTIVE", "RESOURCE_CONFLICT",
  "MUTATION_DENIED", "TASK_NOT_READY", "CHILD_LIMIT",
]);

export function isLocalDispatchRefusal(error) {
  return LOCAL_REFUSALS.has(error?.code);
}

export function normalizeDispatchOutcome(outcome) {
  if (!outcome || typeof outcome !== "object" || Array.isArray(outcome))
    return { status: "failed", error: { code: "NATIVE_HOST_FAILED",
      message: "Native dispatch returned no structured outcome; retain scoped holds",
      details: outcome ?? null } };
  const hasResult = Object.prototype.hasOwnProperty.call(outcome, "result");
  if (outcome.error || (["ok", "candidate"].includes(outcome.status) &&
      (!hasResult || (outcome.result && typeof outcome.result === "object" &&
        !Array.isArray(outcome.result) && outcome.result.status === "candidate")))) return outcome;
  return { ...outcome, error: { code: "NATIVE_HOST_FAILED",
    message: "Native dispatch returned an unclassified failed or unknown outcome; retain scoped holds",
    details: outcome.result ?? outcome } };
}

export function appQueueError(receipt) {
  if (receipt?.transportError) return { code: "APP_QUEUE_OUTCOME_UNKNOWN",
    message: "Native queue request outcome is unknown", details: receipt };
  if (!receipt || !["success", "failure", "rejected", "denied", "timeout"].includes(receipt.resultType) ||
      typeof receipt.textResultForLlm !== "string")
    return { code: "APP_QUEUE_RECEIPT_INVALID", message: "Native queue request has no classified receipt", details: receipt ?? null };
  let reported;
  try { reported = JSON.parse(receipt.textResultForLlm); }
  catch (error) { if (!(error instanceof SyntaxError)) throw error; }
  if (receipt.resultType === "failure" && !receipt.error &&
      reported?.status === "failed" && isLocalDispatchRefusal(reported.error) &&
      typeof reported.error.message === "string")
    return { ...reported.error, details: receipt };
  if (receipt.resultType === "success" && !receipt.error &&
      !["failed", "FAIL", "BLOCKED", "unknown"].includes(reported?.status)) return undefined;
  return { code: `APP_QUEUE_${receipt.resultType.toUpperCase()}`,
    message: receipt.error || reported?.error?.message || receipt.textResultForLlm || "Native queue request failed",
    details: receipt };
}

function failure(error) {
  const message = String(error?.message ?? error);
  const code = /^([A-Z][A-Z0-9_]+):/.exec(message)?.[1] || "NATIVE_HOST_FAILED";
  return { code, message };
}

function recoverableAppFailure(error) {
  const cause = error?.details?.transportError?.route?.cause?.code ?? error?.details?.code;
  return ["APP_QUEUE_OUTCOME_UNKNOWN", "APP_REQUEST_OBSERVATION_UNKNOWN"].includes(error?.code) &&
    ![429, 403, "QUOTA_EXCEEDED", "RATE_LIMITED", "RESOURCE_EXHAUSTED", "PERMISSION_DENIED"].includes(cause);
}

export function createPoolReplenishment({ binding, taskIds, inspect, dispatch, reconcile }) {
  const app = binding?.provider === "app-lifecycle";
  if (!["native-tasks", "app-lifecycle"].includes(binding?.provider) ||
      ["owner", "repo", ...(app ? ["projectId", "rootClientId"] : ["runId"])]
        .some(key => typeof binding[key] !== "string" || !binding[key]) ||
      !Array.isArray(taskIds) || taskIds.length < 1 || taskIds.length > 50 ||
      taskIds.some(id => typeof id !== "string" || !id) || new Set(taskIds).size !== taskIds.length)
    throw new Error("NATIVE_SCOPE_INVALID: bind one finite canonical provider scope before registering");
  const scope = Object.freeze({ ...binding });
  const remaining = new Set(taskIds);
  const active = new Map();
  const outcomes = [];
  const terminals = [], failures = new Map();
  let terminalHolds = [], unscopedFailure = false;
  let held = [];
  let armed = true;
  let dirty = false;
  let reading;
  let stopped;

  function snapshot() {
    return {
      binding: scope,
      status: stopped ? "held" : !armed ? "disarmed" :
        remaining.size || active.size ? "watching" : "settled",
      remainingTaskIds: [...remaining], activeTaskIds: [...active.keys()],
      ...(app ? { unconfirmedTaskIds: [...active.keys()] } : {}),
      ...(app ? { terminalReconciliations: [...terminals], terminalHolds: [...terminalHolds],
        reservations: [...active].map(([taskId, entry]) => {
          const issued = entry.outcome || entry;
          return { taskId, attemptId: issued.attemptId, ownerSessionId: issued.ownerSessionId,
            inputs: issued.inputs, requestMade: issued.requestMade === true };
        }) } : {}),
      outcomes: [...outcomes], held: held.filter(row => remaining.has(row.taskId)),
      ...(stopped ? { error: stopped } : {}),
    };
  }

  function fail(error) {
    if (error && !isLocalDispatchRefusal(error)) {
      if (recoverableAppFailure(error) && terminals.some(proof => proof.attemptId === error.attemptId)) return;
      if (!stopped || recoverableAppFailure(stopped) && !recoverableAppFailure(error)) stopped = error;
      if (app && error.attemptId) failures.set(error.attemptId, error);
      else if (app) unscopedFailure = true;
    }
  }

  function settled(packet, outcome) {
    if (app) {
      const requested = ["requested", "reserved"].includes(outcome?.status) && outcome.disposition === "unknown" &&
        typeof outcome.attemptId === "string" && outcome.attemptId &&
        typeof outcome.ownerSessionId === "string" && outcome.ownerSessionId;
      const refused = outcome?.status === "refused" && outcome.claimMade === false &&
        typeof outcome.error?.code === "string" && outcome.error.code;
      const error = outcome?.error || (outcome?.observationError ?
        { code: "APP_REQUEST_OBSERVATION_UNKNOWN", message: "App request observation is unavailable",
          details: outcome.observationError } :
        outcome?.requestMade ? appQueueError(outcome.nativeQueueReceipt) : undefined);
      fail(error ? { ...error, attemptId: outcome?.attemptId, taskId: packet.taskId } : undefined);
      if (!requested && !refused && !error) stopped ||= {
        code: "APP_ADMISSION_UNCLASSIFIED",
        message: "App admission has no classified claim/request receipt; retain its reservation",
        details: outcome ?? null,
      };
      if (refused) active.delete(packet.taskId);
      else if (active.has(packet.taskId))
        active.set(packet.taskId, { ...packet, outcome });
      outcomes.push({ taskId: packet.taskId, outcome });
      void wake("app-request-returned");
      return;
    }
    outcome = normalizeDispatchOutcome(outcome);
    // Latch at promise settlement, not after the next awaited readiness read.
    fail(outcome.error);
    active.delete(packet.taskId);
    outcomes.push({ taskId: packet.taskId, discoveredAt: packet.discoveredAt ?? null,
      readinessObservedAt: packet.readinessObservedAt ?? null, outcome });
    void wake("dispatch-settled");
  }

  async function drain() {
    while (dirty && armed && (remaining.size || app && active.size)) {
      dirty = false;
      if (app && reconcile && active.size && (!stopped || recoverableAppFailure(stopped) && !unscopedFailure)) {
        let observed;
        try { observed = await reconcile(scope, snapshot()); }
        catch (error) { fail(failure(error)); break; }
        if (!armed) break;
        if (!Array.isArray(observed?.settled) || !Array.isArray(observed?.held)) {
          fail({ code: "APP_TERMINAL_RECEIPT_INVALID", message: "Invalid exact-attempt reconciliation result" });
          break;
        }
        terminalHolds = [...observed.held];
        for (const proof of observed.settled) {
          if (!proof || typeof proof !== "object" || Array.isArray(proof)) {
            terminalHolds.push({ code: "APP_TERMINAL_RECEIPT_INVALID" });
            continue;
          }
          const entry = active.get(proof.taskId), issued = entry?.outcome || entry;
          if (!issued || issued.requestMade !== true || proof.verified !== true ||
              proof.attemptId !== issued.attemptId || proof.appOwnerId !== issued.ownerSessionId ||
              proof.rootClientId !== scope.rootClientId || typeof issued.inputs !== "string" || !issued.inputs ||
              proof.inputs !== issued.inputs ||
              typeof proof.terminalEventId !== "string" || !proof.terminalEventId) {
            terminalHolds.push({ taskId: proof.taskId, code: "APP_TERMINAL_RECEIPT_INVALID" });
            continue;
          }
          active.delete(proof.taskId);
          failures.delete(proof.attemptId);
          terminals.push(proof);
        }
        if (stopped && recoverableAppFailure(stopped) && !unscopedFailure && !failures.size) stopped = undefined;
      }
      if (stopped || !remaining.size) break;
      let result;
      try { result = await inspect([...remaining], scope, snapshot()); }
      catch (error) { stopped ||= failure(error); break; }
      if (!armed || stopped) break;
      if (!Array.isArray(result.ready) || !Array.isArray(result.held) ||
          !Number.isInteger(result.slots) || result.slots < 0 || result.slots > 20) {
        stopped = { code: "NATIVE_SCOPE_INVALID", message: "Invalid canonical readiness/capacity reading" };
        break;
      }
      held = result.held;
      let slots = Math.min(result.slots, 20 - active.size);
      for (const packet of result.ready) {
        if (!armed || stopped || !slots) break;
        if (!remaining.has(packet.taskId)) continue;
        remaining.delete(packet.taskId);
        active.set(packet.taskId, packet);
        slots--;
        try {
          Promise.resolve(dispatch(packet, scope)).then(
            outcome => settled(packet, outcome),
            error => settled(packet, { status: "failed", error: failure(error) }));
        } catch (error) { settled(packet, { status: "failed", error: failure(error) }); }
      }
    }
    if (stopped) held = [...remaining].map(taskId => ({
      taskId, code: stopped.code, reason: stopped.message,
      nextAction: "Resolve this scoped refusal before explicit rearming; no automatic retry",
    }));
  }

  function wake() {
    const canReconcile = app && reconcile && active.size &&
      (!stopped || recoverableAppFailure(stopped) && !unscopedFailure);
    if (!armed || stopped && !canReconcile || !remaining.size && !canReconcile) return Promise.resolve(snapshot());
    dirty = true;
    if (!reading) {
      reading = Promise.resolve().then(drain).finally(() => {
        reading = undefined;
        if (dirty && armed && (!stopped || canReconcile) && (remaining.size || canReconcile)) void wake();
      });
    }
    return reading.then(snapshot);
  }

  return {
    snapshot,
    wake,
    fail,
    disarm() { armed = false; dirty = false; return snapshot(); },
  };
}
