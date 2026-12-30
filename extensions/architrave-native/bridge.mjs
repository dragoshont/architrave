import { joinSession } from "@github/copilot-sdk/extension";
import { spawn } from "node:child_process";
import { readFileSync, lstatSync, realpathSync, openSync, fstatSync, closeSync, constants } from "node:fs";
import { createHash, randomUUID } from "node:crypto";
import { dirname, basename, join, resolve, relative, isAbsolute, sep } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createInterface } from "node:readline";

const ownPath = fileURLToPath(import.meta.url);
const installed = JSON.parse(readFileSync(join(dirname(ownPath), "installation.json"), "utf8"));
function verifyFile(path, expected) {
  const info = lstatSync(path);
  if (!info.isFile() || info.isSymbolicLink() ||
      createHash("sha256").update(readFileSync(path)).digest("hex") !== expected) {
    throw new Error(`Architrave trusted installation changed: ${path}`);
  }
}
verifyFile(ownPath, installed.extensionSha256);
verifyFile(installed.python, installed.pythonSha256);
for (const [path, digest] of Object.entries(installed.files)) verifyFile(path, digest);
const { createPoolReplenishment, normalizeDispatchOutcome, isLocalDispatchRefusal, appQueueError } = await import(pathToFileURL(
  join(installed.root, "extensions", "architrave-native", "pool_replenishment.mjs")).href);
const bridgePath = join(installed.root, "harness", "native_host.py");
const active = new Map();
const incrementalScopes = new Set();
const watchedPools = new Map();
let pendingDispatches = 0;
let semanticScope;
let session;

export function semanticReviewPrompt(prompt, files) {
  const value = prompt +
    "\nTracked regular source inventory (no recursive glob or directory view; search only these files):\n" +
    JSON.stringify(files);
  if (Buffer.byteLength(value, "utf8") > 65536)
    throw new Error("SEMANTIC_PROMPT_TOO_LARGE: declared implementation inventory exceeds the bounded host prompt");
  return value;
}

function pipe(request) {
  const firstLine = JSON.stringify(request) + "\n";
  if (Buffer.byteLength(firstLine) > 65536) throw new Error("Architrave bridge input exceeded bound");
  for (const [path, digest] of Object.entries(installed.files)) verifyFile(path, digest);
  verifyFile(installed.python, installed.pythonSha256);
  const child = spawn(installed.python, ["-I", "-S", bridgePath], {
    cwd: installed.root, stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
  });
  const queue = [];
  const waiting = [];
  let failure;
  let stderr = "";
  const lines = createInterface({ input: child.stdout });
  function fail(error) {
    failure = error;
    queue.length = 0;
    while (waiting.length) waiting.shift().reject(error);
  }
  lines.on("line", line => {
    if (failure) return;
    try {
      if (Buffer.byteLength(line) > 65536) throw new Error("Architrave bridge output exceeded bound");
      const value = JSON.parse(line);
      const waiter = waiting.shift();
      if (waiter) waiter.resolve(value);
      else queue.push(value);
    } catch (error) { fail(error); child.kill(); }
  });
  child.stderr.on("data", data => { stderr = (stderr + data.toString()).slice(-8192); });
  child.stdin.on("error", fail);
  child.stdout.on("error", fail);
  child.on("error", fail);
  const closed = new Promise(resolve => child.on("close", resolve));
  child.on("close", code => {
    failure ||= new Error(`Architrave bridge closed (${code}): ${stderr}`);
    if (waiting.length) fail(new Error(`Architrave bridge closed (${code}): ${stderr}`));
  });
  const next = () => queue.length ? Promise.resolve(queue.shift()) :
    failure ? Promise.reject(failure) : new Promise((resolve, reject) => waiting.push({ resolve, reject }));
  const send = value => {
    if (failure) throw failure;
    const line = JSON.stringify(value) + "\n";
    if (Buffer.byteLength(line) > 65536) throw new Error("Architrave bridge input exceeded bound");
    child.stdin.write(line);
  };
  child.stdin.write(firstLine);
  return { child, next, send, close: async () => { child.stdin.end(); await closed; lines.close(); } };
}

async function hostTasks() {
  if (!session.rpc.tasks?.startAgent || !session.rpc.tasks?.list || !session.rpc.tasks?.cancel) {
    throw new Error("NATIVE_HOST_REQUIRED: this Copilot host lacks structured tasks RPC; no shell fallback");
  }
  const tasks = (await session.rpc.tasks.list()).tasks;
  if (!Array.isArray(tasks)) throw new Error("NATIVE_HOST_FAILED: joined host task listing was invalid");
  return tasks;
}

function hostTaskInventory(tasks) {
  return tasks.filter(task => task.type === "agent").map(task => ({
    id: task.id, type: task.type, status: task.status,
    description: typeof task.description === "string" ? task.description : "",
  }));
}

function observeTask(maxTurns, requireCompletion = false) {
  const records = new Map();
  let id, fresh, resolve, reject, timer, outcome;
    let reading = false;
    let dirty = false;
    let done = false;
    let cancellationRequested = false;
    const finish = (error, value) => {
      if (done) return;
      done = true;
      outcome = { error, value };
      unsubscribe();
      clearTimeout(timer);
      if (error && reject) reject(error);
      else if (resolve) resolve(value);
    };
    const enforceTurns = () => {
      if (!id || cancellationRequested || (records.get(id)?.turns || 0) < maxTurns) return;
      cancellationRequested = true;
      void Promise.resolve().then(() => session.rpc.tasks.cancel({ id })).then(outcome => {
        if (!outcome.cancelled) finish(new Error("Host turn-budget cancellation was not confirmed"));
      }).catch(error => finish(error));
    };
    const inspect = async () => {
      if (done || !id) return;
      if (reading) { dirty = true; return; }
      reading = true;
      try {
        if (records.get(id)?.error) throw records.get(id).error;
        const task = (await hostTasks()).find(task => task.id === id && task.type === "agent");
        if (!task) finish(new Error("Joined host lost the admitted task"));
        else if (task.status === "running") {
          const record = records.get(id) || {};
          if (!record.actualStartedAt) records.set(id, { ...record,
            actualStartedAt: new Date().toISOString(), startEvidence: "joined tasks RPC observed running" });
        }
        else if (["completed", "idle", "failed", "cancelled"].includes(task.status) &&
                 (fresh(task) || cancellationRequested && task.status === "cancelled") &&
                 (!requireCompletion || records.get(id)?.completionEvent ||
                   ["failed", "cancelled"].includes(task.status))) {
          const record = records.get(id) || {};
          finish(null, { ...task, ...record, turnsObserved: record.turns || null,
            budgetStop: cancellationRequested ? "turns" : null });
        }
      } catch (error) { finish(error); }
      finally {
        reading = false;
        if (dirty && !done) { dirty = false; void inspect(); }
      }
    };
    const unsubscribe = session.on(event => {
      if (done) return;
      if (event.agentId && (!id || event.agentId === id) && event.type === "assistant.turn_start") {
        const record = records.get(event.agentId) || { turns: 0 };
        record.turns = (record.turns || 0) + 1;
        record.actualStartedAt ||= event.timestamp || new Date().toISOString();
        record.startEvidence ||= "joined assistant.turn_start event";
        records.set(event.agentId, record);
        enforceTurns();
      }
      if (event.agentId && (!id || event.agentId === id) && ["subagent.completed", "subagent.failed"].includes(event.type)) {
        const data = event.data && typeof event.data === "object" ? event.data : {};
        const completionEvent = {
          id: event.id, type: event.type, agentId: event.agentId, timestamp: event.timestamp,
          ephemeral: Boolean(event.ephemeral), cancelled: Boolean(data.cancelled),
          toolCallId: data.toolCallId, agentName: data.agentName,
          firstDispatchedModel: data.firstDispatchedModel || null,
          modelSelectionSource: data.modelSelectionSource || null,
        };
        const previous = records.get(event.agentId)?.completionEvent;
        if (previous && JSON.stringify(previous) !== JSON.stringify(completionEvent)) {
          const error = new Error("Conflicting host completion provenance");
          records.set(event.agentId, { ...records.get(event.agentId), error });
          if (id === event.agentId) finish(error);
          return;
        }
        records.set(event.agentId, { ...records.get(event.agentId),
          usageTotal: data.totalTokens ?? null,
          totalToolCalls: data.totalToolCalls ?? null,
          effectiveModel: data.firstDispatchedModel || data.model || null, completionEvent });
      }
      if (event.type === "session.background_tasks_changed" || event.type.startsWith("subagent.")) {
        void inspect();
      }
    });
  return {
    wait(owner, deadline, isFresh) {
      id = owner;
      fresh = isFresh;
      for (const key of records.keys()) if (key !== id) records.delete(key);
      return new Promise((yes, no) => {
        resolve = yes;
        reject = no;
        if (done) {
          if (outcome.error) no(outcome.error);
          else yes(outcome.value);
          return;
        }
        timer = setTimeout(() => finish(null, null), Math.max(0, deadline - Date.now()));
        enforceTurns();
        void inspect();
      });
    },
    close() { finish(new Error("Native observation closed")); },
  };
}

function result(value) {
  return { textResultForLlm: JSON.stringify(value),
    resultType: value.error || value.status === "failed" || ["FAIL", "BLOCKED", "failed"].includes(value.result?.status) ? "failure" : "success" };
}

const HARD_CHILD_CAP = 20;

export async function incrementalDispatch(taskIds, inspect, dispatch, signal) {
  const remaining = new Set(taskIds);
  const running = new Map();
  const outcomes = [];
  const attempted = new Set();
  let held = [];
  let stopped;
  while (remaining.size || running.size) {
    if (!stopped && !signal?.aborted && remaining.size) {
      try {
        const reading = await inspect([...remaining]);
        held = reading.held;
        let slots = Math.max(0, reading.slots);
        for (const packet of reading.ready) {
          if (stopped || signal?.aborted) break;
          if (!slots || !remaining.has(packet.taskId) || attempted.has(packet.taskId)) continue;
          remaining.delete(packet.taskId);
          attempted.add(packet.taskId);
          slots--;
          const pending = Promise.resolve().then(() => dispatch(packet)).then(
            outcome => {
              outcome = normalizeDispatchOutcome(outcome);
              if (outcome.error && !isLocalDispatchRefusal(outcome.error)) stopped ||= outcome.error;
              return { taskId: packet.taskId, discoveredAt: packet.discoveredAt ?? null,
                readinessObservedAt: packet.readinessObservedAt ?? null, outcome };
            },
            error => {
              const outcome = thrownFailure(error);
              if (!isLocalDispatchRefusal(outcome.error)) stopped ||= outcome.error;
              return { taskId: packet.taskId, outcome };
            });
          running.set(packet.taskId, pending);
        }
      } catch (error) {
        stopped = thrownFailure(error).error;
      }
    }
    if (!running.size) break;
    const settled = await Promise.race(running.values());
    running.delete(settled.taskId);
    outcomes.push(settled);
    if (settled.outcome.error && !isLocalDispatchRefusal(settled.outcome.error))
      stopped = settled.outcome.error;
  }
  if (stopped || signal?.aborted) held = [...remaining].map(taskId => ({
    taskId, code: stopped?.code || "NATIVE_ABORTED",
    reason: stopped?.message || "Invocation aborted; no further requests" }));
  return { outcomes, ...(stopped ? { error: stopped } : {}), held: held.filter(item => remaining.has(item.taskId)),
    remainingTaskIds: [...remaining], aborted: Boolean(signal?.aborted),
    limit: "Finite supplied Run scope only; no automatic retry, acceptance, or busy-sidebar steering." };
}

// workers.maxParallel in the target repository's architrave.config.json; default 3, never above 20.
function childCap(repo) {
  let value;
  try {
    value = JSON.parse(readFileSync(join(repo, "architrave.config.json"), "utf8")).workers?.maxParallel;
  } catch (error) {
    if (error.code === "ENOENT") return 3;
    throw new Error("NATIVE_CONFIG_INVALID: cannot read workers.maxParallel", { cause: error });
  }
  if (value === undefined) return 3;
  if (!Number.isInteger(value) || value < 1)
    throw new Error("NATIVE_CONFIG_INVALID: workers.maxParallel must be a positive integer");
  return Math.min(HARD_CHILD_CAP, value);
}

// REQ-97: every dispatch await is bounded. Preflight precedes the lease deadline, so it has a fixed bound.
const PREFLIGHT_MS = 30000;
const RECOVERY_MS = 5000;
// #47: a thrown single dispatch and a batch packet report one shape: the "CODE: message" prefix, else the
// generic host failure, and the stage the dispatch recorded (preflight before admission).
function thrownFailure(error) {
  const message = String(error?.message ?? error);
  const code = /^([A-Z][A-Z_]+): /.exec(message)?.[1] ?? (error?.aborted ? "NATIVE_ABORTED" : "NATIVE_HOST_FAILED");
  return { status: "failed", error: { code, stage: error?.stage || "preflight", message } };
}

function staged(stage, error) {
  return Object.assign(new Error(String(error?.message ?? error)),
    { stage: error?.stage || stage, timedOut: Boolean(error?.timedOut), aborted: Boolean(error?.aborted) });
}
function bounded(work, stage, until, { signal, clock = Date.now } = {}) {
  let timer;
  const pending = Promise.resolve().then(() => work);
  pending.catch(() => {});
  let abort;
  const races = [pending, new Promise((_, reject) => {
    timer = setTimeout(() => reject(Object.assign(
      new Error(`NATIVE_STAGE_TIMEOUT: ${stage} did not settle within the dispatch deadline`), { stage, timedOut: true })),
    Math.max(0, until - clock()));
    timer.unref?.();
  })];
  if (signal) races.push(new Promise((_, reject) => {
    abort = () => reject(Object.assign(new Error(`NATIVE_ABORTED: ${stage} was aborted`), { stage, aborted: true }));
    if (signal.aborted) abort();
    else signal.addEventListener("abort", abort, { once: true });
  }));
  return Promise.race(races).catch(error => { throw staged(stage, error); }).finally(() => {
    clearTimeout(timer);
    if (abort) signal.removeEventListener("abort", abort);
  });
}

// A cancel acknowledgement is a request receipt, not a terminal state. Without a confirmed removal, ownership is
// released only after the joined host lists the owner as no longer running, re-read within the same bound.
async function observedStopped(id, until) {
  for (;;) {
    const listed = (await bounded(hostTasks(), "cleanup", until)).find(task => task.id === id);
    if (!listed || listed.status !== "running") return true;
    if (Date.now() + 50 >= until) return false;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
}
const NOT_TERMINAL = "Host acknowledged cancellation but still lists the owner running; not terminal";

// Cancel/remove the dispatch host owner. Confirmation is only what the host returned within the bound.
async function settleDispatch(entry, until, { stop, remove, closeBridge = true }) {
  const errors = [];
  if (!entry.hostTaskId) {
    if (entry.admissionPending) errors.push("admission: host start is unresolved; owner unknown, host-side admission may still complete");
  } else {
    try {
      if (stop && !entry.stopped) {
        const outcome = await bounded(session.rpc.tasks.cancel({ id: entry.hostTaskId }), "cleanup", until);
        if (!outcome?.cancelled) throw staged("cleanup", "Host cancellation was not confirmed");
        if (!remove && !await observedStopped(entry.hostTaskId, until)) throw staged("cleanup", NOT_TERMINAL);
        entry.cancelled = entry.stopped = true;
      }
      if (remove && !entry.hostRemoved) {
        const removed = await bounded(session.rpc.tasks.remove({ id: entry.hostTaskId }), "cleanup", until);
        if (!removed?.removed) throw staged("cleanup", "Host removal was not confirmed");
        entry.hostRemoved = true;
      }
    } catch (error) { errors.push(`host cleanup: ${error.message}`); }
  }
  if (closeBridge && !entry.bridgeClosed) {
    try {
      await bounded(entry.connection.close(), "cleanup", until);
      entry.bridgeClosed = true;
    } catch (error) {
      entry.connection.child.kill();
      errors.push(`bridge cleanup: ${error.message}`);
    }
  }
  return errors;
}

async function finishLateAdmission(entry, hostTaskId) {
  if (entry.lateCleanup) return entry.lateCleanup;
  entry.lateCleanup = (async () => {
    const until = Date.now() + RECOVERY_MS;
    try {
      entry.hostTaskId = hostTaskId;
      entry.unknownOwner = false;
      entry.connection.send({ status: "admitted", hostTaskId });
      const bound = await bounded(entry.connection.next(), "binding", until);
      if (bound.status !== "bound") throw new Error(bound.error?.message || "Run did not bind the late host owner");
      entry.nativeBound = true;
      const errors = await settleDispatch(entry, until,
        { stop: true, remove: !entry.ownerHandle, closeBridge: false });
      if (errors.length || !entry.cancelled) throw new Error(errors.join("; ") || "late owner cancellation was not confirmed");
      entry.connection.send({ hostTaskId, hostStatus: "cancelled", text: "Admission resolved after abort",
        cancellationConfirmed: true, removalConfirmed: Boolean(entry.hostRemoved), reusedOwner: Boolean(entry.ownerHandle) });
      entry.candidate = await bounded(entry.connection.next(), "persistence", until);
      await bounded(entry.connection.close(), "cleanup", until);
      entry.bridgeClosed = true;
      if (active.get(entry.key) === entry) active.delete(entry.key);
    } catch (error) {
      entry.recoveryPending = true;
      entry.recoveryError = String(error.message ?? error);
    }
  })();
  return entry.lateCleanup;
}

function reconcileDispatch(entry) {
  if (!entry.reconciliation) {
    entry.reconciliation = reconcileDispatchOnce(entry).finally(() => {
      entry.reconciliation = undefined;
    });
  }
  return entry.reconciliation;
}

async function reconcileDispatchOnce(entry) {
  if (entry.lateCleanup) {
    const cleanup = entry.lateCleanup;
    await cleanup;
    if (entry.lateCleanup === cleanup) entry.lateCleanup = undefined;
    if (entry.recoveryError) return { status: "failed", cancelled: false,
      hostCancellationConfirmed: Boolean(entry.cancelled), hostRemovalConfirmed: Boolean(entry.hostRemoved),
      hostTaskId: entry.hostTaskId, recoveryOwner: entry.hostTaskId,
      error: { code: "NATIVE_RECOVERY_PENDING", stage: entry.stage || "cleanup", message: entry.recoveryError },
      cleanup: { confirmed: false, errors: [entry.recoveryError] } };
    return { status: "ok", cancelled: Boolean(entry.cancelled),
      hostCancellationConfirmed: Boolean(entry.cancelled), hostRemovalConfirmed: Boolean(entry.hostRemoved),
      hostTaskId: entry.hostTaskId, recoveryOwner: entry.hostTaskId,
      cleanup: { confirmed: true, errors: [] },
      ...(entry.candidate ? { adopted: true, candidate: entry.candidate } : {}) };
  }
  const until = Date.now() + RECOVERY_MS;
  const errors = [];
  if (entry.bindingPromise && !entry.nativeBound) {
    try {
      const bound = await bounded(entry.bindingPromise, "binding", until);
      if (bound.status !== "bound") throw new Error(bound.error?.message || "Run owner binding was not confirmed");
      entry.nativeBound = true;
    } catch (error) {
      return { status: "failed", cancelled: false, hostCancellationConfirmed: Boolean(entry.cancelled),
        hostRemovalConfirmed: Boolean(entry.hostRemoved), recoveryOwner: entry.hostTaskId,
        error: { code: "NATIVE_RECOVERY_PENDING", stage: "binding", message: String(error.message ?? error) },
        cleanup: { confirmed: false, errors: [String(error.message ?? error)] } };
    }
  }
  let ownerListing;
  // The host listing is not authoritative absence. Adopt only by the attempt marker sent with startAgent.
  if (entry.unknownOwner && !entry.hostTaskId && !entry.admissionPending) {
    try {
      const tasks = await bounded(hostTasks(), "cleanup", until);
      const others = new Set([...active.values()].filter(other => other !== entry).map(other => other.hostTaskId));
      const matches = tasks.filter(task => task.type === "agent" && entry.attemptMarker &&
        !entry.preflightHostTaskIds?.has(task.id) &&
        task.description === entry.attemptMarker && !others.has(task.id));
      if (matches.length === 1) {
        entry.hostTaskId = matches[0].id;
        entry.unknownOwner = false;
        ownerListing = "adopted";
      } else {
        ownerListing = matches.length ? "ambiguous" : "unresolved";
        errors.push(matches.length ?
          "host cleanup listing: multiple tasks carry this attempt identity" :
          `host cleanup listing: no task carries attempt ${entry.attemptId}; absence is unconfirmed`);
      }
    } catch (error) { errors.push(`host cleanup listing: ${error.message}`); }
  }
  errors.push(...await settleDispatch(entry, until, { stop: true, remove: !entry.ownerHandle,
    closeBridge: !(entry.unknownOwner || entry.nativeBound && !entry.candidate ||
      ownerListing === "adopted" && !entry.nativeBound) }));
  if (entry.unknownOwner && !entry.hostTaskId && !errors.length) {
    errors.push("admission: host start failed; any created owner is unknown");
  }
  if (errors.length) return { status: "failed", cancelled: false, hostCancellationConfirmed: Boolean(entry.cancelled),
    hostRemovalConfirmed: Boolean(entry.hostRemoved),
    error: { code: "NATIVE_RECOVERY_PENDING", stage: entry.hostTaskId || entry.unknownOwner ? "cleanup" : "admission",
      message: errors.join("; ") },
    ...(entry.hostTaskId ? { hostTaskId: entry.hostTaskId, recoveryOwner: entry.hostTaskId } : {}),
    cleanup: { confirmed: false, errors } };
  if (entry.nativeBound && entry.hostTaskId && entry.cancelled &&
      (entry.hostRemoved || entry.ownerHandle) && !entry.candidate) {
    try {
      if (!entry.observationSent) {
        entry.connection.send({
          ...(entry.pendingObservation || {
            hostTaskId: entry.hostTaskId, hostStatus: "cancelled", text: "Native owner reconciled",
            reusedOwner: Boolean(entry.ownerHandle),
          }),
          ...(entry.pendingObservation && Date.now() >= entry.deadline ? { hostStatus: "cancelled" } : {}),
          cancellationConfirmed: Boolean(entry.cancelled), removalConfirmed: Boolean(entry.hostRemoved),
        });
        entry.observationSent = true;
        entry.persistencePromise = entry.connection.next();
      }
      entry.candidate = await bounded(entry.persistencePromise, "persistence", until);
    } catch (error) {
      return { status: "failed", cancelled: false, hostCancellationConfirmed: Boolean(entry.cancelled),
        hostRemovalConfirmed: Boolean(entry.hostRemoved), hostTaskId: entry.hostTaskId,
        recoveryOwner: entry.hostTaskId,
        error: { code: "NATIVE_RECOVERY_PENDING", stage: error.stage || "persistence",
          message: String(error.message ?? error) },
        cleanup: { confirmed: false, errors: [String(error.message ?? error)] } };
    }
  }
  if (ownerListing === "adopted" && !entry.nativeBound) {
    try {
    entry.connection.send({ status: "admitted", hostTaskId: entry.hostTaskId });
    const bound = await bounded(entry.connection.next(), "binding", until);
    if (bound.status !== "bound") throw new Error(bound.error?.message || "Run did not bind the reconciled host owner");
    entry.nativeBound = true;
    entry.connection.send({ hostTaskId: entry.hostTaskId, hostStatus: "cancelled", text: "Reconciled native owner",
      cancellationConfirmed: true, removalConfirmed: Boolean(entry.hostRemoved),
      reusedOwner: Boolean(entry.ownerHandle) });
    entry.observationSent = true;
    entry.persistencePromise = entry.connection.next();
    entry.candidate = await bounded(entry.persistencePromise, "persistence", until);
    } catch (error) {
    return { status: "failed", cancelled: false, hostCancellationConfirmed: Boolean(entry.cancelled),
      hostRemovalConfirmed: Boolean(entry.hostRemoved), recoveryOwner: entry.hostTaskId,
      error: { code: "NATIVE_RECOVERY_PENDING", stage: error.stage || "persistence", message: String(error.message ?? error) },
      cleanup: { confirmed: false, errors: [String(error.message ?? error)] } };
    }
  }
  if (!entry.bridgeClosed) {
    try { await bounded(entry.connection.close(), "cleanup", until); entry.bridgeClosed = true; }
    catch (error) {
      entry.connection.child.kill();
      entry.recoveryPending = true;
      return { status: "failed", cancelled: false, hostCancellationConfirmed: Boolean(entry.cancelled),
        hostRemovalConfirmed: Boolean(entry.hostRemoved), recoveryOwner: entry.hostTaskId,
        error: { code: "NATIVE_RECOVERY_PENDING", stage: "cleanup", message: String(error.message ?? error) },
        cleanup: { confirmed: false, errors: [String(error.message ?? error)] } };
    }
  }
  if (active.get(entry.key) === entry) active.delete(entry.key);
  return { status: "ok", cancelled: Boolean(entry.cancelled), hostCancellationConfirmed: Boolean(entry.cancelled),
    hostRemovalConfirmed: Boolean(entry.hostRemoved),
    hostTaskId: entry.hostTaskId, recoveryOwner: entry.hostTaskId, cleanup: { confirmed: true, errors: [] },
    ...(ownerListing ? { ownerListing } : {}),
    ...(entry.candidate ? { adopted: true, candidate: entry.candidate } : {}) };
}

async function withAdmission(operation) {
  if (pendingDispatches >= HARD_CHILD_CAP) throw new Error(`CHILD_LIMIT: ${HARD_CHILD_CAP} dispatches already admitted`);
  pendingDispatches += 1;
  try { return await operation(); }
  finally { pendingDispatches -= 1; }
}

const identitySchema = {
  repo: { type: "string", description: "Absolute adopted repository path" },
  run_id: { type: "string" },
  task_id: { type: "string" },
};
function request(args, action, invocation) {
  if (invocation.sessionId !== session.sessionId) throw new Error("Native host owner mismatch");
  if (!isAbsolute(args.repo)) throw new Error("Repository path must be absolute");
  const repo = realpathSync(args.repo);
  if (inside(repo, installed.root)) {
    throw new Error("Trusted native installation cannot be inside the target repository");
  }
  return { repo, action, runId: args.run_id, taskId: args.task_id, owner: session.sessionId,
    nativeInstallation: { version: installed.version, extensionSha256: installed.extensionSha256,
      provenance: "executing user-installed extension manifest; pinned files rechecked" } };
}

function inside(root, path) {
  const suffix = relative(root, path);
  return suffix !== ".." && !suffix.startsWith(`..${sep}`) && !isAbsolute(suffix);
}

function workKey(input) {
  return JSON.stringify([input.repo, input.runId, input.taskId]);
}

async function nativeCapacity(args, invocation, tasks, until) {
  const connection = pipe({ ...request(args, "capacity", invocation), hostTasks: hostTaskInventory(tasks) });
  try {
    const response = await bounded(connection.next(), "preflight", until,
      { signal: invocation.signal, clock: () => performance.now() });
    if (response.status !== "ok" || !Array.isArray(response.result?.unresolvedAttemptIds))
      throw staged("preflight", response.error?.message || "canonical native capacity could not be read");
    return response.result.unresolvedAttemptIds;
  } finally {
    const remaining = Math.max(0, until - performance.now());
    try { await bounded(connection.close(), "cleanup", Date.now() + remaining); }
    catch { connection.child.kill(); }
  }
}

async function reconcileNativeRequest(args, action, invocation, extra = {}) {
  const until = Date.now() + RECOVERY_MS;
  const tasks = await bounded(hostTasks(), "preflight", until, { signal: invocation.signal });
  const hostWorkers = {
    visibility: "OBSERVED", source: "joined supported tasks RPC, this session only",
    observedAt: new Date().toISOString(),
    activeCount: tasks.filter(task => task.type === "agent" && task.status === "running").length,
    idleProven: false, allSessionsObserved: false,
  };
  const connection = pipe({ ...request(args, action, invocation), ...extra,
    ...(action === "recover" ? { hostWorkers } : {}), hostTasks: hostTaskInventory(tasks) });
  try {
    const response = await bounded(connection.next(), "preflight", until, { signal: invocation.signal });
    if (response.status !== "recovery-required") return response;
    const cleanupUntil = until;
    const owners = [];
    for (const target of response.targets) {
      const owner = { attemptId: target.attemptId, hostTaskId: target.hostTaskId,
        cancellationConfirmed: false, removalConfirmed: false, error: null };
      try {
        const cancelled = await bounded(session.rpc.tasks.cancel({ id: target.hostTaskId }), "cleanup", cleanupUntil);
        owner.cancellationConfirmed = cancelled?.cancelled === true;
        if (owner.cancellationConfirmed && !target.removeRequired
            && !await observedStopped(target.hostTaskId, cleanupUntil)) {
          owner.cancellationConfirmed = false;
          owner.error = NOT_TERMINAL;
        }
        if (owner.cancellationConfirmed && target.removeRequired) {
          const removed = await bounded(session.rpc.tasks.remove({ id: target.hostTaskId }), "cleanup", cleanupUntil);
          owner.removalConfirmed = removed?.removed === true;
          if (!owner.removalConfirmed) owner.error = removed?.error || "Host removal was not confirmed";
        }
        if (!owner.cancellationConfirmed) owner.error ||= cancelled?.error || "Host cancellation was not confirmed";
      } catch (error) { owner.error = String(error.message ?? error); }
      owners.push(owner);
    }
    connection.send({ status: "reconciled", owners });
    return await bounded(connection.next(), "persistence", cleanupUntil, { signal: invocation.signal });
  } finally {
    try { await bounded(connection.close(), "cleanup", Date.now() + RECOVERY_MS); }
    catch { connection.child.kill(); }
  }
}

function dispatchConflict(entry) {
  return result({ status: "failed", hostCancellationConfirmed: Boolean(entry.cancelled),
    hostRemovalConfirmed: Boolean(entry.hostRemoved),
    error: entry.recoveryPending ? { code: "NATIVE_RECOVERY_PENDING", stage: entry.stage,
      message: "An earlier dispatch of this WorkPacket has unresolved admission or cleanup; reconcile it with architrave_native_cancel instead of redispatching" } :
      { code: "NATIVE_DISPATCH_ACTIVE", stage: entry.stage, message: "This WorkPacket is already being dispatched by this bridge" },
    ...(entry.hostTaskId ? { hostTaskId: entry.hostTaskId, recoveryOwner: entry.hostTaskId } : {}) });
}

const tools = [
  {
    name: "architrave_native_dispatch",
    description: "Dispatch one bounded canonical WorkPacket through the joined host. Candidate only; independent gates required. Model pin only when explicitly supplied by the user; otherwise host inheritance.",
    parameters: { type: "object", properties: { ...identitySchema,
      reqs: { type: "array", items: { type: "string", pattern: "^REQ-[A-Za-z0-9_.-]+$" }, minItems: 1, uniqueItems: true, description: "Canonical task REQ ids; required when repository requirements are configured" },
      owner_handle: { type: "string", description: "Optional retained idle owner already bound to this same canonical task/objective; never repurpose another task's context" },
      model: { type: "string", description: "Optional explicit USER-requested host model pin; omit to inherit host settings" },
      retry_hypothesis: { type: "string", description: "New bounded hypothesis required for an intentional retry without new observed evidence" },
      routed_blocker: { type: "string", pattern: "^[0-9a-f]{64}$", description: "Exact pending blocker fingerprint from architrave_native_routes or a candidate's ownership report; routes that correction to this responsible task once. A completed dispatch also admits one actionable route itself (routedFollowUp)" },
    }, required: ["repo", "run_id", "task_id"], additionalProperties: false },
    handler: async (args, invocation) => {
      if (invocation.signal?.aborted) return result({ status: "failed",
        error: { code: "NATIVE_ABORTED", stage: "preflight", message: "Dispatch was aborted before preflight" },
        hostCancellationConfirmed: false, hostRemovalConfirmed: false });
      let dispatchStage = "preflight";
      try { return await withAdmission(async () => {
      const input = request(args, "dispatch", invocation);
      if (typeof session.rpc.tasks?.[args.owner_handle ? "sendMessage" : "remove"] !== "function")
        throw new Error(`NATIVE_HOST_REQUIRED: dispatch requires tasks.${args.owner_handle ? "sendMessage" : "remove"} before admission`);
      const key = workKey(input);
      const retained = active.get(key);
      if (retained?.dispatch) return dispatchConflict(retained);
      const preflightUntil = performance.now() + PREFLIGHT_MS;
      let tasks;
      try { tasks = await bounded(hostTasks(), "preflight", preflightUntil,
        { signal: invocation.signal, clock: () => performance.now() }); }
      catch (error) {
        if (!error.timedOut && String(error.message).startsWith("NATIVE_HOST_REQUIRED")) throw error;
        return result({ status: "failed", hostCancellationConfirmed: false,
          error: { code: error.aborted ? "NATIVE_ABORTED" : "NATIVE_HOST_FAILED",
            stage: "preflight", message: String(error.message) } });
      }
      let unresolvedAttemptIds;
      try { unresolvedAttemptIds = await nativeCapacity(args, invocation, tasks, preflightUntil); }
      catch (error) {
        return result({ status: "failed", hostCancellationConfirmed: false,
          error: { code: error.aborted ? "NATIVE_ABORTED" : "NATIVE_HOST_FAILED",
            stage: "preflight", message: String(error.message ?? error) } });
      }
      const concurrent = active.get(key);
      if (concurrent?.dispatch) return dispatchConflict(concurrent);
      if (semanticScope) throw new Error("SEMANTIC_REVIEW_BUSY: frozen review owns this joined session");
      const owned = new Set([...active.values()].map(entry => entry.hostTaskId));
      const outside = tasks.filter(task => task.type === "agent" && task.status === "running" && !owned.has(task.id)).length;
      const currentAttempts = new Set([...active.values()].map(entry => entry.attemptId).filter(Boolean));
      const retainedReservations = [...active.values()].filter(entry => entry.dispatch && entry.recoveryPending).length;
      const unseenReservations = unresolvedAttemptIds.filter(attemptId => !currentAttempts.has(attemptId)).length;
      const cap = childCap(input.repo);
      if (outside + retainedReservations + unseenReservations + pendingDispatches > cap) {
        throw new Error(`CHILD_LIMIT: ${cap} active host children already exist, including child-originated work (workers.maxParallel)`);
      }
      if (args.owner_handle && !tasks.some(task => task.id === args.owner_handle && task.type === "agent" && task.status === "idle")) {
        throw new Error("Existing owner must be an idle native agent in the current joined host session");
      }
      const connection = pipe({ ...input, reqs: args.reqs, retryHypothesis: args.retry_hypothesis,
        ownerHandle: args.owner_handle, routedBlocker: args.routed_blocker, hostTasks: hostTaskInventory(tasks) });
      // REQ-97: the entry (recovery identity) is registered before preflight and kept until reconciled
      // whenever admission was attempted, so a late or lost host result is adopted rather than redispatched.
      const entry = { key, dispatch: true, connection, repo: input.repo, ownerHandle: args.owner_handle,
        stage: "preflight", cancelled: false,
        preflightHostTaskIds: new Set(tasks.filter(task => task.type === "agent" && typeof task.id === "string")
          .map(task => task.id)) };
      active.set(key, entry);
      let timeout;
      let cleanupUntil;
      let observer;
      try {
        const prepared = await bounded(connection.next(), "preflight", preflightUntil,
          { signal: invocation.signal, clock: () => performance.now() });
        if (prepared.status !== "prepared") {
          if (active.get(key) === entry) active.delete(key);
          await bounded(connection.close(), "cleanup", Date.now() + RECOVERY_MS).catch(() => connection.child.kill());
          entry.bridgeClosed = true;
          return result(prepared);
        }
        // The lease expiry bounds every stage after preflight (which has its own fixed bound); the main
        // stages stop early to reserve a cleanup budget.
        entry.prompt = prepared.prompt;
        entry.attemptId = prepared.binding?.workerId;
        if (typeof entry.attemptId !== "string" || !entry.attemptId) {
          throw staged("preflight", "Run did not provide a persisted native attempt identity");
        }
        entry.attemptMarker = `Architrave native attempt:${entry.attemptId}`;
        const dispatchedAt = Date.now();
        const deadline = Date.parse(prepared.expiresAt);
        entry.deadline = deadline;
        const reserve = Math.min(5000, Math.max(1000, 0.2 * (deadline - Date.now())));
        const mainUntil = deadline - reserve;
        cleanupUntil = Math.max(deadline, Date.now()) + RECOVERY_MS;
        observer = observeTask(prepared.maxTurns);
        if (invocation.signal?.aborted) throw Object.assign(
          staged("admission", "Dispatch was aborted before admission"), { aborted: true });
        if (!Number.isFinite(deadline) || Date.now() >= mainUntil)
          throw staged("admission", "WorkPacket lease expired before host admission");
        entry.stage = "admission";
        dispatchStage = entry.stage;
        entry.admissionStarted = entry.admissionPending = true;
        if (!args.owner_handle) entry.unknownOwner = true;
        if (args.owner_handle) entry.hostTaskId = args.owner_handle;
        connection.send({ status: "starting", attemptId: entry.attemptId });
        const start = (async () => {
          if (args.owner_handle) {
            const sent = await session.rpc.tasks.sendMessage({ id: args.owner_handle, message: prepared.prompt });
            if (!sent?.sent) throw new Error(sent?.error || "Host rejected WorkPacket delivery");
            return args.owner_handle;
          }
          const admitted = await session.rpc.tasks.startAgent({
            agentType: prepared.agentType, prompt: prepared.prompt,
            name: `Architrave ${args.task_id} ${entry.attemptId}`,
            description: entry.attemptMarker,
            ...(args.model ? { model: args.model } : {}),
          });
          return admitted.agentId;
        })();
        start.then(id => {
          if (typeof id !== "string" || !id) {
            entry.admissionPending = false;
            return;
          }
          entry.hostTaskId = id;
          entry.unknownOwner = false;
          entry.admissionPending = false;
          if (entry.abandoned) void finishLateAdmission(entry, id);
        }, () => {
          entry.admissionPending = false;
          if (!args.owner_handle) entry.unknownOwner = true; // The start may have created a host child anyway.
        });
        const hostTaskId = await bounded(start, "admission", mainUntil, { signal: invocation.signal });
        if (typeof hostTaskId !== "string" || !hostTaskId) throw staged("admission", "Host returned no owner identity");
        connection.send({ status: "admitted", hostTaskId });
        entry.acknowledgedAt = new Date().toISOString();
        entry.stage = "binding";
        dispatchStage = entry.stage;
        const bindingReply = connection.next();
        entry.bindingPromise = bindingReply;
        entry.bindingPending = true;
        bindingReply.finally(() => { entry.bindingPending = false; }).catch(() => {});
        bindingReply.then(bound => { entry.nativeBound = bound.status === "bound"; }, () => {});
        const bound = await bounded(bindingReply, "binding", mainUntil, { signal: invocation.signal });
        if (bound.status !== "bound") throw staged("binding", bound.error?.message || "Run rejected host admission");
        entry.nativeBound = true;
        entry.stage = "observation";
        dispatchStage = entry.stage;
        const observation = observer.wait(hostTaskId, mainUntil, task => !args.owner_handle ||
          task.prompt === prepared.prompt && Date.parse(task.idleSince || task.completedAt || "") >= dispatchedAt);
        let observed = await bounded(observation, "observation", deadline, { signal: invocation.signal });
        if (!observed || !["completed", "idle", "failed", "cancelled"].includes(observed.status)) {
          timeout = true;
          observed = { id: hostTaskId, status: "cancelled", error: "WorkPacket time budget exceeded", budgetStop: "time" };
        }
        const text = String(observed.result || observed.latestResponse || observed.error || "").slice(0, 8192);
        entry.pendingObservation = {
          hostTaskId, hostStatus: observed.status, text, reusedOwner: Boolean(args.owner_handle),
          requestedModel: args.model || null, effectiveModel: observed.effectiveModel || observed.resolvedModel || null,
          usageTotal: observed.usageTotal ?? null, totalToolCalls: observed.totalToolCalls ?? null,
          turnsObserved: observed.turnsObserved ?? null, budgetStop: observed.budgetStop ?? null,
          dispatchRequestedAt: new Date(dispatchedAt).toISOString(), acknowledgedAt: entry.acknowledgedAt,
          actualStartedAt: observed.actualStartedAt || null, startEvidence: observed.startEvidence || null,
        };
        entry.stage = "cleanup";
        dispatchStage = entry.stage;
        cleanupUntil = Date.now() + RECOVERY_MS;
        const errors = await settleDispatch(entry, cleanupUntil,
          { stop: !args.owner_handle || timeout, remove: !args.owner_handle, closeBridge: false });
        if (errors.length) throw staged("cleanup", errors.join("; "));
        connection.send({ ...entry.pendingObservation,
          cancellationConfirmed: Boolean(entry.cancelled), removalConfirmed: Boolean(entry.hostRemoved) });
        entry.observationSent = true;
        entry.stage = "persistence";
        dispatchStage = entry.stage;
        const persisted = connection.next();
        entry.persistencePromise = persisted;
        persisted.then(candidate => { entry.candidate = candidate; }, () => {}); // A late reply is still adopted.
        // #47: host cleanup, Run persistence and bridge close each get their own recovery budget, so a slow
        // removal cannot consume the time a contended Run lock needs (every phase stays individually bounded).
        const candidate = await bounded(persisted, "persistence", Date.now() + RECOVERY_MS);
        entry.candidate = candidate;
        entry.stage = "cleanup";
        dispatchStage = entry.stage;
        await bounded(connection.close(), "cleanup", Date.now() + RECOVERY_MS);
        entry.bridgeClosed = true;
        if (active.get(key) === entry) active.delete(key);
        return result({ ...candidate, hostTaskId, hostCancellationConfirmed: Boolean(entry.cancelled),
          hostRemovalConfirmed: Boolean(entry.hostRemoved), timedOut: Boolean(timeout), effort: prepared.effort });
      } catch (error) {
        const stage = error.stage || entry.stage;
        cleanupUntil = Math.min(cleanupUntil ?? Infinity, Date.now() + RECOVERY_MS);
        entry.abandoned = entry.recoveryPending = true;
        entry.stage = stage;
        if (error.aborted && stage === "admission" && entry.hostTaskId && !entry.nativeBound) {
          await finishLateAdmission(entry, entry.hostTaskId);
        }
        if (stage === "binding" && entry.bindingPromise) {
          try {
            const bound = await bounded(entry.bindingPromise, "binding", cleanupUntil);
            entry.nativeBound = bound.status === "bound";
          } catch (bindingError) {
            entry.recoveryError = String(bindingError.message ?? bindingError);
          }
        }
        const errors = entry.lateCleanup ? (entry.recoveryError ? [entry.recoveryError] : []) :
          await settleDispatch(entry, cleanupUntil ?? Date.now() + RECOVERY_MS,
            { stop: true, remove: !args.owner_handle && (!entry.bindingPromise || entry.nativeBound),
              closeBridge: false });
        if (entry.bindingPromise && !entry.nativeBound)
          errors.push("Run owner binding is unresolved; retain this attempt for reconciliation");
        if (entry.unknownOwner && !entry.hostTaskId) errors.push("admission: host start failed; any created owner is unknown");
        if (entry.hostTaskId && entry.nativeBound && entry.cancelled &&
            (entry.hostRemoved || entry.ownerHandle) && !entry.observationSent && !entry.pendingObservation) {
          try {
            connection.send({ hostTaskId: entry.hostTaskId, hostStatus: "cancelled",
              text: error.aborted ? "Dispatch aborted" : "Dispatch stopped after host failure",
              cancellationConfirmed: true, removalConfirmed: Boolean(entry.hostRemoved),
              reusedOwner: Boolean(entry.ownerHandle) });
            entry.observationSent = true;
            entry.persistencePromise = connection.next();
            entry.candidate = await bounded(entry.persistencePromise, "persistence", Date.now() + RECOVERY_MS);
          } catch (reportError) { errors.push(`Run cancellation receipt: ${String(reportError.message ?? reportError)}`); }
        }
        if (entry.nativeBound && !entry.candidate &&
            (entry.pendingObservation || entry.observationSent)) {
          errors.push("Run observation persistence is unresolved; retain this attempt for reconciliation");
        }
        if (!entry.admissionPending && !entry.lateCleanup && !entry.unknownOwner && !errors.length) {
          try { await bounded(connection.close(), "cleanup", Date.now() + RECOVERY_MS); entry.bridgeClosed = true; }
          catch (closeError) {
            connection.child.kill();
            errors.push(`bridge cleanup: ${String(closeError.message ?? closeError)}`);
          }
        }
        // Retain the identity only while something is unresolved; a confirmed-clean failure lets the Run retry.
        if (!errors.length && !entry.admissionPending && !entry.unknownOwner && active.get(key) === entry) active.delete(key);
        return result({ status: "failed", error: { code: error.aborted ? "NATIVE_ABORTED" : "NATIVE_HOST_FAILED",
          stage, message: String(error.message ?? error) },
          hostTaskId: entry.hostTaskId, hostCancellationConfirmed: Boolean(entry.cancelled),
          hostRemovalConfirmed: Boolean(entry.hostRemoved),
          ...(entry.hostTaskId ? { recoveryOwner: entry.hostTaskId } : {}),
          ...(entry.candidate ? { candidate: entry.candidate } : {}),
          cleanup: { confirmed: !errors.length && !entry.admissionPending && !entry.unknownOwner, errors } });
      } finally {
        observer?.close();
      }
      }); } catch (error) {
        if (error && typeof error === "object" && !error.stage) error.stage = dispatchStage;
        throw error;
      }
    },
  },
  {
    name: "architrave_native_cancel",
    description: "Cancel an active native WorkPacket through its actual joined host owner; no fabricated result. Afterwards admits at most one actionable routed correction through normal dispatch (routedFollowUp).",
    parameters: { type: "object", properties: identitySchema,
      required: ["repo", "run_id", "task_id"], additionalProperties: false },
    handler: async (args, invocation) => {
      const input = request(args, "status", invocation);
      const scopeKey = workKey(input);
      const recoveries = [...active.values()].filter(value => value.semantic && value.scopeKey === scopeKey);
      const entry = active.get(scopeKey) || (recoveries.length === 1 ? recoveries[0] : null);
      if (!entry) return result(await reconcileNativeRequest(args, "native-cancel", invocation));
      if (entry.repo !== input.repo) throw new Error("No live native bridge owns this WorkPacket");
      if (entry.dispatch && entry.recoveryPending) return result(await reconcileDispatch(entry));
      if (!entry.hostTaskId && !entry.recoveryPending) return result({ status: "failed", cancelled: false,
        hostCancellationConfirmed: false, error: { code: "NATIVE_RECOVERY_PENDING", stage: entry.stage,
          message: "Host admission has not returned an owner yet; nothing confirmed to cancel" } });
      if (entry.recoveryPending) {
        const errors = await cleanupSemanticOwner(entry.hostTaskId, entry.connection, entry);
        if (errors.length) return result({ status: "failed", cancelled: false,
          recoveryOwner: entry.hostTaskId, cleanup: { confirmed: false, errors } });
        active.delete(entry.key);
        if (semanticScope === entry.repo) semanticScope = undefined;
        return result({ status: "ok", cancelled: true, hostTaskId: entry.hostTaskId });
      }
      let outcome;
      try {
        const until = Date.now() + RECOVERY_MS;
        outcome = await bounded(session.rpc.tasks.cancel({ id: entry.hostTaskId }), "cleanup", until);
        if (outcome?.cancelled && entry.ownerHandle && !await observedStopped(entry.hostTaskId, until))
          outcome = { error: NOT_TERMINAL };
      } catch (error) { outcome = { error: error.message }; }
      if (!outcome?.cancelled) return result({ status: "failed", cancelled: false, hostCancellationConfirmed: false,
        hostRemovalConfirmed: Boolean(entry.hostRemoved),
        hostTaskId: entry.hostTaskId, recoveryOwner: entry.hostTaskId,
        error: { code: "NATIVE_HOST_FAILED", stage: "cleanup", message: outcome?.error || "Host cancellation was not confirmed" } });
      entry.cancelled = entry.stopped = true;
      return result({ status: "ok", cancelled: true, hostCancellationConfirmed: true,
        hostRemovalConfirmed: Boolean(entry.hostRemoved), hostTaskId: entry.hostTaskId });
    },
  },
  ...["status", "gate", "recover", "routes"].map(action => ({
    name: `architrave_native_${action}`,
    description: action === "recover" ?
      "Recover expired/orphaned records or an explicitly named failed side-effect-free task. Optionally withdraw only obsolete native-adapter-required integration wait, never human sign-in/policy/target checkpoints. Never executes the recovered task or replays side effects. Afterwards admits at most one actionable routed correction through normal dispatch (routedFollowUp)." :
      action === "routes" ? "Read-only misowned blocker routes derived from this Run's retained native candidates: responsible task, deduplicated reports, the admitted routed attempt, its acknowledgement, handback and gated integration. Never dispatches; direct host sessions/tools are not observed." :
      action === "gate" ? "Independently execute a configured test/build or installed quick gate through trusted Python, binding real source/evidence to this Run and task. Accepts no claimed result. Afterwards admits at most one actionable routed correction through normal dispatch (routedFollowUp)." :
      "Render current canonical status with revision, source, active/historical workers and authenticated evidence identities.",
    parameters: { type: "object", properties: { ...identitySchema,
      ...(action === "gate" ? { recipe: { type: "string", enum: ["quick", "build", "test", "ci", "task"] },
        ci_run_id: { type: "integer", minimum: 1, description: "Exact workflow Run id, observed from GitHub and bound to current source commit" } } : {}),
      ...(action === "recover" ? { checkpoint_id: { type: "string", enum: ["native-adapter-required"] } } : {}),
    }, required: action === "gate" ? ["repo", "run_id", "task_id"] : ["repo", "run_id"], additionalProperties: false },
    handler: async (args, invocation) => {
      if (action === "recover") return result(await reconcileNativeRequest(args, "recover", invocation, {
        checkpointId: args.checkpoint_id,
      }));
      const observedTasks = await hostTasks();
      const input = { ...request(args, action, invocation), recipe: args.recipe, ciRunId: args.ci_run_id,
        checkpointId: args.checkpoint_id,
        hostWorkers: {
          visibility: "OBSERVED", source: "joined supported tasks RPC, this session only",
          observedAt: new Date().toISOString(),
          activeCount: observedTasks.filter(task => task.type === "agent" && task.status === "running").length,
          idleProven: false, allSessionsObserved: false,
        } };
      const connection = pipe(input);
      try { return result(await connection.next()); }
      finally { await connection.close(); }
    },
  })),
];

tools.push({
  name: "architrave_native_review",
  description: "Execute one fresh source-bound semantic review through the joined host and admit only its observed result/model receipt. No verdict import or model pin.",
  parameters: { type: "object", properties: { ...identitySchema,
    reviewer: { type: "string", enum: ["code-review", "rubber-duck"] },
    charge: { type: "string", enum: ["intent", "control"], description: "Optional final-review charge bound into the prompt and receipt; intent and control are the two distinct charges" },
  }, required: ["repo", "run_id", "task_id"], additionalProperties: false },
  handler: async (args, invocation) => withAdmission(async () => {
    if (invocation.signal?.aborted) return result({ status: "failed",
      error: { code: "NATIVE_ABORTED", stage: "preflight", message: "Review was aborted before preflight" } });
    if (Object.keys(args).some(key => !["repo", "run_id", "task_id", "reviewer"].includes(key))) {
      throw new Error("Semantic execution accepts no claimed verdict, producer, event or model");
    }
    const preflightUntil = performance.now() + PREFLIGHT_MS;
    const tasks = await bounded(hostTasks(), "preflight", preflightUntil,
      { signal: invocation.signal, clock: () => performance.now() });
    if (typeof session.rpc.tasks.remove !== "function") {
      throw new Error("NATIVE_HOST_REQUIRED: semantic review requires tasks.remove before reviewer admission");
    }
    if (semanticScope || pendingDispatches !== 1 || tasks.some(task => task.type === "agent" && task.status === "running")) {
      throw new Error("SEMANTIC_REVIEW_BUSY: frozen-source reviews run alone in this joined session");
    }
    const input = { ...request(args, "semantic-review", invocation),
      invocationId: invocation.toolCallId, reviewer: args.reviewer || "rubber-duck",
      ...(args.charge ? { charge: args.charge } : {}) };
    const connection = pipe(input);
    semanticScope = input.repo;
    const scopeKey = workKey(input);
    const key = `review:${scopeKey}:${invocation.toolCallId}`;
    const entry = { key, scopeKey, connection, repo: input.repo, semantic: true,
      attemptMarker: `Architrave semantic attempt:${invocation.toolCallId}`,
      preflightHostTaskIds: new Set(tasks.map(task => task.id)) };
    active.set(key, entry);
    let hostTaskId, observer, cleanupAttempted = false;
    try {
      const prepared = await bounded(connection.next(), "preflight", preflightUntil,
        { signal: invocation.signal, clock: () => performance.now() });
      if (prepared.status !== "prepared") return result(prepared);
      if (!Number.isInteger(prepared.sourceFileCount) || prepared.sourceFileCount < 0 || prepared.sourceFileCount > 4096)
        throw new Error("Native source inventory count is invalid");
      const inventory = [];
      while (inventory.length < prepared.sourceFileCount) {
        const chunk = await bounded(connection.next(), "preflight", preflightUntil,
          { signal: invocation.signal, clock: () => performance.now() });
        if (chunk.status !== "source-inventory" || !Array.isArray(chunk.files) || !chunk.files.length ||
            chunk.files.some(path => typeof path !== "string") ||
            inventory.length + chunk.files.length > prepared.sourceFileCount)
          throw new Error("Native source inventory frame is invalid");
        inventory.push(...chunk.files);
      }
      const semanticFiles = inventory.map(path => {
        const file = resolve(input.repo, path);
        const suffix = relative(input.repo, file);
        const info = lstatSync(file);
        if (!inside(input.repo, file) ||
            suffix.split(/[\\/]/).some(part => [".git", ".architrave"].includes(part.toLowerCase())) ||
            !info.isFile() || info.isSymbolicLink() || realpathSync(file) !== file)
          throw new Error("SEMANTIC_SOURCE_UNSUPPORTED: full advertised source inventory contains a private, aliased or non-regular entry");
        return file;
      });
      const deadline = Date.parse(prepared.expiresAt);
      if (!Number.isFinite(deadline)) throw new Error("Native semantic deadline is invalid");
      const prompt = semanticReviewPrompt(prepared.prompt, semanticFiles);
      observer = observeTask(prepared.maxTurns, true);
      if (invocation.signal?.aborted) throw staged("admission",
        Object.assign(new Error("Review was aborted before admission"), { aborted: true }));
      if (Date.now() >= deadline) throw staged("admission", "Review lease expired before host admission");
      entry.admissionPending = entry.unknownOwner = true;
      const admission = Promise.resolve().then(() => session.rpc.tasks.startAgent({
        agentType: prepared.agentType, prompt,
        name: `Architrave semantic ${args.task_id}`, description: entry.attemptMarker,
      }));
      admission.then(admitted => {
        entry.admissionPending = false;
        if (typeof admitted?.agentId !== "string" || !admitted.agentId) return;
        entry.hostTaskId = admitted.agentId;
        entry.unknownOwner = false;
        if (entry.recoveryPending) void cleanupSemanticOwner(entry.hostTaskId, connection, entry).then(errors => {
          if (!errors.length && active.get(key) === entry) {
            active.delete(key);
            semanticScope = undefined;
          }
        });
      }, () => { entry.admissionPending = false; });
      const admitted = await bounded(admission, "admission", deadline, { signal: invocation.signal });
      if (typeof admitted?.agentId !== "string" || !admitted.agentId)
        throw new Error("Native semantic host admission returned no owner identity");
      hostTaskId = admitted.agentId;
      connection.send({ status: "admitted", hostTaskId });
      const bound = await bounded(connection.next(), "binding", deadline, { signal: invocation.signal });
      if (bound.status !== "bound") throw new Error(bound.error?.message || "Semantic host binding failed");
      const observed = await bounded(observer.wait(hostTaskId, deadline, () => true),
        "observation", deadline, { signal: invocation.signal });
      if (!observed || !observed.completionEvent) throw new Error("SEMANTIC_HOST_PROVENANCE: completion metadata unavailable within bound");
      connection.send({
        hostTaskId, hostStatus: observed.status,
        text: String(observed.result || observed.latestResponse || ""),
        completion: observed.completionEvent,
      });
      const outcome = await bounded(connection.next(), "persistence", Math.max(deadline, Date.now()) + RECOVERY_MS,
        { signal: invocation.signal });
      cleanupAttempted = true;
      const cleanupErrors = await cleanupSemanticOwner(hostTaskId, connection, entry);
      if (cleanupErrors.length && entry) entry.recoveryPending = true;
      else if (key) active.delete(key);
      return result({ ...outcome, cleanup: { confirmed: !cleanupErrors.length, errors: cleanupErrors },
        ...(cleanupErrors.length ? { recoveryOwner: hostTaskId } : {}) });
    } catch (error) {
      cleanupAttempted = true;
      entry.recoveryPending = true;
      const cleanupErrors = await cleanupSemanticOwner(hostTaskId, connection, entry);
      if (cleanupErrors.length && entry) entry.recoveryPending = true;
      else if (key) active.delete(key);
      return result({ status: "failed", error: { code: "NATIVE_SEMANTIC_FAILED", stage: error.stage,
        message: String(error) }, hostTaskId: entry.hostTaskId || hostTaskId,
        cleanup: { confirmed: !cleanupErrors.length, errors: cleanupErrors },
        ...(cleanupErrors.length && entry.hostTaskId ? { recoveryOwner: entry.hostTaskId } : {}) });
    } finally {
      try { observer?.close(); }
      catch (error) { process.stderr.write(`Native semantic observer cleanup failed: ${String(error)}\n`); }
      if (!cleanupAttempted) {
        const errors = await cleanupSemanticOwner(hostTaskId, connection, entry);
        if (errors.length) {
          if (entry) entry.recoveryPending = true;
          process.stderr.write(`Native semantic cleanup needs recovery: ${errors.join("; ")}\n`);
        } else if (key) active.delete(key);
      }
      const pending = active.get(key);
      if (!pending || pending.hostRemoved) semanticScope = undefined;
    }
  }),
});

async function cleanupSemanticOwner(owner, connection, progress = {}) {
  if (progress.cleanupPromise) return progress.cleanupPromise;
  progress.cleanupPromise = cleanupSemanticOwnerOnce(owner, connection, progress).finally(() => {
    progress.cleanupPromise = undefined;
  });
  return progress.cleanupPromise;
}

async function cleanupSemanticOwnerOnce(owner, connection, progress) {
  const errors = [];
  const until = Date.now() + RECOVERY_MS;
  if (!owner && (progress.admissionPending || progress.unknownOwner)) {
    if (!progress.admissionPending) {
      try {
        const tasks = await bounded(hostTasks(), "cleanup", until);
        const matches = tasks.filter(task => task.type === "agent" &&
          task.description === progress.attemptMarker && !progress.preflightHostTaskIds.has(task.id));
        if (matches.length === 1) {
          owner = progress.hostTaskId = matches[0].id;
          progress.unknownOwner = false;
        }
      } catch (error) { errors.push(`host listing: ${String(error)}`); }
    }
    if (!owner) {
      errors.push("Host reviewer admission is unresolved; retain ownership until its exact owner is reconciled");
      return errors;
    }
  }
  if (owner && !progress.hostRemoved) {
    try {
      if (!progress.cancelled) {
        const outcome = await bounded(session.rpc.tasks.cancel({ id: owner }), "cleanup", until);
        if (!outcome.cancelled) throw new Error("Host cancellation was not confirmed");
        progress.cancelled = true;
      }
      const removed = await bounded(session.rpc.tasks.remove({ id: owner }), "cleanup", until);
      if (!removed.removed) throw new Error("Host removal was not confirmed");
      progress.hostRemoved = true;
    } catch (error) { errors.push(`host cleanup: ${String(error)}`); }
  }
  try {
    if (!progress.bridgeClosed) {
      await bounded(connection.close(), "cleanup", until);
      progress.bridgeClosed = true;
    }
  }
  catch (error) { connection.child.kill(); errors.push(`bridge cleanup: ${String(error)}`); }
  return errors;
}

tools.push({
  name: "architrave_native_batch",
  description: "Invoke two to twenty (within workers.maxParallel) pre-decomposed independent canonical WorkPackets concurrently through the same native dispatch. No automatic decomposition or recursive spawning.",
  parameters: { type: "object", properties: {
    repo: identitySchema.repo, run_id: identitySchema.run_id,
    task_ids: { type: "array", items: { type: "string" }, minItems: 2, maxItems: 20, uniqueItems: true },
    reqs: { type: "object", additionalProperties: { type: "array", items: { type: "string", pattern: "^REQ-[A-Za-z0-9_.-]+$" }, minItems: 1, uniqueItems: true }, description: "REQ ids keyed by task id; each task needs an entry when requirements are configured" },
  }, required: ["repo", "run_id", "task_ids"], additionalProperties: false },
  handler: async (args, invocation) => {
    const results = await Promise.all(args.task_ids.map(task_id =>
      Promise.resolve().then(() => tools[0].handler({ repo: args.repo, run_id: args.run_id, task_id, reqs: args.reqs?.[task_id] }, invocation))
        .catch(error => result(thrownFailure(error)))));
    return { textResultForLlm: JSON.stringify(results.map(item => JSON.parse(item.textResultForLlm))),
      resultType: results.some(item => item.resultType === "failure") ? "failure" : "success" };
  },
});

async function inspectIncremental(args, invocation, taskIds) {
  if (semanticScope) return { slots: 0, ready: [], held: taskIds.map(taskId => ({
    taskId, code: "SEMANTIC_REVIEW_BUSY", reason: "Frozen qualification owns this joined session" })) };
  const until = performance.now() + PREFLIGHT_MS;
  const tasks = await bounded(hostTasks(), "preflight", until,
    { signal: invocation.signal, clock: () => performance.now() });
  const owned = new Set([...active.values()].map(entry => entry.hostTaskId).filter(Boolean));
  const outside = tasks.filter(task => task.type === "agent" && task.status === "running" && !owned.has(task.id)).length;
  const reservations = await nativeCapacity(args, invocation, tasks, until);
  const current = new Set([...active.values()].map(entry => entry.attemptId).filter(Boolean));
  const unseen = reservations.filter(id => !current.has(id)).length;
  const retained = [...active.values()].filter(entry => entry.dispatch && entry.recoveryPending).length;
  const slots = Math.max(0, childCap(args.repo) - outside - unseen - pendingDispatches - retained);
  if (!slots) return { slots: 0, ready: [], held: taskIds.map(taskId => ({
    taskId, code: "CHILD_LIMIT", reason: "No observed authorized host capacity; live owners retain their slots",
    owners: tasks.filter(task => task.type === "agent" && task.status === "running").map(task => task.id),
    unresolvedAttemptIds: reservations,
    nextAction: "Wait for observed terminal work or reconcile an uncertain owner; never force a minimum" })) };
  const connection = pipe({ ...request(args, "incremental-ready", invocation),
    taskIds, maxCandidates: slots, objectiveVersion: args.objectiveVersion, hostTasks: hostTaskInventory(tasks) });
  try {
    const reply = await bounded(connection.next(), "preflight", until,
      { signal: invocation.signal, clock: () => performance.now() });
    if (reply.status !== "ok" || !Array.isArray(reply.result?.ready) || !Array.isArray(reply.result?.held))
      throw staged("preflight", `${reply.error?.code || "NATIVE_READINESS_UNAVAILABLE"}: ${
        reply.error?.message || "Canonical incremental readiness unavailable"}`);
    return { ...reply.result, slots };
  } finally {
    try { await bounded(connection.close(), "cleanup", Date.now() + RECOVERY_MS); }
    catch { connection.child.kill(); }
  }
}

function dispatchPacket(args, invocation, packet) {
  return dispatchOnce({ repo: args.repo, run_id: args.run_id, task_id: packet.taskId,
    ...(packet.reqs?.length ? { reqs: packet.reqs } : {}),
    ...(packet.ownerHandle ? { owner_handle: packet.ownerHandle } : {}),
  }, invocation).then(reply => JSON.parse(reply.textResultForLlm));
}

const APP_TOOL_NAMES = ["get_session", "get_sessions_status", "list_repositories",
  "invoke_canvas_action", "send_session_message", "architrave_native_watch"];

function appSafeCause(cause) {
  const text = typeof cause?.message === "string" ? cause.message : "";
  const prefix = ["Tool execution failed", "Operation denied or failed", "Operation denied",
    "Permission denied", "Method not found", "Unknown tool", "Tool not found", "Invalid params",
    "Request rejected", "Request timed out", "Native host owner mismatch"].find(value => text.startsWith(value));
  return {
    code: typeof cause?.code === "number" || typeof cause?.code === "string" &&
      /^[A-Z][A-Z0-9_]{0,80}$/.test(cause.code) ? cause.code : null,
    type: ["Error", "RpcError", "TypeError", "SyntaxError"].includes(cause?.name) ? cause.name : "Error",
    message: prefix ? prefix + (text === prefix ? "" : " [details redacted]") : "[SDK detail redacted]",
    ...(text ? { messageSha256: createHash("sha256").update(text).digest("hex") } : {}),
  };
}

function appRouteFailure(code, method, requestedName, cause, extra = {}) {
  return Object.assign(new Error(`${code}: Native App tool route failed; inspect scoped diagnostics`), {
    code, details: { method, requestedName, caller: session.sessionId, cause: appSafeCause(cause), ...extra },
  });
}

async function appToolBindings(requestedName = null) {
  const method = "session.rpc.tools.getCurrentMetadata";
  if (typeof session.rpc.tools?.getCurrentMetadata !== "function")
    throw appRouteFailure("APP_TOOL_METADATA_UNAVAILABLE", method, requestedName,
      { code: "METHOD_UNAVAILABLE" });
  let metadata;
  try { metadata = await session.rpc.tools.getCurrentMetadata(); }
  catch (cause) { throw appRouteFailure("APP_TOOL_METADATA_UNAVAILABLE", method, requestedName, cause); }
  if (!Array.isArray(metadata?.tools))
    throw appRouteFailure("APP_TOOL_METADATA_UNAVAILABLE", method, requestedName,
      { code: metadata?.tools === null ? "TOOLS_UNINITIALIZED" : "INVALID_METADATA" });
  const bindings = metadata.tools.filter(row => typeof row?.name === "string" &&
    /^[A-Za-z0-9_.:-]{1,160}$/.test(row.name) && APP_TOOL_NAMES.some(name =>
    row.name === name || row.namespacedName === name || row.name === `client_${name}`)).map(row => ({
    name: row.name,
    ...(APP_TOOL_NAMES.includes(row.namespacedName) ? { namespacedName: row.namespacedName } : {}),
    mcp: row.mcpServerName !== undefined || row.mcpToolName !== undefined,
    deferred: row.deferLoading === true,
    ...(row.input_schema?.properties ? { inputKeys: Object.keys(row.input_schema.properties).filter(key =>
      ["project_session_id", "session_id", "instanceId", "actionName", "input", "message"].includes(key)) } : {}),
  }));
  return { method, caller: session.sessionId, status: "available",
    executeAvailable: typeof session.rpc.tools?.execute === "function", bindings };
}

async function appToolStatus() {
  try { return await appToolBindings(); }
  catch (error) {
    return { status: "unavailable", method: "session.rpc.tools.getCurrentMetadata", caller: session.sessionId,
      error: { code: error.code, details: error.details } };
  }
}

function appMetadataFormat(value, selectedSource = "not_selected") {
  const type = field => field === null ? "null" : Array.isArray(field) ? "array" : typeof field;
  const present = key => Object.prototype.hasOwnProperty.call(value ?? {}, key);
  const text = value?.textResultForLlm;
  return {
    selectedSource,
    textResultForLlm: { type: type(text), bytes: typeof text === "string" ? Buffer.byteLength(text, "utf8") : null },
    structuredContent: { present: present("structuredContent"), type: type(value?.structuredContent) },
    contents: { present: present("contents"), type: type(value?.contents),
      ...(Array.isArray(value?.contents) ? { count: value.contents.length } : {}) },
    overflowCategory: typeof text === "string" && /^Output too large to read at once\b/.test(text) ?
      "recognized_model_offload_notice" : "not_identified",
  };
}

function appRadarCanvas(instanceId) {
  return typeof instanceId === "string" && Array.isArray(session.openCanvases) &&
    session.openCanvases.some(canvas => canvas.instanceId === instanceId &&
      canvas.canvasId === "agent-radar" && canvas.extensionId === "plugin:agent-radar:agent-radar");
}

function appReadOnlyOperation(name, args) {
  if (!args || typeof args !== "object" || Array.isArray(args)) return false;
  const keys = Object.keys(args).sort().join(",");
  if (name === "get_session")
    return keys === "project_session_id" && typeof args.project_session_id === "string" && Boolean(args.project_session_id);
  if (["list_repositories", "get_sessions_status"].includes(name)) return keys === "";
  return name === "invoke_canvas_action" && keys === "actionName,input,instanceId" &&
    args.actionName === "snapshot" && appRadarCanvas(args.instanceId) &&
    args.input !== null && typeof args.input === "object" && !Array.isArray(args.input) &&
    Object.keys(args.input).join(",") === "activeOnly" && args.input.activeOnly === false;
}

function currentAppOutput(value, call) {
  const fail = (code, state, cause = { code: state.toUpperCase() }) =>
    appRouteFailure(code, "session.rpc.tools.execute", call.requestedName, cause, {
      resolvedName: call.resolvedName, toolCallId: call.toolCallId, toolExecution: "returned",
      format: appMetadataFormat(value, "currentNativeOutput"), output: { state },
    });
  if (call.result !== value || call.caller !== session.sessionId || !call.nonMcp || call.outputConsumed ||
      !call.readOnlyOperation || !appReadOnlyOperation(call.requestedName, call.arguments) ||
      JSON.stringify(call.arguments) !== call.argumentJson ||
      value.resultType !== "success" || value.error ||
      Object.prototype.hasOwnProperty.call(value, "structuredContent"))
    throw fail("APP_TOOL_OUTPUT_REFERENCE_INVALID", "unbound_result");
  call.outputConsumed = true;
  const notice = value.textResultForLlm;
  const reference = /^Output too large to read at once \((?:\d+ bytes|\d+\.\d (?:KB|MB))\)\. Saved to: ([^\r\n]+)(?:\r?\n|$)/.exec(notice);
  if (!reference || notice.includes("\0") || (notice.match(/Saved to: /g) || []).length !== 1)
    throw fail("APP_TOOL_OUTPUT_REFERENCE_INVALID", "ambiguous_or_malformed_envelope");
  const path = reference[1], filename = /^(\d{13})-copilot-tool-output-[0-9a-f]{32}\.txt$/.exec(basename(path));
  if (!filename || !isAbsolute(path) || resolve(path) !== path)
    throw fail("APP_TOOL_OUTPUT_REFERENCE_INVALID", "invalid_reference");
  if (typeof process.getuid !== "function" || !Number.isInteger(constants.O_NOFOLLOW) ||
      !Number.isInteger(constants.O_NONBLOCK))
    throw fail("APP_TOOL_OUTPUT_UNVERIFIED", "ownership_inspection_unavailable");
  const sameFile = (left, right) => ["dev", "ino", "mode", "nlink", "uid", "gid", "size", "mtimeNs", "ctimeNs"]
    .every(key => left[key] === right[key]);
  try {
    const temporary = resolve(tmpdir()), canonical = realpathSync(temporary);
    if (![temporary, canonical].includes(dirname(path)) || realpathSync(dirname(path)) !== canonical)
      throw fail("APP_TOOL_OUTPUT_REFERENCE_INVALID", "foreign_root");
    const directory = lstatSync(canonical, { bigint: true });
    const before = lstatSync(path, { bigint: true });
    if (!directory.isDirectory() || !before.isFile() || before.isSymbolicLink() ||
        before.uid !== BigInt(process.getuid()) || before.dev !== directory.dev || before.nlink !== 1n ||
        ![0o400n, 0o600n].includes(before.mode & 0o7777n))
      throw fail("APP_TOOL_OUTPUT_UNVERIFIED", "not_private_owned_regular_file");
    const start = BigInt(call.startedAt), end = BigInt(call.returnedAt), namedAt = BigInt(filename[1]);
    if (namedAt < start || namedAt > end || ["mtimeNs", "ctimeNs"].some(key =>
      typeof before[key] !== "bigint" || before[key] / 1000000n < start || before[key] / 1000000n > end))
      throw fail("APP_TOOL_OUTPUT_UNVERIFIED", "not_current_invocation");
    const fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
      if (!sameFile(before, fstatSync(fd, { bigint: true })))
        throw fail("APP_TOOL_OUTPUT_CHANGED", "changed_before_read");
      const bytes = readFileSync(fd);
      const after = fstatSync(fd, { bigint: true }), named = lstatSync(path, { bigint: true });
      const parent = lstatSync(canonical, { bigint: true });
      if (!sameFile(before, after) || !sameFile(after, named) || after.size !== BigInt(bytes.length) ||
          parent.dev !== directory.dev || parent.ino !== directory.ino || !parent.isDirectory() ||
          realpathSync(dirname(path)) !== canonical)
        throw fail("APP_TOOL_OUTPUT_CHANGED", "changed_during_read");
      const text = bytes.toString("utf8");
      if (!Buffer.from(text, "utf8").equals(bytes))
        throw fail("APP_TOOL_OUTPUT_UNVERIFIED", "invalid_utf8");
      return { text, bytes: bytes.length };
    } finally { closeSync(fd); }
  } catch (cause) {
    if (typeof cause?.code === "string" && cause.code.startsWith("APP_TOOL_OUTPUT_")) throw cause;
    throw fail("APP_TOOL_OUTPUT_UNAVAILABLE", ["EACCES", "EPERM"].includes(cause?.code) ? "denied" : "unavailable", cause);
  }
}

async function appTool(name, args, consume, issued) {
  const metadata = await appToolBindings(name);
  const matches = metadata.bindings.filter(row => !row.mcp &&
    (row.name === name || row.namespacedName === name));
  if (matches.length !== 1)
    throw appRouteFailure("APP_TOOL_BINDING_UNAVAILABLE", metadata.method, name,
      { code: matches.length ? "AMBIGUOUS_BINDING" : "NO_VERIFIED_BINDING" },
      { bindings: metadata.bindings, toolExecution: "not_requested" });
  const resolvedName = matches[0].name, method = "session.rpc.tools.execute";
  if (!metadata.executeAvailable)
    throw appRouteFailure("APP_TOOL_ROUTE_UNAVAILABLE", method, name,
      { code: "METHOD_UNAVAILABLE" }, { resolvedName, toolExecution: "not_requested" });
  let requestArguments = args, argumentJson;
  if (consume) {
    try { argumentJson = JSON.stringify(args); requestArguments = JSON.parse(argumentJson); }
    catch (cause) {
      throw appRouteFailure("APP_TOOL_ARGUMENTS_INVALID", method, name, cause,
        { resolvedName, toolExecution: "not_requested" });
    }
  }
  const readOnlyOperation = Boolean(consume) && appReadOnlyOperation(name, requestArguments);
  if (consume && !readOnlyOperation)
    throw appRouteFailure("APP_TOOL_READ_OPERATION_INVALID", method, name,
      { code: "UNVERIFIED_READ_ARGUMENTS" }, { resolvedName, toolExecution: "not_requested" });
  const toolCallId = issued?.id || `app-tool-${randomUUID()}`;
  const startedAt = Date.now();
  let value;
  if (issued?.onInvoke?.() === false)
    throw Object.assign(new Error("APP_DISARMED: scope stopped before native execute"), { code: "APP_DISARMED" });
  try {
    value = await session.rpc.tools.execute({ name: resolvedName, arguments: requestArguments, toolCallId });
  }
  catch (cause) {
    throw appRouteFailure("APP_TOOL_EXECUTION_FAILED", method, name, cause,
      { resolvedName, toolCallId, toolExecution: "unknown" });
  }
  const returnedAt = Date.now();
  if (typeof value === "string") value = { resultType: "success", textResultForLlm: value };
  if (!value || !["success", "failure", "rejected", "denied", "timeout"].includes(value.resultType) ||
      typeof value.textResultForLlm !== "string")
    throw appRouteFailure("APP_TOOL_RESULT_INVALID", method, name, { code: "INVALID_RESULT" },
      { resolvedName, toolCallId, toolExecution: "unknown", format: appMetadataFormat(value) });
  return consume ? consume(value, { result: value, requestedName: name, resolvedName, caller: session.sessionId,
    nonMcp: !matches[0].mcp, toolCallId, startedAt, returnedAt, outputConsumed: false,
    arguments: requestArguments, argumentJson, readOnlyOperation }) : value;
}

async function appMetadata(name, args) {
  return appTool(name, args, (value, call) => {
    if (value.resultType !== "success" || value.error)
      throw appRouteFailure("APP_METADATA_UNAVAILABLE", "session.rpc.tools.execute", name,
        { code: value.resultType.toUpperCase(), message: value.error },
        { resultType: value.resultType, toolExecution: "returned", format: appMetadataFormat(value) });
    const structured = Object.prototype.hasOwnProperty.call(value, "structuredContent");
    const format = appMetadataFormat(value, structured ? "structuredContent" : "textResultForLlm");
    let data;
    if (structured) data = value.structuredContent;
    else {
      const output = call.readOnlyOperation && format.overflowCategory === "recognized_model_offload_notice" ?
        currentAppOutput(value, call) : null;
      if (output) {
        format.selectedSource = "currentNativeOutput";
        format.ownedOutput = { state: "decoded", bytes: output.bytes };
      }
      const original = output ? output.text : value.textResultForLlm;
      const text = name === "list_repositories" ? original.replace(
        /^Found \d+ configured container\(s\) \(repositories, folders, or collections\):\s*/, "") :
        original;
      try { data = JSON.parse(text); }
      catch (cause) {
        throw appRouteFailure("APP_METADATA_INVALID", "session.rpc.tools.execute", name, cause,
          { resultType: value.resultType, toolExecution: "returned", format });
      }
    }
    const invalid = code => appRouteFailure("APP_METADATA_INVALID", "session.rpc.tools.execute", name,
      { code }, { resultType: value.resultType, toolExecution: "returned", format });
    if (name === "list_repositories") {
      if (!Array.isArray(data)) throw invalid("INVALID_REPOSITORY_METADATA");
      return data;
    }
    if (!data || typeof data !== "object" || Array.isArray(data))
      throw invalid("INVALID_OBJECT_METADATA");
    if (name === "get_sessions_status" && !Array.isArray(data.sessions))
      throw invalid("INVALID_STATUS_METADATA");
    return data;
  });
}

async function appRoot(args, invocation) {
  request(args, "app-scope", invocation);
  const root = await appMetadata("get_session", { project_session_id: args.root_session_id });
  if (typeof root.id !== "string" || !root.id ||
      !(root.active_session_id === session.sessionId ||
        root.active_session_id === undefined && root.id === session.sessionId))
    throw new Error("APP_ROOT_BINDING_REQUIRED: native Root metadata does not match the joined caller");
  if (!appRadarCanvas(args.model_canvas_instance))
    throw new Error("APP_OWN_CANVAS_REQUIRED: the model snapshot must come from this Root's opened AgentRadar");
  const snapshot = await appMetadata("invoke_canvas_action", {
    instanceId: args.model_canvas_instance, actionName: "snapshot", input: { activeOnly: false },
  });
  const radar = snapshot.result;
  if (!radar || typeof radar !== "object" || Array.isArray(radar) || !Array.isArray(radar.sessions))
    throw new Error("APP_MODEL_METADATA_INVALID: own AgentRadar returned no session metadata");
  let target = root, appTarget;
  if (args.target_session_id !== undefined) {
    if (typeof args.target_session_id !== "string" || !args.target_session_id)
      throw new Error("APP_TARGET_SESSION_REQUIRED: supply one explicit existing native target session");
    target = await appMetadata("get_session", { project_session_id: args.target_session_id });
    if (target.id !== args.target_session_id || target.session_type !== "worktree" ||
        !appCoordinated(target, root.id) || target.archived_at || target.was_interrupted ||
        typeof target.project_id !== "string" || !target.project_id ||
        typeof target.project_repo !== "string" || !target.project_repo ||
        root.project_id && target.project_id !== root.project_id)
      throw new Error("APP_TARGET_NOT_COORDINATED: target must belong to this Root's current selected repository");
    const repositories = await appMetadata("list_repositories", {});
    const selected = repositories.filter(repo => repo.id === target.project_id &&
      repo.github_repo === target.project_repo && repo.container_kind === "repository" &&
      repo.in_this_project === true);
    if (selected.length !== 1)
      throw new Error("APP_TARGET_NOT_SELECTED: target repository is not uniquely selected in this Root Project");
    appTarget = { clientId: target.id, projectId: target.project_id, repository: target.project_repo };
  }
  if (typeof target.path !== "string" || !isAbsolute(target.path))
    throw new Error("APP_TARGET_BINDING_REQUIRED: native target path is unavailable; agent Roots need target_session_id");
  return { root, target, radar, binding: { clientId: root.id, runtimeOwner: session.sessionId,
    repository: target.path, ...(appTarget ? { appTarget } : {}) } };
}

function appCoordinated(owner, rootId) {
  return owner.coordinating_creator_session_id === rootId;
}

function appOutsideCapacity(status, current, rootId) {
  if (!Array.isArray(status.sessions) || !Array.isArray(current.liveWorkerIds) ||
      !Array.isArray(current.liveAttemptIds)) throw new Error("APP_CAPACITY_UNKNOWN: native/canonical capacity is unavailable");
  const liveWorkers = new Set(current.liveWorkerIds);
  return status.sessions.filter(owner => owner.id !== rootId && !liveWorkers.has(owner.id) &&
    (appCoordinated(owner, rootId) || owner.coordinating_creator_session_id === undefined &&
      owner.creator_session_id === rootId) &&
    owner.activity?.status !== "idle").length;
}

function appOwnerBinding(owner) {
  return Object.fromEntries(["id", "active_session_id", "coordinating_creator_session_id",
    "path", "project_repo", "project_id", "archived_at"].filter(key => owner[key] !== undefined)
    .map(key => [key, owner[key]]));
}

async function appState(args, invocation, action, extra) {
  for (let read = 0; read < 2; read++) {
    const connection = pipe({ ...request(args, action, invocation), ...extra });
    let response;
    try { response = await connection.next(); }
    finally { await connection.close(); }
    if (response.error?.code !== "STALE_REVISION" || read ||
        !["app-bind-request", "app-observe-request", "app-terminal"].includes(action)) return response;
  }
}

async function appReconcile(args, invocation, scope, progress, claim) {
  const settled = [], held = [];
  if (semanticScope || pendingDispatches || active.size) return { settled, held };
  const host = await appRoot(args, invocation);
  if (host.root.id !== scope.rootClientId)
    throw new Error("APP_ROOT_CHANGED: registered Root identity changed");
  if (host.root.was_interrupted) throw new Error("APP_ROOT_INTERRUPTED: Root execution is interrupted");
  for (const reservation of progress.reservations) {
    if (!reservation.attemptId || !reservation.requestMade && !reservation.recovered) continue;
    let owner;
    try { owner = await appMetadata("get_session", { project_session_id: reservation.ownerSessionId }); }
    catch (error) {
      if (error.details?.cause?.code === "DENIED" ||
          /^(Operation denied|Permission denied)/.test(error.details?.cause?.message || "")) throw error;
      held.push({ taskId: reservation.taskId, attemptId: reservation.attemptId,
        code: error.code || "APP_OWNER_OBSERVATION_UNAVAILABLE" });
      continue;
    }
    const observed = await claim(() => appState(args, invocation, "app-terminal", {
      appRoot: host.binding, projectId: scope.projectId, attemptId: reservation.attemptId,
      ownerMetadata: appOwnerBinding(owner),
      queueReceipt: progress.outcomes.find(row => row.taskId === reservation.taskId &&
        row.outcome?.attemptId === reservation.attemptId)?.outcome.nativeQueueReceipt ?? null,
    }));
    if (observed.status === "ok" && observed.result?.verified) settled.push(observed.result);
    else {
      if (observed.error?.code === "APP_HOST_PROOF_DENIED")
        throw new Error(`${observed.error.code}: ${observed.error.message}`);
      held.push({ taskId: reservation.taskId, attemptId: reservation.attemptId,
        code: observed.error?.code || "APP_TERMINAL_UNCONFIRMED",
        reason: observed.error?.details?.reason || observed.error?.message ||
          "Exact current-request terminal proof is unavailable" });
    }
  }
  return { settled, held };
}

async function appInspect(args, invocation, ids, scope, progress) {
  if (semanticScope || pendingDispatches || active.size)
    return { slots: 0, ready: [], held: ids.map(taskId => ({
      taskId, code: semanticScope ? "SEMANTIC_REVIEW_BUSY" : "NATIVE_DISPATCH_ACTIVE",
      reason: "Existing native ownership or frozen qualification retains this joined session's slots" })) };
  const host = await appRoot(args, invocation);
  if (host.root.id !== scope.rootClientId)
    throw new Error("APP_ROOT_CHANGED: registered Root identity changed");
  if (host.root.was_interrupted) throw new Error("APP_ROOT_INTERRUPTED: Root execution is interrupted");
  const response = await appState(args, invocation, "app-ready", {
    appRoot: host.binding, projectId: scope.projectId, taskIds: ids, targetBinding: scope.targetBinding,
  });
  if (response.status !== "ok") throw new Error(`${response.error?.code}: ${response.error?.message}`);
  const current = response.result;
  const status = await appMetadata("get_sessions_status", {});
  if (!Array.isArray(status.sessions))
    throw new Error("APP_METADATA_INVALID: native App status has no session array");
  const liveWorkers = new Set(current.liveWorkerIds);
  const outside = appOutsideCapacity(status, { ...current, liveWorkerIds: [...new Set([
    ...current.liveWorkerIds, ...progress.reservations.map(row => row.ownerSessionId),
  ])] }, host.root.id);
  const pending = progress.activeTaskIds.filter(id => !current.liveTaskIds.includes(id)).length;
  const slots = Math.max(0, childCap(scope.targetBinding.repository) - current.liveAttemptIds.length - outside - pending);
  if (!slots) return { slots: 0, ready: [], held: [
    ...current.held, ...current.ready.map(packet => ({ taskId: packet.taskId, code: "CHILD_LIMIT",
      reason: "Canonical and unconfirmed App owners retain the configured slots" })),
  ] };
  const reserved = new Set(progress.reservations.map(row => row.ownerSessionId));
  const ready = [], held = [...current.held];
  for (const packet of current.ready) {
    if (ready.length >= slots) break;
    const ownerId = args.app_owners[packet.taskId];
    let reason;
    if (typeof ownerId !== "string" || !ownerId) reason = "APP_OWNER_IDENTITY_REQUIRED";
    else if (ownerId === host.root.id || reserved.has(ownerId) || liveWorkers.has(ownerId))
      reason = "APP_OWNER_RESERVED";
    let owner, model;
    if (!reason) {
      try { owner = await appMetadata("get_session", { project_session_id: ownerId }); }
      catch (error) {
        held.push({ taskId: packet.taskId, code: "APP_OWNER_OBSERVATION_UNAVAILABLE",
          reason: String(error.message ?? error) });
        continue;
      }
      if (owner.id !== ownerId || !appCoordinated(owner, host.root.id)) reason = "APP_OWNER_NOT_COORDINATED";
      else if (host.target.project_id && owner.project_id !== host.target.project_id)
        reason = "APP_OWNER_PROJECT_MISMATCH";
      else if (host.binding.appTarget && owner.project_repo !== host.binding.appTarget.repository)
        reason = "APP_OWNER_REPOSITORY_MISMATCH";
      else if (owner.activity?.status !== "idle" || owner.was_interrupted ||
          owner.awaiting_user_input || owner.awaiting_plan_approval || owner.awaiting_input ||
          owner.pending_plan || owner.repository_trust || owner.last_error || owner.archived_at)
        reason = "APP_OWNER_NOT_ELIGIBLE";
      const rows = host.radar.sessions.filter(row => row.id === ownerId);
      model = rows.length === 1 ? rows[0] : null;
      if (!reason && (!model || typeof model.model !== "string" || !model.model ||
          !Array.isArray(model.runningTools))) reason = "APP_OWNER_MODEL_UNKNOWN";
      if (!reason && (model.status !== "idle" || model.runningTools.length))
        reason = "APP_OWNER_NOT_ELIGIBLE";
      if (!reason && args.model && args.model !== model.model) reason = "APP_OWNER_MODEL_MISMATCH";
      if (!reason && (typeof owner.path !== "string" || !isAbsolute(owner.path)))
        reason = "APP_OWNER_WORKSPACE_UNKNOWN";
    }
    let workspaceBinding;
    if (!reason) {
      const source = await appState(args, invocation, "app-bind-owner", {
        appRoot: host.binding, projectId: scope.projectId, targetBinding: scope.targetBinding,
        ownerWorkspace: owner.path,
      });
      if (source.status !== "ok") reason = source.error?.code || "APP_TARGET_BINDING_UNAVAILABLE";
      else workspaceBinding = source.result.workspace;
    }
    if (reason) held.push({ taskId: packet.taskId, code: reason,
      reason: "Resolve only this owner/model/context observation; no unknown owner is redispatched" });
    else {
      reserved.add(ownerId);
      ready.push({ ...packet, ownerSessionId: owner.id, observedModel: model.model,
        modelEvidence: "Fresh Root-owned AgentRadar activity projection, not authority or terminal proof",
        ownerWorkspace: owner.path, ownerRepository: owner.project_repo ?? null, workspaceBinding });
    }
  }
  return { slots, ready, held };
}

async function appDispatch(args, invocation, packet, scope, claim, armed, fail) {
  if (!armed()) return { status: "refused", claimMade: false,
    error: { code: "APP_DISARMED", message: "Scope disarmed before claiming" } };
  const attemptId = `app-${randomUUID().replaceAll("-", "")}`;
  const response = await claim(() => armed() ? appState(args, invocation, "app-claim", {
    appRoot: { clientId: scope.rootClientId, runtimeOwner: scope.owner, repository: scope.targetBinding.repository,
      ...(scope.targetBinding.appTarget ? { appTarget: scope.targetBinding.appTarget } : {}) },
    projectId: scope.projectId, taskIds: [packet.taskId], ownerSessionId: packet.ownerSessionId,
    attemptId, commandId: `claim-${attemptId}`, capacity: childCap(scope.targetBinding.repository),
    targetBinding: scope.targetBinding, ownerWorkspace: packet.ownerWorkspace, workspaceBinding: packet.workspaceBinding,
  }) : { status: "failed", claimMade: false,
    error: { code: "APP_DISARMED", message: "Scope stopped before the canonical claim" } });
  if (response.status !== "ok") {
    if (response.claimMade === false)
      return { status: "refused", claimMade: false, error: response.error };
    return { status: "failed", error: response.error };
  }
  const claimed = response.result;
  if (!claimed.claimRecorded || claimed.attemptId !== attemptId ||
      claimed.appOwnerId !== packet.ownerSessionId)
    throw new Error("APP_CLAIM_UNCONFIRMED: retain canonical ownership before any message");
  const reserve = (reason, error) => ({ status: "reserved", disposition: "unknown", attemptId,
    ownerSessionId: packet.ownerSessionId, inputs: claimed.inputs, requestMade: false, reason,
    ...(error ? { error: { code: error.code || /^([A-Z][A-Z0-9_]+):/.exec(String(error.message))?.[1] ||
        "APP_OBSERVATION_UNAVAILABLE", message: String(error.message ?? error),
        ...(error.details ? { details: error.details } : {}) },
      observationError: String(error.message ?? error) } : {}),
    limits: "No message requested; canonical reservation retained without release or retry" });
  if (!armed()) return reserve("Scope stopped after claim");
  let verifiedOwner;
  try {
    const host = await appRoot(args, invocation);
    const owner = await appMetadata("get_session", { project_session_id: packet.ownerSessionId });
    const models = host.radar.sessions.filter(row => row.id === packet.ownerSessionId);
    if (host.root.id !== scope.rootClientId || owner.id !== packet.ownerSessionId ||
        !appCoordinated(owner, scope.rootClientId) ||
        host.target.project_id && owner.project_id !== host.target.project_id ||
        host.binding.appTarget && owner.project_repo !== host.binding.appTarget.repository ||
        owner.activity?.status !== "idle" || owner.was_interrupted || owner.last_error || owner.archived_at ||
        owner.awaiting_user_input || owner.awaiting_plan_approval || owner.awaiting_input ||
        owner.pending_plan || owner.repository_trust ||
        owner.path !== packet.ownerWorkspace ||
        models.length !== 1 || models[0].model !== packet.observedModel ||
        models[0].status !== "idle" || !Array.isArray(models[0].runningTools) || models[0].runningTools.length)
      return reserve("App owner/model/workspace changed after claim");
    const status = await appMetadata("get_sessions_status", {});
    const verified = await appState(args, invocation, "app-verify-claim", {
      appRoot: host.binding, projectId: scope.projectId, attemptId, ownerSessionId: packet.ownerSessionId,
      targetBinding: scope.targetBinding, ownerWorkspace: owner.path, workspaceBinding: packet.workspaceBinding,
    });
    if (verified.status !== "ok" || !verified.result?.verified)
      return reserve("Canonical claim or protected decision changed before request", verified.error);
    if (verified.result.liveAttemptIds.length + appOutsideCapacity(status, verified.result, scope.rootClientId) >
        childCap(scope.targetBinding.repository))
      return reserve("Native/canonical capacity changed before request",
        { code: "CHILD_LIMIT", message: "Outside and canonical owners now exceed capacity; retain this reservation" });
    verifiedOwner = appOwnerBinding(owner);
  } catch (error) { return reserve("Pre-request observation unavailable", error); }
  if (!armed()) return reserve("Scope stopped before request");
  const prompt = `Execute only selected lifecycle task ${packet.taskId}, attempt ${attemptId}.\n` +
      "This is existing scoped work, not a permission grant. Re-read canonical context before acting. " +
      "Use the supplied canonicalWorkerId with the state API's --worker option for only this attempt's " +
      "observations/results; never revise shared authority or derive that ID from an SDK session name. " +
      "Code ready is written implementation, not qualification or acceptance. Preserve decisions, unknown effects " +
      "and other owners. Do not spawn children, switch models or use native Run dispatch for this selected store.\n" +
      JSON.stringify({ stateRepository: args.repo, verifiedAppWorkspace: packet.ownerWorkspace,
        reportedRepository: packet.ownerRepository, canonicalWorkerId: packet.ownerSessionId,
        claimedAttemptId: attemptId, claimedInputs: claimed.inputs, observedPreClaimContext: claimed.context });
  const requestedAt = new Date().toISOString();
  const nativeToolCallId = `app-tool-${randomUUID()}`;
  const bound = await claim(() => armed() ? appState(args, invocation, "app-bind-request", {
    appRoot: { clientId: scope.rootClientId, runtimeOwner: scope.owner,
      repository: scope.targetBinding.repository,
      ...(scope.targetBinding.appTarget ? { appTarget: scope.targetBinding.appTarget } : {}) },
    projectId: scope.projectId, attemptId, ownerMetadata: verifiedOwner,
    targetBinding: scope.targetBinding, ownerWorkspace: packet.ownerWorkspace, workspaceBinding: packet.workspaceBinding,
    nativeToolCallId, requestedAt, promptSha256: createHash("sha256").update(prompt).digest("hex"),
  }) : { status: "failed", error: { code: "APP_DISARMED", message: "Scope stopped before request binding" } });
  if (bound.status !== "ok" || !bound.result?.bound)
    return reserve("Native request binding unavailable; no message requested", bound.error);
  Object.assign(packet, { attemptId, inputs: claimed.inputs, requestMade: false });
  if (!armed()) return reserve("Scope stopped after native request binding");
  let receipt, queueError;
  try {
    receipt = await appTool("send_session_message", { session_id: packet.ownerSessionId, message: prompt }, undefined,
      { id: nativeToolCallId, onInvoke: () => {
        if (!armed()) return false;
        packet.requestMade = true;
      } });
    queueError = appQueueError(receipt);
  } catch (error) {
    if (!packet.requestMade && error.code === "APP_DISARMED")
      return reserve("Scope stopped before native execute");
    receipt = { transportError: { name: error.name, message: String(error.message ?? error),
      ...(error.code ? { code: error.code } : {}), ...(error.details ? { route: error.details } : {}) } };
    queueError = appQueueError(receipt);
  }
  if (queueError) fail({ ...queueError, attemptId, taskId: packet.taskId });
  const observedAt = new Date().toISOString();
  const observation = await claim(async () => {
    let observed;
    try {
      observed = await appState(args, invocation, "app-observe-request", {
        appRoot: { clientId: scope.rootClientId, runtimeOwner: scope.owner }, projectId: scope.projectId,
        attemptId, ownerSessionId: packet.ownerSessionId, receipt, observedAt,
        commandId: `request-${attemptId}`, nativeToolCallId,
      });
    } catch (error) {
      observed = { status: "failed", error: { code: "APP_REQUEST_OBSERVATION_UNKNOWN",
        message: String(error.message ?? error) } };
    }
    if (observed.status !== "ok") fail({ code: "APP_REQUEST_OBSERVATION_UNKNOWN",
      message: "Native queue receipt could not be retained", details: observed.error,
      attemptId, taskId: packet.taskId });
    return observed;
  });
  const requestError = queueError || (observation.status !== "ok" ? {
    code: "APP_REQUEST_OBSERVATION_UNKNOWN", message: "Native queue receipt could not be retained",
    details: observation.error,
  } : undefined);
  return { status: requestError ? "failed" : "requested", disposition: "unknown", attemptId,
    ownerSessionId: packet.ownerSessionId, observedModel: packet.observedModel,
    inputs: claimed.inputs, requestSourceId: bound.result.requestSourceId,
    modelEvidence: packet.modelEvidence,
    requestMade: packet.requestMade, requestedAt, queueReplyObservedAt: observedAt, nativeQueueReceipt: receipt,
    ...(requestError ? { error: requestError } : {}),
    ...(observation.status !== "ok" ? { observationError: observation.error } : {}),
    limits: "Queue request is not acknowledgement, start, terminal result or acceptance. Reservation retained." };
}

async function armAppPool(args, invocation, key) {
  const host = await appRoot(args, invocation);
  if (!args.app_owners || typeof args.app_owners !== "object" || Array.isArray(args.app_owners) ||
      !Array.isArray(args.task_ids) || args.task_ids.some(id => typeof args.app_owners[id] !== "string"))
    return result({ status: "failed", error: { code: "APP_SCOPE_INVALID",
      message: "Bind each finite canonical task to an explicit existing App owner identity" } });
  const response = await appState(args, invocation, "app-scope", {
    appRoot: host.binding, taskIds: args.task_ids,
  });
  if (response.status !== "ok") return result(response);
  const scope = response.result;
  const target = Object.freeze({ ...args, repo: scope.repo, root_session_id: scope.rootClientId,
    app_owners: Object.freeze({ ...args.app_owners }) });
  const context = { sessionId: invocation.sessionId };
  let pool, routeFailure;
  let claims = Promise.resolve();
  const claim = async operation => {
    const prior = claims;
    let release;
    claims = new Promise(resolve => { release = resolve; });
    await prior;
    try { return await operation(); }
    finally { release(); }
  };
  const registered = createPoolReplenishment({
    binding: scope, taskIds: scope.taskIds,
    reservations: scope.reservations.map(row => ({ ...row, ownerSessionId: row.appOwnerId })),
    inspect: async (ids, binding, progress) => {
      try { return await appInspect(target, context, ids, binding, progress); }
      catch (error) { routeFailure = error.details; throw error; }
    },
    dispatch: packet => appDispatch(target, context, packet, scope, claim,
      () => pool.snapshot().status === "watching" && !semanticScope && !pendingDispatches && !active.size,
      error => pool.fail(error)),
    reconcile: (binding, progress) => appReconcile(target, context, binding, progress, claim),
  });
  const decorate = reading => reading.error && routeFailure ? { ...reading,
    error: { ...reading.error, details: { boundary: "app-watch", caller: session.sessionId,
      admission: reading.activeTaskIds.length ? "unknown" : "not_requested", route: routeFailure } } } : reading;
  pool = { ...registered, snapshot: () => decorate(registered.snapshot()),
    wake: async (...events) => decorate(await registered.wake(...events)),
    disarm: () => decorate(registered.disarm()) };
  watchedPools.set(key, pool);
  const reading = await pool.wake("register-app");
  if (invocation.signal?.aborted) pool.disarm();
  return result(reading);
}

tools.push({
  name: "architrave_native_watch",
  description: "Arm/read/disarm a finite native Run or selected-lifecycle App admission scope. Selected App claims and queue requests remain unknown reservations until scoped release; they are not start, completion or full refill acceptance. Event-driven canonical rereads, no deputy, timer or automatic resend.",
  parameters: { type: "object", properties: {
    repo: identitySchema.repo, run_id: identitySchema.run_id,
    action: { type: "string", enum: ["arm", "status", "disarm"] },
    task_ids: { type: "array", items: { type: "string" }, minItems: 1, maxItems: 50, uniqueItems: true },
    root_session_id: { type: "string", description: "Actual native App Root reference, verified against this joined caller" },
    target_session_id: { type: "string", minLength: 1,
      description: "Optional explicit current-Root-coordinated native worktree target; required when the agent Root has no path. Its project/repository must be selected by this Root; never a permission grant." },
    model_canvas_instance: { type: "string", description: "This Root's already-open AgentRadar instance; never another session's canvas" },
    app_owners: { type: "object", additionalProperties: { type: "string" },
      description: "Explicit native App owner IDs keyed by canonical task ID; no inferred namespace conversion" },
    model: { type: "string", description: "Only an explicit USER-requested existing owner model; never switches models" },
  }, required: ["repo", "action"], additionalProperties: false },
  handler: async (args, invocation) => {
    const app = args.root_session_id !== undefined;
    let key;
    try {
      const input = request(args, "incremental-ready", invocation);
      if (!app && args.target_session_id !== undefined)
        return result({ status: "failed", error: { code: "APP_PROVIDER_MISMATCH",
          message: "target_session_id requires selected-lifecycle App Root binding" } });
      if (app && args.run_id !== undefined)
        return result({ status: "failed", error: { code: "APP_PROVIDER_MISMATCH",
          message: "Selected lifecycle App scope and native Run scope cannot be combined" } });
      key = JSON.stringify([input.repo, app ? "selected-lifecycle-app" : input.runId]);
      const current = watchedPools.get(key);
      if (args.action === "status") return result(current ? current.snapshot() : {
        status: "not_registered", ...(app ? { clientTools: await appToolStatus() } : {}),
      });
      if (args.action === "disarm") return result(current ? current.disarm() : { status: "not_registered" });
      if (invocation.signal?.aborted) return result({ status: "failed",
        error: { code: "NATIVE_ABORTED", message: "Registration aborted before admission" } });
      if (current && (current.snapshot().status !== "disarmed" || current.snapshot().activeTaskIds.length))
        return result({ status: "failed", error: { code: "NATIVE_DISPATCH_ACTIVE",
          message: "This Run already has a scoped registration; read or disarm it without duplicating owners" } });
      if (app) return await armAppPool(args, invocation, key);
      if (typeof input.runId !== "string" || !input.runId)
        return result({ status: "failed", error: { code: "NATIVE_RUN_REQUIRED", message: "Native Run scope needs an explicit run id" } });
      const scopeConnection = pipe({ ...request(args, "incremental-scope", invocation), taskIds: args.task_ids });
      let scope;
      try {
        const reply = await bounded(scopeConnection.next(), "preflight", Date.now() + PREFLIGHT_MS,
          { signal: invocation.signal });
        if (reply.status !== "ok") return result(reply);
        scope = reply.result;
      } finally {
        try { await bounded(scopeConnection.close(), "cleanup", Date.now() + RECOVERY_MS); }
        catch { scopeConnection.child.kill(); }
      }
      const context = { sessionId: input.owner, toolCallId: `watch:${invocation.toolCallId}` };
      const target = { repo: input.repo, run_id: input.runId, objectiveVersion: scope.objectiveVersion };
      const pool = createPoolReplenishment({
        binding: { provider: scope.provider, owner: scope.owner, repo: scope.repo, runId: scope.runId,
          objectiveVersion: scope.objectiveVersion },
        taskIds: scope.taskIds,
        inspect: ids => inspectIncremental(target, context, ids),
        dispatch: packet => dispatchPacket(target, context, packet),
      });
      watchedPools.set(key, pool);
      const reading = await pool.wake("register");
      if (invocation.signal?.aborted) pool.disarm();
      return result(reading);
    } catch (error) {
      if (!app) throw error;
      const registered = key && watchedPools.has(key);
      return result({ status: "failed",
        ...(!registered ? { claimMade: false, requestMade: false } : {}),
        error: {
          code: error.code || /^([A-Z][A-Z0-9_]+):/.exec(String(error.message))?.[1] || "APP_WATCH_FAILED",
          message: "App watch failed; inspect scoped diagnostics before any retry",
          details: { boundary: "app-watch", caller: session.sessionId,
            admission: registered ? "unknown" : "not_requested",
            route: error.details || { method: "architrave_native_watch", cause: appSafeCause(error) } },
        } });
    }
  },
});

tools.push({
  name: "architrave_native_incremental",
  description: "Drain the currently eligible subset of one to fifty supplied canonical Run tasks through bounded native dispatch; refill on each actual terminal outcome, not whole-wave settlement. Never retries an attempted task, accepts a candidate, reconciles missing owners, or interrupts frozen qualification. No universal busy-sidebar launching guarantee.",
  parameters: { type: "object", properties: {
    repo: identitySchema.repo, run_id: identitySchema.run_id,
    task_ids: { type: "array", items: { type: "string" }, minItems: 1, maxItems: 50, uniqueItems: true },
  }, required: ["repo", "run_id", "task_ids"], additionalProperties: false },
  handler: async (args, invocation) => {
    const scope = workKey(request({ repo: args.repo, run_id: args.run_id }, "incremental-ready", invocation));
    if (incrementalScopes.has(scope)) return result({ status: "failed", outcomes: [],
      held: args.task_ids.map(taskId => ({ taskId, code: "NATIVE_DISPATCH_ACTIVE",
        reason: "Another incremental invocation owns this Run scope; no duplicate requests" })) });
    incrementalScopes.add(scope);
    try {
    const outcome = await incrementalDispatch(args.task_ids,
      ids => inspectIncremental(args, invocation, ids),
      packet => dispatchPacket(args, invocation, packet), invocation.signal);
    return result({ status: outcome.error || outcome.aborted || outcome.outcomes.some(item => item.outcome.status === "failed") ? "failed" : "ok",
      ...outcome });
    } finally { incrementalScopes.delete(scope); }
  },
});

// #94: when a coordinator-facing transition (a dispatch's terminal result, cancel/reconcile, recovery or a gate)
// leaves a misowned-blocker route actionable (its READY owner is admissible and no routed attempt was tried),
// admit that correction once through the same dispatch path, capacity checks, grants and Run start transaction.
// Event-driven by that tool call only: no timer, no running-owner interruption, at most one follow-up per call,
// and a follow-up never triggers another. Read-only status/routes never dispatch.
const dispatchOnce = tools[0].handler;
async function canonicalActionableRoutes(args, invocation) {
  const connection = pipe(request({ repo: args.repo, run_id: args.run_id }, "routes", invocation));
  try {
    const reply = await bounded(connection.next(), "preflight", Date.now() + RECOVERY_MS, { signal: invocation.signal });
    return Array.isArray(reply?.result?.actionableRoutes) ? reply.result.actionableRoutes : [];
  } finally {
    try { await bounded(connection.close(), "cleanup", Date.now() + RECOVERY_MS); } catch { connection.child.kill(); }
  }
}
async function followActionableRoute(trigger, args, invocation, reply) {
  let value;
  try { value = JSON.parse(reply.textResultForLlm); } catch { return reply; }
  if (invocation.signal?.aborted || !args.run_id) return reply;
  const ownership = value?.result?.ownership ?? value?.candidate?.result?.ownership;
  let routes;
  try {
    routes = Array.isArray(ownership?.actionableRoutes) ? ownership.actionableRoutes :
      trigger === "dispatch" ? [] : await canonicalActionableRoutes(args, invocation);
  } catch (error) {
    return { ...reply, textResultForLlm: JSON.stringify({ ...value, routedFollowUp: { trigger, outcome: {
      status: "failed", error: { code: "ROUTE_UNAVAILABLE", stage: "preflight", message: String(error.message ?? error) } } } }) };
  }
  const next = routes.find(route => route.fingerprint !== args.routed_blocker);
  if (!next) return reply;
  let outcome;
  try {
    outcome = JSON.parse((await dispatchOnce({ repo: args.repo, run_id: args.run_id, task_id: next.responsibleTaskId,
      routed_blocker: next.fingerprint, ...(next.reqs?.length ? { reqs: next.reqs } : {}) }, invocation)).textResultForLlm);
  } catch (error) {
    outcome = thrownFailure(error);
  }
  return { ...reply, textResultForLlm: JSON.stringify({ ...value, routedFollowUp: {
    fingerprint: next.fingerprint, responsibleTaskId: next.responsibleTaskId, trigger,
    triggerTaskId: args.task_id ?? null, detectedAt: next.detectedAt, outcome } }) };
}
tools[0].handler = async (args, invocation) => followActionableRoute("dispatch", args, invocation,
  await dispatchOnce(args, invocation));
for (const [name, trigger] of [["architrave_native_cancel", "cancel"], ["architrave_native_recover", "recover"],
  ["architrave_native_gate", "gate"]]) {
  const tool = tools.find(item => item.name === name);
  const original = tool.handler;
  tool.handler = async (args, invocation) => followActionableRoute(trigger, args, invocation,
    await original(args, invocation));
}

function wakeRegisteredPools() {
  for (const pool of watchedPools.values()) {
    if (pool.snapshot().binding.owner !== session.sessionId) pool.disarm();
    else void pool.wake("native-invalidation");
  }
}
for (const tool of tools.filter(item => ["architrave_native_dispatch", "architrave_native_gate",
    "architrave_native_cancel", "architrave_native_recover"].includes(item.name))) {
  const original = tool.handler;
  tool.handler = async (args, invocation) => {
    try { return await original(args, invocation); }
    finally { wakeRegisteredPools(); }
  };
}
session = await joinSession({ tools });
session.on(event => {
  if (["session.background_tasks_changed", "subagent.completed", "subagent.failed",
      "pending_messages.modified"].includes(event.type) ||
      event.type === "user.message" && event.data?.source === "agent-coordinator-results")
    wakeRegisteredPools();
});
