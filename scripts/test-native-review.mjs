import assert from "node:assert/strict";
import { mkdtemp, mkdir, readFile, writeFile, copyFile, rm, realpath } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";
import { spawn, spawnSync } from "node:child_process";
import { getEventListeners } from "node:events";
import vm from "node:vm";
import * as poolHelpers from "../extensions/architrave-native/pool_replenishment.mjs";

const ROOT = fileURLToPath(new URL("../", import.meta.url));
const admissionOnly = process.argv.includes("--admission-only");
const admissionCase = admissionOnly && process.argv.includes("--case") ?
    process.argv[process.argv.indexOf("--case") + 1] : "all";
if (admissionOnly) assert.ok(["all", "40", "42", "43"].includes(admissionCase));
if (process.argv.includes("--review-corrections")) {
    await reviewCorrectionControls();
    process.exit(0);
}
if (process.argv.includes("--incremental-replay")) {
    await replayIncremental();
    process.exit(0);
}

async function reviewCorrectionControls() {
    const source = await readFile(join(ROOT, "extensions/architrave-native/bridge.mjs"), "utf8");
    const begin = source.indexOf("export async function incrementalDispatch(");
    const core = source.slice(begin, source.indexOf("// workers.maxParallel", begin)).replace("export ", "");
    const failure = error => ({ status: "failed", error: {
        code: /^([A-Z][A-Z_]+):/.exec(String(error.message ?? error))?.[1] || "NATIVE_HOST_FAILED",
        message: String(error.message ?? error),
    } });
    const incremental = vm.runInNewContext(core + "; incrementalDispatch",
        { ...poolHelpers, thrownFailure: failure });
    const selected = process.argv.includes("--case") ? process.argv[process.argv.indexOf("--case") + 1] : "all";
    assert.ok(["all", "capacity", "failure", "unknown-result"].includes(selected));
    const controls = [];
    if (["all", "capacity"].includes(selected)) for (const code of [
        "CHILD_LIMIT", "MUTATION_DENIED", "TASK_NOT_READY",
        "NATIVE_HOST_FAILED", "NATIVE_TRANSPORT_INVALID", "RECONCILIATION_REQUIRED",
    ]) for (const rejected of [false, true]) {
        const requests = [];
        let reads = 0;
        const returned = {};
        returned.promise = new Promise(resolve => { returned.resolve = resolve; });
        const running = incremental(["A", "B"], async () => {
            if (!reads++) return { slots: 1, ready: [{ taskId: "A" }], held: [] };
            await returned.promise;
            return { slots: 1, ready: [{ taskId: "B" }], held: [] };
        }, packet => {
            requests.push(packet.taskId);
            if (packet.taskId === "B") return Promise.resolve({ status: "ok" });
            return rejected ? Promise.reject(new Error(`${code}: guarded admission refused`)) :
                Promise.resolve({ status: "failed", error: { code, message: code } });
        });
        for (let i = 0; i < 8; i++) await Promise.resolve();
        assert.deepEqual(requests, ["A"]);
        returned.resolve();
        const state = await running;
        const local = ["CHILD_LIMIT", "MUTATION_DENIED", "TASK_NOT_READY"].includes(code);
        assert.deepEqual(requests, local ? ["A", "B"] : ["A"], `${code}: capacity return`);
        assert.equal(state.error?.code, local ? undefined : code);
        assert.equal(state.outcomes[0].outcome.error.code, code);
        assert.deepEqual(Array.from(state.remainingTaskIds), local ? [] : ["B"]);
        controls.push({ code, rejected, reads, requests, refusedARetries: 0 });
    }
    const failedFrames = [
        { status: "failed", result: { status: "failed", observedHostStatus: "failed",
            errors: ["host worker failed"] } },
        { status: "ok", result: { status: "failed", errors: ["host worker failed"] } },
        { status: "unknown" },
        null,
    ];
    const unknownFrames = [
        { status: "ok", result: { status: "unknown", detail: "not a native candidate" } },
        { status: "ok", result: {} },
        { status: "ok", result: null },
        { status: "ok", result: "candidate" },
    ];
    if (selected !== "capacity") for (const frame of selected === "unknown-result" ? unknownFrames :
        selected === "all" ? [...failedFrames, ...unknownFrames] : failedFrames) {
        const requests = [];
        const state = await incremental(["A", "B"], async ids => ({
            slots: 1, ready: ids.map(taskId => ({ taskId })), held: [],
        }), packet => {
            requests.push(packet.taskId);
            return Promise.resolve(packet.taskId === "A" ? frame : { status: "ok" });
        });
        assert.deepEqual(requests, ["A"], "failed or unknown frame must latch before B");
        assert.equal(state.error.code, "NATIVE_HOST_FAILED");
        assert.deepEqual(Array.from(state.remainingTaskIds), ["B"]);
        assert.equal(state.outcomes.length, 1);
        if (frame?.result) assert.deepEqual(state.outcomes[0].outcome.result, frame.result);
        controls.push({ frame, requests, failure: state.error.code });
    }
    if (selected === "unknown-result") for (const frame of [
        { status: "ok", result: { status: "candidate" } },
        { status: "failed", error: { code: "TASK_NOT_READY", message: "Explicit task-local refusal" } },
    ]) {
        const requests = [];
        const state = await incremental(["A", "B"], async ids => ({
            slots: 1, ready: ids.map(taskId => ({ taskId })), held: [],
        }), packet => { requests.push(packet.taskId); return Promise.resolve(packet.taskId === "A" ? frame : { status: "ok" }); });
        assert.deepEqual(requests, ["A", "B"]);
        assert.equal(state.error, undefined);
        controls.push({ frame, requests });
    }
    console.log(JSON.stringify({ evidence: "actual finite core; contract inputs, not live host behavior", controls }, null, 2));
}

async function replayIncremental() {
    const fixture = JSON.parse(await readFile(join(ROOT, "benchmarks/fixtures/incremental-dispatch/backlog.json"), "utf8"));
    let baselineSource = "";
    for await (const chunk of process.stdin) baselineSource += chunk;
    const source = await readFile(join(ROOT, "extensions/architrave-native/bridge.mjs"), "utf8");
    const begin = source.indexOf("export async function incrementalDispatch(");
    assert.ok(begin >= 0, "candidate has no genuine incremental dispatcher");
    const core = source.slice(begin, source.indexOf("// workers.maxParallel", begin)).replace("export ", "");
    const failure = error => ({ status: "failed", error: { code: "NATIVE_HOST_FAILED", message: String(error) } });
    const incremental = vm.runInNewContext(core + "; incrementalDispatch", { ...poolHelpers, thrownFailure: failure });
    const batchStart = baselineSource.indexOf('name: "architrave_native_batch"');
    const handlerStart = baselineSource.indexOf("handler: async", batchStart) + "handler: ".length;
    const handlerEnd = baselineSource.indexOf("\n});", handlerStart);
    assert.ok(batchStart >= 0 && handlerEnd > handlerStart, "unchanged baseline batch seam missing");
    const baselineHandler = baselineSource.slice(handlerStart, handlerEnd).trim().replace(/,$/, "");
    const trials = [];
    const controls = [];
    for (let repetition = 0; repetition < fixture.repetitions; repetition++) {
        for (const arm of ["baseline-fixed-wave", "incremental"]) trials.push(await trial(arm, repetition));
    }
    for (const control of ["no-resource", "permission", "quota", "throttle", "long-qualification", "missing-owner"])
        controls.push(await trial("incremental", 0, control));
    const positive = trials.filter(row => row.arm === "incremental");
    assert.ok(positive.every(row => row.firstStart < row.planningComplete), "ready subset must start before complete planning");
    assert.ok(positive.every(row => row.maxActive === fixture.capacity && row.completed === 32));
    assert.ok(trials.every(row => row.duplicates === 0 && row.conflicts === 0 && row.falseReadiness === 0));
    assert.ok(controls.filter(row => ["no-resource", "permission", "long-qualification"].includes(row.control))
        .every(row => row.started === 0));
    assert.ok(controls.filter(row => ["quota", "throttle"].includes(row.control))
        .every(row => row.failedRequests === 1 && row.held > 0));
    assert.ok(controls.find(row => row.control === "missing-owner").missingOwnerRecovery === null);
    const summary = {};
    for (const arm of ["baseline-fixed-wave", "incremental"]) {
        const rows = trials.filter(row => row.arm === arm);
        summary[arm] = Object.fromEntries(["latencyMedian", "latencyP95", "occupancy", "completedPerHour", "acceptedPerHour"]
            .map(key => [key, { min: Math.min(...rows.map(row => row[key])),
                median: quantile(rows.map(row => row[key]), 0.5), max: Math.max(...rows.map(row => row[key])) }]));
    }
    const report = JSON.stringify({ evidence: "deterministic synthetic virtual seconds; no model/host speed or cost evidence",
        graphItems: fixture.tasks.length, independentScopes: 20, capacity: fixture.capacity, repetitions: fixture.repetitions,
        baseline: "unchanged native batch handler, modeled full-plan/fixed-wave coordinator policy (not required by baseline code)",
        candidate: "actual incrementalDispatch core, same graph/delays/resources/acceptance",
        cost: null, summary, trials, controls }, null, 2);
    await new Promise((resolve, reject) => process.stdout.write(report + "\n", error => error ? reject(error) : resolve()));

    function quantile(values, q) {
        const sorted = values.slice().sort((a, b) => a - b);
        return sorted[Math.max(0, Math.ceil(q * sorted.length) - 1)] ?? null;
    }
    async function trial(arm, repetition, control = null) {
        let now = 0, analyzed = 0, planningComplete = null, finished = false, failureValue;
        let active = 0, maxActive = 0, area = 0, areaAt = 0, failedRequests = 0;
        const events = [], traces = new Map(), liveScopes = new Set(), attempts = new Set();
        const completed = new Set(fixture.tasks.filter(task => task.completed).map(task => task.id));
        let duplicates = 0, conflicts = 0, falseReadiness = 0;
        const capacity = ["no-resource", "long-qualification"].includes(control) ? 0 : fixture.capacity;
        const schedule = (at, action) => events.push({ at, action });
        const account = () => { area += active * (now - areaAt); areaAt = now; };
        const readyAt = task => !(task.depends || []).length ? 0 :
            (task.depends || []).every(id => completed.has(id)) ?
                Math.max(...task.depends.map(id => traces.get(id)?.acceptance ?? 0)) : null;
        const inspect = ids => new Promise(resolve => {
            const next = Math.min(fixture.tasks.length, analyzed + (analyzed ? 3 : 12));
            schedule(now + (next - analyzed) * fixture.planningDelay, () => {
                analyzed = next;
                if (analyzed === fixture.tasks.length) planningComplete ??= now;
                const selectedScopes = new Set();
                const ready = [], held = [];
                for (const task of fixture.tasks) {
                    if (!ids.includes(task.id)) continue;
                    const reason = control === "permission" ? "permission" : task.hold || (task.completed ? "completed" : null) ||
                        (fixture.tasks.indexOf(task) >= analyzed ? "planning" : null) ||
                        (readyAt(task) === null ? "dependency" : null) ||
                        (liveScopes.has(task.scope) || selectedScopes.has(task.scope) ? "overlap" : null) ||
                        (!capacity ? control : null);
                    if (reason) held.push({ taskId: task.id, code: reason, reason });
                    else {
                        selectedScopes.add(task.scope);
                        ready.push({ taskId: task.id, reqs: [], mutablePaths: [task.scope],
                            ownerHandle: task.idleOwner ? `idle-${task.id}` : null });
                    }
                }
                resolve({ ready, held, slots: Math.max(0, capacity - active) });
            });
        });
        const dispatch = packet => {
            const task = fixture.tasks.find(task => task.id === packet.taskId);
            if (attempts.has(task.id)) duplicates++;
            attempts.add(task.id);
            assert.ok(attempts.size <= fixture.budget.maxDispatches &&
                task.duration + fixture.ackDelay + fixture.startDelay < fixture.budget.maxTaskSeconds,
                "both arms retain the same finite dispatch/task budget");
            const trace = { taskId: task.id, discovery: 0, dependencyReady: readyAt(task), reservation: now,
                dispatchRequest: now, acknowledgement: null, actualStart: null, usefulOutcome: null, acceptance: null,
                reusedOwner: Boolean(packet.ownerHandle) };
            traces.set(task.id, trace);
            if (["quota", "throttle", "missing-owner"].includes(control) && attempts.size === 1) {
                failedRequests++;
                return Promise.resolve({ status: "failed", error: { code: control === "missing-owner" ?
                    "NATIVE_RECOVERY_PENDING" : "NATIVE_HOST_FAILED", message: control } });
            }
            return new Promise(resolve => schedule(now + fixture.ackDelay + repetition % 3, () => {
                trace.acknowledgement = now;
                schedule(now + fixture.startDelay, () => {
                    if (task.hold || readyAt(task) === null || control === "permission") falseReadiness++;
                    if (liveScopes.has(task.scope)) conflicts++;
                    liveScopes.add(task.scope);
                    account(); active++; maxActive = Math.max(maxActive, active);
                    trace.actualStart = now;
                    schedule(now + task.duration + (repetition + Number(task.id.slice(1))) % 3, () => {
                        account(); active--; liveScopes.delete(task.scope);
                        trace.usefulOutcome = trace.acceptance = now;
                        completed.add(task.id);
                        resolve({ status: "ok", result: { status: "candidate" } });
                    });
                });
            }));
        };
        const run = async () => {
            if (arm === "incremental") return incremental(fixture.tasks.map(task => task.id), inspect, dispatch);
            await new Promise(resolve => schedule(fixture.tasks.length * fixture.planningDelay, () => {
                analyzed = fixture.tasks.length; planningComplete = now; resolve();
            }));
            const batch = vm.runInNewContext("(" + baselineHandler + ")", {
                tools: [{ handler: (args) => dispatch({ taskId: args.task_id }).then(value => ({
                    textResultForLlm: JSON.stringify(value), resultType: value.status === "failed" ? "failure" : "success" })) }],
                result: value => ({ textResultForLlm: JSON.stringify(value), resultType: "failure" }), thrownFailure: failure,
            });
            const remaining = new Set(fixture.tasks.map(task => task.id));
            while (remaining.size) {
                const reading = await inspect([...remaining]);
                const wave = reading.ready.slice(0, capacity);
                if (!wave.length) break;
                for (const packet of wave) remaining.delete(packet.taskId);
                await batch({ repo: "synthetic", run_id: "synthetic", task_ids: wave.map(packet => packet.taskId) }, {});
            }
            return { remainingTaskIds: [...remaining] };
        };
        const pending = run().then(value => { finished = true; return value; }, error => { finished = true; failureValue = error; });
        let ticks = 0;
        while (!finished) {
            await new Promise(resolve => setImmediate(resolve));
            if (finished) break;
            assert.ok(events.length && ticks++ < 10000, "replay stalled without a modeled event");
            events.sort((a, b) => a.at - b.at);
            const event = events.shift(); now = event.at; event.action();
        }
        const output = await pending;
        if (failureValue) throw failureValue;
        account();
        const started = [...traces.values()].filter(trace => trace.actualStart !== null);
        const latencies = started.map(trace => trace.actualStart - trace.dependencyReady);
        const count = started.filter(trace => trace.acceptance !== null).length;
        return { arm, repetition, control, elapsed: now, firstStart: started.length ? Math.min(...started.map(t => t.actualStart)) : null,
            planningComplete, latencyMedian: quantile(latencies, 0.5), latencyP95: quantile(latencies, 0.95),
            occupancy: capacity && now ? area / (capacity * now) : 0, started: started.length, maxActive,
            completed: count, accepted: count, completedPerHour: now ? count * 3600 / now : 0,
            acceptedPerHour: now ? count * 3600 / now : 0, duplicates, conflicts, falseReadiness, failedRequests,
            held: output.remainingTaskIds.length, missingOwnerRecovery: null,
            regression: { readySubsetBeforePlanning: started.length > 0 &&
                Math.min(...started.map(t => t.actualStart)) < planningComplete,
                refillBeforeSlowPeer: (traces.get("t11")?.actualStart ?? Infinity) <
                    (traces.get("t01")?.usefulOutcome ?? -Infinity) },
            reusedOwners: started.filter(trace => trace.reusedOwner).length,
            recoveryLimit: "No invented terminal proof; missing-owner reconciliation is held, not automatically retried",
            traces: [...traces.values()] };
    }
}

const root = await realpath(await mkdtemp(join(tmpdir(), "native-semantic-sdk-")));
const trust = join(root, "trust");
const repo = join(root, "repo");
const sha = value => createHash("sha256").update(value).digest("hex");
const command = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const executable = spawnSync(command, ["-c", "import sys;from pathlib import Path;print(Path(sys.executable).resolve())"], { encoding: "utf8" });
assert.equal(executable.status, 0, executable.stderr);
const python = executable.stdout.trim();
let definition, cancelDefinition, options, current, taskRpc, count = 0, failCleanup = true;
let conflictCompletion = false;
const listeners = new Set();
const tasks = new Map();
let assertions = 0;
const ok = (value, message) => { assert.ok(value, message || JSON.stringify(value)); assertions++; };
try {
    const setup = spawnSync(python, ["-c", `
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1])/'harness'))
from architrave_runtime import RunStore
import subprocess
r=Path(sys.argv[2]);r.mkdir()
def git(*args):subprocess.run(['git',*args],cwd=r,check=True,capture_output=True)
git('init','-q');git('config','user.name','Fixture');git('config','user.email','fixture@example.invalid')
(r/'.gitignore').write_text('.architrave/\\n')
(r/'README.md').write_text('Public synthetic source\\n')
(r/'public').mkdir();(r/'public'/'example.md').write_text('Public tracked nested source\\n')
(r/'src').mkdir();(r/'src'/'sk-abcdefgh.py').write_text('Public filename fixture, not a credential\\n')
(r/'architrave.config.json').write_text(json.dumps({'kind':'knowledge','build':'git diff --check','test':'git diff --check','review':{'crossFamily':True},'workers':{'maxParallel':20}}))
git('add','.');git('commit','-qm','fixture')
s=RunStore(r)
s.create(run_id='review',goal='Source',outcome='Reviewed',criteria=[{'id':'QUAL','description':'Review source','scope':'fixture','risk':'R3','verificationType':'semantic','blocking':True}])
s.add_task('review',{'id':'source','objective':'Read source','acceptanceCriteria':['QUAL'],'workerProfile':'native','risk':'R3','pushback':'KEEP:fixture','workPacket':{'budget':{'timeoutSeconds':120,'maxOutputBytes':8192,'maxTurns':20}}})
`, ROOT, repo], { encoding: "utf8" });
    assert.equal(setup.status, 0, setup.stderr);
    await mkdir(join(trust, "harness"), { recursive: true });
    const files = {};
    const { readdir } = await import("node:fs/promises");
    for (const name of await readdir(join(ROOT, "harness"))) if (name.endsWith(".py")) {
        const destination = join(trust, "harness", name);
        await copyFile(join(ROOT, "harness", name), destination);
        files[destination] = sha(await readFile(destination));
    }
    const poolHelper = join(trust, "extensions", "architrave-native", "pool_replenishment.mjs");
    await mkdir(join(trust, "extensions", "architrave-native"), { recursive: true });
    await copyFile(join(ROOT, "extensions", "architrave-native", "pool_replenishment.mjs"), poolHelper);
    files[poolHelper] = sha(await readFile(poolHelper));
    await mkdir(join(trust, "gates"));
    const gate = join(trust, "gates", "gate_runner.py");
    await copyFile(join(ROOT, "gates", "gate_runner.py"), gate);
    files[gate] = sha(await readFile(gate));
    const source = await readFile(join(ROOT, "extensions", "architrave-native", "bridge.mjs"), "utf8");
    const entry = join(trust, "extension.mjs");
    await writeFile(entry, source);
    await writeFile(join(trust, "installation.json"), JSON.stringify({
        root: trust, version: "fixture", python, pythonSha256: sha(await readFile(python)),
        extensionSha256: sha(Buffer.from(source)), files,
    }));
    const emit = event => { for (const listener of listeners) listener(event); };
    const sdk = {
        joinSession: async config => {
            options = config;
            ok(!Object.hasOwn(options, "hooks"));
            definition = config.tools.find(tool => tool.name === "architrave_native_review");
            cancelDefinition = config.tools.find(tool => tool.name === "architrave_native_cancel");
            return {
                sessionId: "owner-one", on: callback => { listeners.add(callback); return () => listeners.delete(callback); },
                rpc: { tasks: taskRpc = {
                    list: async () => ({ tasks: [...tasks.values()] }),
                    startAgent: async args => {
                        ok(!Object.hasOwn(args, "model"));
                        count++;
                        const id = `agent-${count}`;
                        const subject = JSON.parse(args.prompt.split("Bound subject:\n")[1].split("\nTracked regular source inventory")[0]);
                        const report = { verdict: "PASS", criteria: subject.criteria,
                            sourceCommit: subject.source.commit, sourceSha256: subject.source.sha256,
                            challenge: subject.challenge, summary: "SDK fixture, not live evidence.", findings: [] };
                        current = { id, type: "agent", status: "running", prompt: args.prompt,
                            description: args.description };
                        tasks.set(id, current);
                        ok(!Object.hasOwn(options, "hooks"));
                        const inventory = JSON.parse(args.prompt.split(
                            "Tracked regular source inventory (no recursive glob or directory view; search only these files):\n")[1]);
                        ok(inventory.includes(join(repo, "README.md")));
                        ok(inventory.includes(join(repo, "src", "sk-abcdefgh.py")));
                        ok(inventory.every(path => !path.startsWith(join(repo, ".architrave") + sep) &&
                            !path.startsWith(join(repo, ".git") + sep)));
                        setTimeout(() => {
                            current.status = "idle"; current.latestResponse = JSON.stringify(report);
                            if (conflictCompletion) {
                                for (const suffix of ["one", "two"]) emit({ type: "subagent.completed",
                                    id: "conflict-" + suffix, agentId: id, timestamp: new Date().toISOString(),
                                    data: { toolCallId: id, agentName: args.agentType, firstDispatchedModel: "claude-fixture" } });
                                return;
                            }
                            emit({ type: "subagent.completed", id: `completion-${count}`, agentId: id,
                                timestamp: new Date().toISOString(),
                                data: { toolCallId: id, agentName: args.agentType, firstDispatchedModel: args.agentType === "rubber-duck" ? "claude-fixture" : "gpt-fixture",
                                    modelSelectionSource: "fixture", cancelled: false } });
                            emit({ type: "session.background_tasks_changed" });
                        }, 30);
                        return { agentId: id };
                    },
                    cancel: async ({ id }) => {
                        if (failCleanup) {
                            failCleanup = false;
                            tasks.get(id).status = "running";
                            throw new Error("fixture cleanup transport failure");
                        }
                        if (tasks.has(id)) tasks.get(id).status = "cancelled"; return { cancelled: true };
                    },
                    remove: async ({ id }) => { tasks.delete(id); return { removed: true }; },
                } },
            };
        },
    };
    const context = vm.createContext({ Buffer, process, performance, setTimeout, clearTimeout });
    const module = new vm.SourceTextModule(source, {
        context, identifier: entry, initializeImportMeta: meta => { meta.url = new URL(`file:///${entry.replaceAll("\\", "/")}`).href; },
        importModuleDynamically: async () => {
            const helper = new vm.SourceTextModule(await readFile(poolHelper, "utf8"), { context });
            await helper.link(() => { throw new Error("Pool helper must not import another runtime"); });
            await helper.evaluate(); return helper;
        },
    });
    await module.link(async name => {
        const values = name === "@github/copilot-sdk/extension" ? sdk : await import(name);
        return new vm.SyntheticModule(Object.keys(values), function () {
            for (const [key, value] of Object.entries(values)) this.setExport(key, value);
        }, { context });
    });
    await module.evaluate();
    if (process.argv.includes("--incremental-only")) {
        const setup = spawnSync(python, ["-c", `
import sys,json,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1])/'harness'))
from architrave_runtime import RunStore
r=Path(sys.argv[2])
c=json.loads((r/'architrave.config.json').read_text());c['workers']['maxParallel']=2
(r/'architrave.config.json').write_text(json.dumps(c))
subprocess.run(['git','add','.'],cwd=r,check=True,capture_output=True)
subprocess.run(['git','commit','-qm','two-slot incremental fixture'],cwd=r,check=True,capture_output=True)
s=RunStore(r)
for run in ['incremental','claims']:
 s.create(run_id=run,goal='Incremental native dispatch',outcome='Useful candidates without duplicate owners',criteria=[{'id':'FIX','description':'Read source','scope':'fixture','risk':'R0','verificationType':'deterministic','blocking':True}])
 for i in range(5 if run=='incremental' else 2):
  s.add_task(run,{'id':f't{i}','objective':'Read README','acceptanceCriteria':['FIX'],'risk':'R0','workerProfile':'native','pushback':'KEEP:fixture','workPacket':{'budget':{'timeoutSeconds':30,'maxTurns':4,'maxOutputBytes':800}}})
s.add_task('incremental',{'id':'dependent','objective':'Wait for acceptance','dependencies':['t0'],'acceptanceCriteria':['FIX'],'risk':'R0','workerProfile':'native','pushback':'KEEP:fixture'})
s.add_task('incremental',{'id':'denied','objective':'Edit without a grant is held','mutablePaths':['src/denied.py'],'acceptanceCriteria':['FIX'],'risk':'R0','workerProfile':'native','pushback':'KEEP:fixture'})
`, ROOT, repo], { encoding: "utf8" });
        assert.equal(setup.status, 0, setup.stderr);
        const tool = options.tools.find(tool => tool.name === "architrave_native_incremental");
        assert.ok(tool, "baseline has no incremental admission tool"); assertions++;
        const failedRead = await module.namespace.incrementalDispatch(["unread"], async () => {
            throw new Error("NATIVE_HOST_FAILED: unavailable host listing");
        }, async () => { throw new Error("must not dispatch"); });
        ok(failedRead.error?.code === "NATIVE_HOST_FAILED" && failedRead.outcomes.length === 0,
            "failed inspection must not return success-shaped work");
        let starts = 0, maxRunning = 0, releaseSlow;
        const trace = [];
        taskRpc.cancel = async ({ id }) => {
            if (tasks.has(id)) tasks.get(id).status = "cancelled";
            return { cancelled: true };
        };
        taskRpc.startAgent = async args => {
            const id = `incremental-owner-${++starts}`;
            tasks.set(id, { id, type: "agent", status: "running", prompt: args.prompt, description: args.description });
            maxRunning = Math.max(maxRunning, [...tasks.values()].filter(task => task.status === "running").length);
            trace.push({ id, phase: "start", at: Date.now(), name: args.name });
            emit({ type: "assistant.turn_start", agentId: id, timestamp: new Date().toISOString() });
            const complete = () => {
                if (!tasks.has(id)) return;
                tasks.get(id).status = "idle";
                tasks.get(id).latestResponse = "Synthetic RPC candidate; not product acceptance.";
                trace.push({ id, phase: "outcome", at: Date.now() });
                emit({ type: "subagent.completed", agentId: id, id: `done-${id}`,
                    timestamp: new Date().toISOString(), data: { firstDispatchedModel: "gpt-fixture" } });
            };
            if (args.name.includes(" t0 ") && args.prompt.includes("Current Run: incremental."))
                releaseSlow = complete;
            else setTimeout(complete, 50);
            if (starts === 3 && releaseSlow) setTimeout(releaseSlow, 50);
            return { agentId: id };
        };
        const invoke = (run_id, task_ids, label) => tool.handler({ repo, run_id, task_ids },
            { sessionId: "owner-one", toolCallId: label }).then(reply => JSON.parse(reply.textResultForLlm));
        const output = await invoke("incremental", ["t0","t1","t2","t3","t4","dependent","denied"], "incremental");
        ok(output.status === "ok" && output.outcomes.length === 5, JSON.stringify(output));
        ok(starts === 5 && maxRunning === 2);
        ok(output.held.some(item => item.taskId === "dependent") && output.held.some(item => item.taskId === "denied"));
        const slowOwner = trace.find(row => row.phase === "start" && row.name.includes(" t0 ")).id;
        const slow = trace.find(row => row.phase === "outcome" && row.id === slowOwner);
        ok(trace.some(row => row.phase === "start" && row.id === "incremental-owner-3" && row.at < slow.at),
            "freed slot must refill before the slow wave peer completes");
        for (const item of output.outcomes) {
            ok(Boolean(item.discoveredAt && item.readinessObservedAt));
            const observation = item.outcome.result.hostObservation;
            ok(Boolean(observation.dispatchRequestedAt && observation.acknowledgedAt && observation.actualStartedAt));
            ok(observation.startEvidence.includes("joined"));
        }
        const noRedispatch = await invoke("incremental", ["t0","t1","t2","t3","t4"], "held-candidates");
        ok(noRedispatch.outcomes.length === 0 && starts === 5, "candidate is not acceptance or automatic retry");
        const claims = await Promise.all([invoke("claims", ["t0","t1"], "claim-one"),
            invoke("claims", ["t0","t1"], "claim-two")]);
        ok(starts === 7 && maxRunning === 2, JSON.stringify(claims));
        ok(tasks.size === 0 && listeners.size === 1, "fixture owners cleaned up; one registered session observer remains");
        console.log(`PASS incremental joined-RPC fixtures: ${assertions} assertions; synthetic RPC, not live host qualification`);
    } else {
    if (!admissionOnly) {
    assert.throws(() => module.namespace.semanticReviewPrompt("Bound subject", Array.from({ length: 4096 },
        (_, index) => join(repo, "source-" + index + "-" + "x".repeat(120) + ".py"))),
        error => error.message.includes("SEMANTIC_PROMPT_TOO_LARGE")); assertions++;
    ok(module.namespace.semanticReviewPrompt("Bound subject", [join(repo, "README.md")]).includes("README.md"));
    const args = { repo, run_id: "review", task_id: "source", reviewer: "rubber-duck" };
    const invocation = { sessionId: "owner-one", toolCallId: "call-one" };
    const remove = taskRpc.remove;
    delete taskRpc.remove;
    await assert.rejects(() => definition.handler(args, invocation),
        error => error.message.includes("tasks.remove")); assertions++;
    ok(count === 0 && tasks.size === 0 && listeners.size === 1);
    ok(!Object.hasOwn(options, "hooks"));
    taskRpc.remove = remove;
    await assert.rejects(() => definition.handler({ ...args, firstDispatchedModel: "caller-claimed" }, invocation)); assertions++;
    ok(count === 0);
    const alreadyAborted = new AbortController();
    alreadyAborted.abort();
    const neverStarted = JSON.parse((await definition.handler(args,
        { ...invocation, signal: alreadyAborted.signal })).textResultForLlm);
    ok(neverStarted.error?.code === "NATIVE_ABORTED" && count === 0 && tasks.size === 0);
    const first = JSON.parse((await definition.handler(args, invocation)).textResultForLlm);
    ok(first.status === "ok" && first.result.verdict === "PASS" && first.result.family === "anthropic");
    ok(first.cleanup.confirmed === false && first.recoveryOwner === "agent-1");
    ok(tasks.get("agent-1").status === "running");
    ok(!Object.hasOwn(options, "hooks"));
    const recovered = JSON.parse((await cancelDefinition.handler(args, invocation)).textResultForLlm);
    ok(recovered.cancelled === true);
    ok(!Object.hasOwn(options, "hooks"));
    ok(tasks.size === 0 && listeners.size === 1);
    const second = JSON.parse((await definition.handler({ ...args, reviewer: "code-review" }, { ...invocation, toolCallId: "call-two" })).textResultForLlm);
    ok(second.status === "ok" && second.result.family === "openai");
    const repeated = JSON.parse((await definition.handler(args, { ...invocation, toolCallId: "call-three" })).textResultForLlm);
    ok(repeated.error.code === "SEMANTIC_ALREADY_OBSERVED" && count === 2);
    const state = JSON.parse(await readFile(join(repo, ".architrave", "runs", "review", "run.json"), "utf8"));
    ok(state.artifacts.every(artifact => artifact.producer === "semantic-judge" && artifact.consumedByTask === "source"));
    ok(state.gateResults.filter(gate => gate.status === "PASS").length === 2);
    ok(state.acceptanceCriteria[0].status === "UNTESTED");
    const correction = spawnSync(python, ["-c", `
import sys,subprocess
from pathlib import Path
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore
r=Path(sys.argv[2]); (r/'README.md').write_text('New frozen candidate\\n')
for args in [('add','README.md'),('commit','-qm','new candidate')]:
 subprocess.run(['git',*args],cwd=r,check=True,capture_output=True)
RunStore(r).resume('review',accept_commit=True)
`, ROOT, repo], { encoding: "utf8" });
    assert.equal(correction.status, 0, correction.stderr);
    conflictCompletion = true; failCleanup = true;
    const exceptional = JSON.parse((await definition.handler(args,
        { ...invocation, toolCallId: "exceptional-cleanup" })).textResultForLlm);
    ok(exceptional.error.code === "NATIVE_SEMANTIC_FAILED" && exceptional.cleanup.confirmed === false);
    ok(exceptional.recoveryOwner === "agent-3");
    ok(!Object.hasOwn(options, "hooks"));
    const exceptionRecovery = JSON.parse((await cancelDefinition.handler(args, invocation)).textResultForLlm);
    ok(exceptionRecovery.cancelled === true && tasks.size === 0);
    conflictCompletion = false;
    const startReviewer = taskRpc.startAgent;
    taskRpc.startAgent = async input => {
        await startReviewer(input);
        throw new Error("fixture: reviewer admission reply was lost");
    };
    const lostReviewer = JSON.parse((await definition.handler(args,
        { ...invocation, toolCallId: "lost-reviewer-admission" })).textResultForLlm);
    ok(lostReviewer.status === "failed" && lostReviewer.cleanup.confirmed === true && tasks.size === 0);
    taskRpc.startAgent = startReviewer;
    await mkdir(join(repo, "public", ".architrave"));
    await writeFile(join(repo, "public", ".architrave", "advertised-source.md"), "Synthetic unsupported public source fixture");
    const advertise = spawnSync(python, ["-c", `
import sys,subprocess
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore
r=sys.argv[2]
for args in [('add','-f','public/.architrave/advertised-source.md'),('commit','-qm','unsupported tracked fixture')]:
 subprocess.run(['git',*args],cwd=r,check=True,capture_output=True)
RunStore(r).resume('review',accept_commit=True)
`, ROOT, repo], { encoding: "utf8" });
    assert.equal(advertise.status, 0, advertise.stderr);
    const unsupported = JSON.parse((await definition.handler(args,
        { ...invocation, toolCallId: "unsupported-inventory" })).textResultForLlm);
    assert.ok(unsupported.status === "failed" && unsupported.error?.message.includes("SEMANTIC_SOURCE_UNSUPPORTED"),
        JSON.stringify(unsupported)); assertions++;
    ok(count === 4);

    }
    if (admissionOnly) failCleanup = false;
    // REQ-97 bounded native dispatch. Fixture evidence only: the fake task RPC
    // simulates delayed, hung and lost host stages; this is not a live host.
    const dispatchRun = spawnSync(python, ["-c", `
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1])/'harness'))
from architrave_runtime import RunStore
s=RunStore(Path(sys.argv[2]))
s.create(run_id='dispatch',goal='Bounded dispatch',outcome='Bounded',criteria=[{'id':'FIX','description':'d','scope':'fixture','risk':'R0','verificationType':'deterministic','blocking':True}])
# #44: only packets that test a lease timeout keep the 3 s lease; the rest get a generous one so preparation
# under CPU load cannot expire them. t15 tests that cleanup cannot borrow a long lease.
timed={'t1','t2','t4','t5','t8'}
for t in ['t1','t2','t3','t4','t5','t6','t7','t8','t9','t10','t11','t12','t13','t14','t15','t16','t17','t18',
          'admission-abort','admission-one','admission-two','admission-spare']:
    s.add_task('dispatch',{'id':t,'objective':'Read README','acceptanceCriteria':['FIX'],'workerProfile':'native','risk':'R0','pushback':'KEEP:fixture','maxAttempts':2,'workPacket':{'budget':{'timeoutSeconds':120 if t=='t15' else 3 if t in timed else 30,'maxOutputBytes':800,'maxTurns':4}}})
`, ROOT, repo], { encoding: "utf8" });
    assert.equal(dispatchRun.status, 0, dispatchRun.stderr);
    const dispatchTool = options.tools.find(tool => tool.name === "architrave_native_dispatch");
    const batchTool = options.tools.find(tool => tool.name === "architrave_native_batch");
    const original = { ...taskRpc };
    const hang = () => new Promise(() => {});
    const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
    // Preparation has its own 30 s bound; the 3 s worker lease does not include
    // checkout creation or the separate 5 s cancellation/persistence window.
    const dispatchBound = 30000 + 3000 + 5000;
    const call = async (tool, args, label, limit = dispatchBound + 2000, signal) => {
        const started = Date.now();
        let timer;
        const reply = await Promise.race([tool.handler(args, { sessionId: "owner-one", toolCallId: label, signal }),
            new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(`TEST_TIMEOUT after ${limit}ms (${label})`)), limit); })])
            .finally(() => clearTimeout(timer));
        const value = JSON.parse(reply.textResultForLlm);
        return Array.isArray(value) ? { items: value, elapsed: Date.now() - started } : { ...value, elapsed: Date.now() - started };
    };
    const dispatch = async (task_id, label = task_id, extra = {}) => {
        return call(dispatchTool, { repo, run_id: "dispatch", task_id, ...extra }, label);
    };
    const retry = { retry_hypothesis: "Fixture: the previous host owner was reconciled, so a fresh start can complete." };
    const cancelPacket = async task_id => {
        return call(cancelDefinition, { repo, run_id: "dispatch", task_id }, `cancel-${task_id}`);
    };
    const blocked = value => value.status === "failed" && value.error?.code === "NATIVE_RECOVERY_PENDING";
    let agentNumber = 0;
    const running = async args => {
        const id = `dispatch-agent-${++agentNumber}`;
        tasks.set(id, { id, type: "agent", status: "running", prompt: args.prompt,
            name: args.name, description: args.description });
        return { agentId: id };
    };
    const completing = async args => {
        const { agentId: id } = await running(args);
        setTimeout(() => {
            const task = tasks.get(id);
            if (!task) return;
            task.status = "idle"; task.latestResponse = "Fixture result: README read.";
            emit({ type: "subagent.completed", id: `completion-${id}`, agentId: id, timestamp: new Date().toISOString(),
                data: { toolCallId: id, agentName: args.agentType, firstDispatchedModel: "gpt-fixture", modelSelectionSource: "fixture", cancelled: false } });
            emit({ type: "session.background_tasks_changed" });
        }, 30);
        return { agentId: id };
    };
    const failures = [];
    const admissionReceipts = [];
    const scenario = async (name, body) => {
        if (admissionOnly && !name.startsWith("admission:")) return;
        if (admissionOnly && admissionCase !== "all" && !name.includes(`#${admissionCase} `)) return;
        Object.assign(taskRpc, original);
        try { await body(); } catch (error) { failures.push(`${name}: ${error.stack || error.message}`); }
        finally { Object.assign(taskRpc, original); }
    };
    const within = value => value.elapsed < dispatchBound + 1000;
    // Holds a real Run lock from another process, as a concurrent writer would. The Run lock blocks every
    // read and write of the Run; the transaction lock (taken first by every Run transaction) blocks
    // preparation and persistence but not read-only capacity checks.
    const holdRunLock = (ms, lock = "run") => {
        const child = spawn(python, ["-c", `
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1])/'harness'))
from architrave_runtime import FileLock, RunStore
store = RunStore(Path(sys.argv[2]))
path = store.run_dir('dispatch') / '.run.lock' if sys.argv[4] == 'run' else store.runs_root / '.requirements.lock'
with FileLock(path):
    print('locked', flush=True)
    time.sleep(float(sys.argv[3]))
`, ROOT, repo, String(ms / 1000), lock], { stdio: ["ignore", "pipe", "inherit"] });
        const released = new Promise(resolve => child.once("exit", resolve));
        const locked = new Promise((resolve, reject) => {
            child.stdout.once("data", resolve);
            child.once("exit", code => reject(new Error(`lock holder exited ${code} before locking`)));
        });
        return { locked, released };
    };
    const taskState = task_id => JSON.parse(spawnSync(python, ["-c", `
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1])/'harness'))
from architrave_runtime import RunStore
state = RunStore(Path(sys.argv[2])).load('dispatch')
print(json.dumps({'status': next(t for t in state['tasks'] if t['id'] == sys.argv[3])['status'],
                  'running': [w['id'] for w in state['workers'] if w['taskId'] == sys.argv[3] and w['status'] == 'RUNNING']}))
`, ROOT, repo, task_id], { encoding: "utf8" }).stdout);

    const runState = async () => JSON.parse(await readFile(join(repo, ".architrave", "runs", "dispatch", "run.json"), "utf8"));
    const waitForAdmission = async (predicate, label) => {
        const until = Date.now() + 5000;
        while (!await predicate()) {
            assert.ok(Date.now() < until, `TEST_TIMEOUT: ${label}`);
            await sleep(10);
        }
    };
    await scenario("admission: #40 kickoff prompt carries the persisted token and retry replaces it", async () => {
        let firstArgs, secondArgs, firstOwner;
        taskRpc.startAgent = async args => {
            firstArgs = args;
            firstOwner = (await running(args)).agentId;
            throw new Error("Fixture: first host start reply was lost");
        };
        const first = await dispatch("t17", "prompt-token-first");
        const firstToken = firstArgs.description.replace("Architrave native attempt:", "");
        ok(/^native-[0-9a-f]{32}$/.test(firstToken));
        ok((await runState()).workers.some(worker => worker.id === firstToken && worker.taskId === "t17"),
            "kickoff token must be persisted before the host request");
        ok(first.error?.stage === "admission" && first.cleanup?.confirmed === false);
        const recovered = await cancelPacket("t17");
        ok(recovered.hostCancellationConfirmed && recovered.hostRemovalConfirmed &&
            recovered.recoveryOwner === firstOwner && !tasks.has(firstOwner), JSON.stringify(recovered));
        ok(firstArgs.prompt.includes(`Architrave native attempt:${firstToken}`),
            "actual kickoff prompt must carry the persisted native attempt token");
        ok(firstArgs.name.includes(firstToken));
        taskRpc.startAgent = async args => { secondArgs = args; return completing(args); };
        const second = await dispatch("t17", "prompt-token-retry", retry);
        const secondToken = secondArgs.description.replace("Architrave native attempt:", "");
        ok(second.status === "ok" && firstToken !== secondToken, JSON.stringify(second));
        ok((await runState()).workers.some(worker => worker.id === secondToken && worker.taskId === "t17"));
        ok(secondArgs.prompt.includes(`Architrave native attempt:${secondToken}`) &&
            !secondArgs.prompt.includes(firstToken), "retry prompt must carry only its current attempt token");
        ok(secondArgs.name.includes(secondToken) &&
            secondArgs.prompt.includes("Current Run: dispatch.") &&
            secondArgs.prompt.includes("Do not launch another agent CLI"));
        admissionReceipts.push({ issue: 40, firstToken, retryToken: secondToken,
            firstPrompt: firstArgs.prompt, retryPrompt: secondArgs.prompt,
            firstName: firstArgs.name, retryName: secondArgs.name,
            firstDescription: firstArgs.description, retryDescription: secondArgs.description,
            firstOwner, recoveredOwner: recovered.recoveryOwner,
            hostCancellationConfirmed: recovered.hostCancellationConfirmed,
            hostRemovalConfirmed: recovered.hostRemovalConfirmed,
            retryStatus: second.status, persistedBeforeHostRequest: true,
            oldTokenAbsentFromRetry: true, sameExistingTask: "t17" });
    });
    await scenario("admission: #42 real abort retains an unresolved admission through late cleanup", async () => {
        const controller = new AbortController();
        let releaseAdmission, enteredAdmission, startArgs, lateHost, starts = 0;
        const entered = new Promise(resolve => { enteredAdmission = resolve; });
        const cancellations = [], removals = [];
        taskRpc.startAgent = args => {
            starts++; startArgs = args; enteredAdmission();
            return new Promise(resolve => { releaseAdmission = resolve; });
        };
        taskRpc.cancel = async args => { cancellations.push(args.id); return original.cancel(args); };
        taskRpc.remove = async args => { removals.push(args.id); return original.remove(args); };
        const pending = call(dispatchTool, { repo, run_id: "dispatch", task_id: "admission-abort" },
            "abort-unresolved-admission", 20000, controller.signal);
        await Promise.race([entered, sleep(5000).then(() => { throw new Error("TEST_TIMEOUT: abort admission never entered"); })]);
        controller.abort();
        try {
        const first = await pending;
        ok(first.status === "failed" && first.error?.code === "NATIVE_ABORTED" &&
            first.error.stage === "admission" && first.cleanup?.confirmed === false, JSON.stringify(first));
        ok(first.hostCancellationConfirmed === false && first.hostRemovalConfirmed === false && !first.hostTaskId);
        const attemptId = startArgs.description.replace("Architrave native attempt:", "");
        const retained = (await runState()).workers.find(worker => worker.id === attemptId);
        ok(retained?.status === "RUNNING" && retained.nativeBinding.hostTaskId === null);
        ok(blocked(await dispatch("admission-abort", "abort-no-duplicate")) && starts === 1);
        const early = await cancelPacket("admission-abort");
        ok(blocked(early) && early.cleanup?.confirmed === false && !early.hostCancellationConfirmed &&
            !early.hostRemovalConfirmed && starts === 1, JSON.stringify(early));
        ok(listeners.size === 1 && getEventListeners(controller.signal, "abort").length === 0 &&
            cancellations.length === 0 && removals.length === 0);
        const { agentId } = await running(startArgs);
        lateHost = agentId;
        releaseAdmission({ agentId });
        await waitForAdmission(() => cancellations.length === 1, "late abort cancellation");
        const cleaned = await cancelPacket("admission-abort");
        ok(cleaned.status === "ok" && cleaned.hostTaskId === agentId &&
            cleaned.hostCancellationConfirmed === true && cleaned.hostRemovalConfirmed === true &&
            cleaned.cleanup?.confirmed === true, JSON.stringify(cleaned));
        const finished = (await runState()).workers.find(worker => worker.id === attemptId);
        ok(finished.status === "FAILED" && finished.nativeBinding.hostTaskId === agentId);
        ok(cancellations.length === 1 && removals.length === 1 &&
            cancellations[0] === agentId && removals[0] === agentId);
        ok(!tasks.has(agentId) && starts === 1 && listeners.size === 1);
        admissionReceipts.push({ issue: 42, signalAborted: controller.signal.aborted,
            firstCode: first.error.code, firstStage: first.error.stage,
            unknownAdmissionCleanupConfirmed: first.cleanup.confirmed,
            retainedAttemptId: attemptId, lateHostTaskId: agentId,
            lateCleanupConfirmed: cleaned.cleanup.confirmed,
            hostCancellationConfirmed: cleaned.hostCancellationConfirmed,
            hostRemovalConfirmed: cleaned.hostRemovalConfirmed,
            abortListenersAfterReturn: getEventListeners(controller.signal, "abort").length,
            sessionObserversAfterCleanup: listeners.size,
            starts, duplicateStarts: 0, cancellations: cancellations.length, removals: removals.length });
        } finally {
            controller.abort();
            if (releaseAdmission && startArgs && !lateHost) {
                const { agentId } = await running(startArgs);
                lateHost = agentId;
                releaseAdmission({ agentId });
            }
            await Promise.allSettled([pending]);
            await waitForAdmission(() => cancellations.length > 0, "abort fixture cleanup");
            await cancelPacket("admission-abort");
        }
    });
    await scenario("admission: #43 several unknown admissions reserve capacity through late return and reconciliation", async () => {
        const configPath = join(repo, "architrave.config.json");
        const configBytes = await readFile(configPath);
        const config = JSON.parse(configBytes);
        config.workers.maxParallel = 2;
        await writeFile(configPath, JSON.stringify(config));
        const admissions = [], releases = [], cancellations = [], removals = [];
        let maxRunning = 0;
        taskRpc.startAgent = args => new Promise(resolve => { admissions.push({ args, resolve }); });
        taskRpc.cancel = args => new Promise(resolve => {
            cancellations.push(args.id);
            releases.push(async () => { resolve(await original.cancel(args)); });
        });
        taskRpc.remove = async args => { removals.push(args.id); return original.remove(args); };
        const controllers = [new AbortController(), new AbortController()];
        const ids = ["admission-one", "admission-two"];
        const pending = [], returned = [];
        try {
            for (const [i, task_id] of ids.entries()) {
                let completion;
                const observed = call(dispatchTool, { repo, run_id: "dispatch", task_id },
                    `unknown-${task_id}`, 20000, controllers[i].signal).then(
                    value => { completion = { value }; return completion; },
                    error => { completion = { error }; return completion; });
                pending.push(observed);
                await waitForAdmission(() => admissions.length === i + 1 || completion, "unknown admission");
                if (completion?.error) throw completion.error;
                controllers[i].abort();
                const outcome = await observed;
                if (outcome.error) throw outcome.error;
                returned.push(outcome.value);
            }
            ok(returned.every(value => value.error?.code === "NATIVE_ABORTED" &&
                value.error.stage === "admission" && value.cleanup?.confirmed === false &&
                !value.hostTaskId && !value.hostCancellationConfirmed && !value.hostRemovalConfirmed),
                JSON.stringify(returned));
            const attempts = admissions.map(row => row.args.description.replace("Architrave native attempt:", ""));
            ok(new Set(attempts).size === 2);
            const before = await runState();
            ok(attempts.every(id => before.workers.some(worker => worker.id === id &&
                worker.status === "RUNNING" && worker.nativeBinding.hostTaskId === null)));
            let capacityRefusals = 0;
            const assertCapacity = async label => {
                await assert.rejects(() => dispatch("admission-spare", label),
                    error => error.message.includes("CHILD_LIMIT") && error.stage === "preflight");
                assertions++; capacityRefusals++;
                ok(admissions.length === 2);
            };
            await assertCapacity("unknown-capacity-after-return");
            for (const row of admissions) {
                row.host = (await running(row.args)).agentId;
                row.resolve({ agentId: row.host });
                maxRunning = Math.max(maxRunning, [...tasks.values()].filter(task => task.status === "running").length);
            }
            await waitForAdmission(() => cancellations.length === 2, "both late owners entered cleanup");
            await assertCapacity("known-capacity-before-reconciliation");
            const state = await runState();
            ok(admissions.every((row, i) => state.workers.some(worker => worker.id === attempts[i] &&
                worker.status === "RUNNING" && worker.nativeBinding.hostTaskId === row.host)));
            ok(removals.length === 0 && maxRunning === 2);
            const firstHost = admissions[0].host;
            const firstCancel = cancellations.indexOf(firstHost);
            await releases[firstCancel]();
            releases[firstCancel] = undefined;
            const firstCleaned = await cancelPacket(ids[0]);
            ok(firstCleaned.status === "ok" && firstCleaned.cleanup?.confirmed === true &&
                firstCleaned.hostCancellationConfirmed && firstCleaned.hostRemovalConfirmed);
            ok(removals.length === 1 && !tasks.has(firstHost) && tasks.has(admissions[1].host));
            let spareStarts = 0;
            taskRpc.startAgent = async args => {
                spareStarts++;
                const value = await completing(args);
                maxRunning = Math.max(maxRunning, [...tasks.values()].filter(task => task.status === "running").length);
                return value;
            };
            // The spare owns the genuinely freed slot; its ordinary cleanup is not held by the second owner.
            taskRpc.cancel = async args => { cancellations.push(args.id); return original.cancel(args); };
            const spare = await dispatch("admission-spare", "capacity-after-one-reconciled");
            ok(spare.status === "ok" && spare.result?.status === "candidate" && spareStarts === 1,
                JSON.stringify(spare));
            const secondHost = admissions[1].host;
            const secondCancel = cancellations.indexOf(secondHost);
            await releases[secondCancel]();
            releases[secondCancel] = undefined;
            const secondCleaned = await cancelPacket(ids[1]);
            ok(secondCleaned.status === "ok" && secondCleaned.cleanup?.confirmed === true &&
                secondCleaned.hostCancellationConfirmed && secondCleaned.hostRemovalConfirmed);
            ok(maxRunning === 2 && admissions.length === 2 && tasks.size === 0 && listeners.size === 1);
            ok(admissions.every(row => cancellations.filter(id => id === row.host).length === 1 &&
                removals.filter(id => id === row.host).length === 1));
            admissionReceipts.push({ issue: 43, capacity: 2, unresolvedAdmissions: attempts.length,
                retainedAttemptIds: attempts, lateHostTaskIds: admissions.map(row => row.host),
                capacityRefusals, refusedBeforeLateReturn: true, refusedBeforeReconciliation: true,
                spareStartsAfterOneReconciled: spareStarts, maxRunning, duplicateStarts: 0,
                lateOwnerCancellationCalls: admissions.map(row => cancellations.filter(id => id === row.host).length),
                lateOwnerRemovalCalls: admissions.map(row => removals.filter(id => id === row.host).length),
                bothLateOwnersReconciled: true, remainingHostTasks: tasks.size });
        } finally {
            controllers.forEach(controller => controller.abort());
            for (const row of admissions) if (!row.host) {
                row.host = (await running(row.args)).agentId;
                row.resolve({ agentId: row.host });
            }
            taskRpc.cancel = original.cancel;
            for (const release of releases) if (release) await release();
            await Promise.allSettled(pending);
            for (const id of ids) await cancelPacket(id);
            await writeFile(configPath, configBytes);
        }
    });

    await scenario("fixture: hung startAgent is bounded at admission and retains recovery", async () => {
        let releaseStart;
        let attemptMarker;
        taskRpc.startAgent = args => {
            attemptMarker = args.description;
            return new Promise(resolve => { releaseStart = resolve; });
        };
        const first = await dispatch("t1");
        ok(first.status === "failed" && first.error?.stage === "admission" && within(first));
        ok(first.hostCancellationConfirmed === false);
        ok(blocked(await dispatch("t1", "t1-retry")));
        await assert.rejects(() => dispatchTool.handler(
            { repo, run_id: "dispatch", task_id: "t1" },
            { sessionId: "another-owner", toolCallId: "wrong-owner" }), /owner mismatch/); assertions++;
        await assert.rejects(() => dispatchTool.handler(
            { repo: join(root, "missing-repository"), run_id: "dispatch", task_id: "t1" },
            { sessionId: "owner-one", toolCallId: "wrong-repository" }), /ENOENT/); assertions++;
        const configPath = join(repo, "architrave.config.json");
        const config = JSON.parse(await readFile(configPath, "utf8"));
        config.workers.maxParallel = 1;
        await writeFile(configPath, JSON.stringify(config));
        let capacityError;
        try { await dispatch("t1-capacity-probe"); } catch (error) { capacityError = error; }
        ok(capacityError?.message.includes("CHILD_LIMIT") && capacityError.stage === "preflight");
        // #47: a batch packet reports the same code and stage a single dispatch throws.
        const capacityBatch = await call(batchTool, { repo, run_id: "dispatch",
            task_ids: ["t1-capacity-probe", "t1-capacity-probe-2"] }, "t1-capacity-batch");
        const batchLabels = capacityBatch.items.length === 2 && capacityBatch.items.every(item =>
            item.status === "failed" && item.error?.code === "CHILD_LIMIT" && item.error?.stage === "preflight");
        tasks.set("late-t1", { id: "late-t1", type: "agent", status: "running", description: attemptMarker });
        releaseStart({ agentId: "late-t1" });
        taskRpc.startAgent = completing;
        let retried;
        for (let attempt = 0; attempt < 100; attempt++) {
            retried = await dispatch("t1", "t1-after-late-cleanup", retry);
            if (!blocked(retried)) break;
            await sleep(20);
        }
        ok(retried && !blocked(retried) && retried.hostTaskId, JSON.stringify(retried));
        ok(!tasks.has("late-t1"));
        config.workers.maxParallel = 20;
        await writeFile(configPath, JSON.stringify(config));
        ok(batchLabels, JSON.stringify(capacityBatch)); // Asserted after restoring capacity for later scenarios.
    });
    await scenario("fixture: late admission after an empty listing is retained and cleaned", async () => {
        let lateAdmitted;
        let attemptMarker;
        let cancelCalls = 0;
        let removeCalls = 0;
        let releaseCancel;
        let admissionStarted;
        const late = new Promise(resolve => { lateAdmitted = resolve; });
        const cancelGate = new Promise(resolve => { releaseCancel = resolve; });
        taskRpc.startAgent = args => {
            admissionStarted = Date.now();
            return new Promise(resolve => setTimeout(() => {
            attemptMarker = args.description;
            tasks.set("late-1", { id: "late-1", type: "agent", status: "running",
                prompt: args.prompt, description: args.description });
            resolve({ agentId: "late-1" });
            lateAdmitted();
            }, 9000));
        };
        const first = await dispatch("t2");
        ok(first.status === "failed" && first.error?.stage === "admission" &&
            Date.now() - admissionStarted < 8900, JSON.stringify(first));
        ok(!tasks.has("late-1") && first.hostCancellationConfirmed === false);
        ok(blocked(await dispatch("t2", "t2-retry")));
        // #44: a reconcile whose listing is still empty must not treat the pending start as absent.
        const early = await cancelPacket("t2");
        ok(blocked(early) && early.error?.stage === "cleanup" && early.cleanup?.confirmed === false &&
            early.hostCancellationConfirmed === false && !tasks.has("late-1") &&
            Date.now() - admissionStarted < 9000, JSON.stringify(early));
        taskRpc.cancel = async ({ id }) => {
            cancelCalls++;
            if (cancelCalls === 1) await cancelGate;
            if (tasks.has(id)) tasks.get(id).status = "cancelled";
            return { cancelled: true };
        };
        taskRpc.remove = async ({ id }) => {
            removeCalls++;
            tasks.delete(id);
            return { removed: true };
        };
        await Promise.race([late, sleep(15000).then(() => { throw new Error("TEST_TIMEOUT: late admission never fired"); })]);
        for (let attempt = 0; attempt < 100 && cancelCalls === 0; attempt++) await sleep(10);
        const lateCleanupStarted = Boolean(attemptMarker && cancelCalls === 1);
        const reconciliation = cancelPacket("t2");
        await sleep(50);
        const serialized = cancelCalls === 1 && removeCalls === 0;
        releaseCancel();
        const released = await reconciliation;
        ok(lateCleanupStarted && serialized);
        ok(released.status === "ok" && released.hostCancellationConfirmed && released.hostRemovalConfirmed);
        ok(cancelCalls === 1 && removeCalls === 1);
        ok(!tasks.has("late-1"));
        taskRpc.cancel = original.cancel;
        taskRpc.remove = original.remove;
        taskRpc.startAgent = completing;
        const retried = await dispatch("t2", "t2-after-late-cleanup", retry);
        ok(retried.hostTaskId && within(retried));
    });
    await scenario("fixture: overlapping dispatch and recovery retain exactly one lost-start owner", async () => {
        let starts = 0;
        let orphan;
        taskRpc.startAgent = async args => {
            starts++; ({ agentId: orphan } = await running(args)); throw new Error("fixture lost startAgent reply");
        };
        let listCalls = 0;
        let releaseLists;
        let bothListed;
        const listsGate = new Promise(resolve => { releaseLists = resolve; });
        const listed = new Promise(resolve => { bothListed = resolve; });
        taskRpc.list = async () => {
            if (++listCalls <= 2) {
                if (listCalls === 2) bothListed();
                await listsGate;
            }
            return original.list();
        };
        const calls = [dispatch("t3", "t3-first"), dispatch("t3", "t3-overlap")];
        await Promise.race([listed, sleep(2000).then(() => { throw new Error("TEST_TIMEOUT: overlapping listings never entered"); })]);
        releaseLists();
        const outcomes = await Promise.all(calls);
        taskRpc.list = original.list;
        const first = outcomes.find(value => value.error?.stage === "admission");
        ok(outcomes.filter(value => ["NATIVE_DISPATCH_ACTIVE", "NATIVE_RECOVERY_PENDING"].includes(value.error?.code)).length === 1,
            "overlapping dispatch must retain one owner instead of replacing its reservation");
        ok(first.status === "failed" && first.error?.stage === "admission" && first.hostCancellationConfirmed === false);
        ok(blocked(await dispatch("t3", "t3-retry")) && starts === 1 && tasks.has(orphan));
        const configPath = join(repo, "architrave.config.json");
        const config = JSON.parse(await readFile(configPath, "utf8"));
        config.workers.maxParallel = 1;
        await writeFile(configPath, JSON.stringify(config));
        taskRpc.list = async () => ({ tasks: [] });
        let capacityError;
        try { await dispatch("t3-capacity-probe"); } catch (error) { capacityError = error; }
        taskRpc.list = original.list;
        config.workers.maxParallel = 20;
        await writeFile(configPath, JSON.stringify(config));
        ok(capacityError?.message.includes("CHILD_LIMIT") && starts === 1);
        let cancelCalls = 0;
        let removeCalls = 0;
        let enteredCancel;
        let releaseCancel;
        const cancelEntered = new Promise(resolve => { enteredCancel = resolve; });
        const cancelGate = new Promise(resolve => { releaseCancel = resolve; });
        taskRpc.cancel = async args => {
            cancelCalls++;
            enteredCancel();
            await cancelGate;
            return original.cancel(args);
        };
        taskRpc.remove = async args => {
            removeCalls++;
            return original.remove(args);
        };
        const firstRecovery = cancelPacket("t3");
        await Promise.race([cancelEntered, sleep(2000).then(() => { throw new Error("TEST_TIMEOUT: recovery never reached cancel"); })]);
        const secondRecovery = cancelPacket("t3");
        releaseCancel();
        const [released, joined] = await Promise.all([firstRecovery, secondRecovery]);
        taskRpc.cancel = original.cancel;
        taskRpc.remove = original.remove;
        assert.equal(cancelCalls, 1, "concurrent reconciliations must share one cancellation"); assertions++;
        assert.equal(removeCalls, 1, "concurrent reconciliations must share one removal"); assertions++;
        ok(released.status === "ok" && released.ownerListing === "adopted" && released.recoveryOwner === orphan);
        ok(joined.status === "ok" && joined.ownerListing === "adopted" && joined.recoveryOwner === orphan);
        ok(joined.hostCancellationConfirmed && joined.hostRemovalConfirmed && joined.candidate);
        ok(released.hostCancellationConfirmed === true && released.cleanup?.confirmed === true && !tasks.has(orphan));
        taskRpc.startAgent = completing;
        const again = await dispatch("t3", "t3-again", retry);
        ok(!blocked(again) && again.hostTaskId && within(again), JSON.stringify(again));
    });
    await scenario("fixture: identical historical prompt is not adopted over attempt identity", async () => {
        let currentAttempt;
        const historical = { id: "historical-identical", type: "agent", status: "running",
            prompt: "same prompt", description: "older attempt" };
        tasks.set(historical.id, historical);
        taskRpc.startAgent = async args => {
            historical.status = "completed";
            historical.description = args.description;
            currentAttempt = "current-identical";
            tasks.set(currentAttempt, { id: currentAttempt, type: "agent", status: "running",
                prompt: args.prompt, description: args.description });
            throw new Error("fixture lost startAgent reply");
        };
        const first = await dispatch("t12");
        ok(first.error?.stage === "admission" && blocked(await dispatch("t12", "t12-retry")));
        const released = await cancelPacket("t12");
        ok(released.status === "ok" && released.recoveryOwner === currentAttempt);
        ok(released.hostCancellationConfirmed && released.hostRemovalConfirmed);
        ok(tasks.has("historical-identical") && !tasks.has(currentAttempt));
    });
    await scenario("fixture: empty reconcile listing does not prove a rejected start absent", async () => {
        let attemptMarker;
        taskRpc.startAgent = async args => { attemptMarker = args.description; throw new Error("fixture host rejected start"); };
        const first = await dispatch("t10");
        ok(first.status === "failed" && first.error?.stage === "admission" && first.cleanup?.confirmed === false);
        ok(blocked(await dispatch("t10", "t10-retry")));
        const released = await cancelPacket("t10");
        ok(blocked(released) && released.cleanup?.confirmed === false);
        ok(released.hostCancellationConfirmed === false && blocked(await dispatch("t10", "t10-again", retry)));
        tasks.set("late-t10", { id: "late-t10", type: "agent", status: "running", description: attemptMarker });
        const adopted = await cancelPacket("t10");
        ok(adopted.status === "ok" && adopted.recoveryOwner === "late-t10");
        ok(adopted.hostCancellationConfirmed && adopted.hostRemovalConfirmed);
    });
    await scenario("fixture: already aborted invocation never starts", async () => {
        let starts = 0;
        const controller = new AbortController();
        controller.abort();
        taskRpc.startAgent = async args => { starts++; return completing(args); };
        const stopped = await call(dispatchTool, { repo, run_id: "dispatch", task_id: "t13" },
            "aborted-before", 8000, controller.signal);
        ok(stopped.status === "failed" && stopped.error?.code === "NATIVE_ABORTED" &&
            stopped.error?.stage === "preflight" && starts === 0, JSON.stringify(stopped));
    });
    await scenario("fixture: abort during observation confirms cancel and remove separately", async () => {
        const controller = new AbortController();
        let owner;
        taskRpc.startAgent = async args => {
            ({ agentId: owner } = await running(args));
            setTimeout(() => controller.abort(), 150);
            return { agentId: owner };
        };
        const stopped = await call(dispatchTool, { repo, run_id: "dispatch", task_id: "t13" },
            "aborted-during", 20000, controller.signal);
        ok(stopped.status === "failed" && stopped.error?.code === "NATIVE_ABORTED" &&
            stopped.error?.stage === "observation", JSON.stringify(stopped));
        ok(stopped.hostCancellationConfirmed === true && stopped.hostRemovalConfirmed === true);
        ok(owner && !tasks.has(owner));
    });
    await scenario("fixture: hung reconcile listing stays unconfirmed and blocked", async () => {
        taskRpc.startAgent = async args => { await running(args); throw new Error("fixture lost startAgent reply"); };
        const first = await dispatch("t11");
        ok(first.status === "failed" && first.error?.stage === "admission");
        taskRpc.list = hang;
        const stuck = await cancelPacket("t11");
        ok(blocked(stuck) && stuck.error?.stage === "cleanup" && stuck.cleanup?.confirmed === false && within(stuck));
        ok(stuck.hostCancellationConfirmed === false && /listing/.test(stuck.error?.message));
        ok(blocked(await dispatch("t11", "t11-retry")));
        taskRpc.list = original.list;
        const released = await cancelPacket("t11"); // Leave no fixture orphan behind.
        ok(released.status === "ok" && released.cleanup?.confirmed === true);
    });
    await scenario("fixture: a failure with confirmed cancel and remove releases the identity", async () => {
        taskRpc.startAgent = async () => ({ agentId: "ghost-t14" }); // Admitted id the host then cannot list.
        const first = await dispatch("t14");
        ok(first.status === "failed" && first.error?.code === "NATIVE_HOST_FAILED" && first.error?.stage === "observation");
        ok(first.hostCancellationConfirmed === true && first.cleanup?.confirmed === true && within(first));
        taskRpc.startAgent = completing;
        const again = await dispatch("t14", "t14-again", retry);
        ok(!blocked(again) && again.hostTaskId && within(again), JSON.stringify(again));
    });
    await scenario("fixture: hung preflight listing returns a preflight failure without retained identity", async () => {
        taskRpc.list = hang;
        const first = await call(dispatchTool, { repo, run_id: "dispatch", task_id: "t13" }, "t13", 40000);
        ok(first.status === "failed" && first.error?.code === "NATIVE_HOST_FAILED" && first.error?.stage === "preflight");
        ok(first.hostCancellationConfirmed === false && first.elapsed < 35000);
        taskRpc.list = original.list;
        taskRpc.startAgent = completing;
        const again = await dispatch("t13", "t13-again", retry);
        ok(!blocked(again) && again.hostTaskId && within(again));
    });
    await scenario("fixture: hung cancel after observation timeout is unconfirmed", async () => {
        taskRpc.startAgent = running;
        taskRpc.cancel = hang;
        const first = await dispatch("t4");
        ok(first.status === "failed" && first.error?.stage === "cleanup" && within(first), JSON.stringify(first));
        ok(first.hostCancellationConfirmed === false && first.recoveryOwner?.startsWith("dispatch-agent-"));
        ok(blocked(await dispatch("t4", "t4-retry")));
        taskRpc.cancel = original.cancel;
        const released = await cancelPacket("t4");
        ok(released.status === "ok" && released.hostCancellationConfirmed === true && released.cleanup?.confirmed === true);
    });
    await scenario("fixture: unconfirmed cancel is never reported as cancelled", async () => {
        taskRpc.startAgent = running;
        taskRpc.cancel = async () => ({ cancelled: false });
        const first = await dispatch("t5");
        ok(first.status === "failed" && first.error?.stage === "cleanup" &&
            first.hostCancellationConfirmed === false && within(first), JSON.stringify(first));
        ok(first.recoveryOwner?.startsWith("dispatch-agent-"));
        ok(blocked(await dispatch("t5", "t5-retry")));
        taskRpc.cancel = original.cancel;
        const released = await cancelPacket("t5");
        ok(released.status === "ok" && released.hostCancellationConfirmed === true && released.cleanup?.confirmed === true);
    });
    await scenario("fixture: hung remove defers persistence and preserves the observed result", async () => {
        taskRpc.startAgent = completing;
        taskRpc.remove = hang;
        const first = await dispatch("t6");
        ok(first.status === "failed" && first.error?.stage === "cleanup" && within(first), JSON.stringify(first));
        ok(!first.candidate && first.cleanup?.confirmed === false && first.recoveryOwner === first.hostTaskId);
        ok(first.hostCancellationConfirmed === true && first.hostRemovalConfirmed === false && tasks.has(first.hostTaskId));
        ok(blocked(await dispatch("t6", "t6-retry")));
        taskRpc.remove = original.remove;
        const adopted = await cancelPacket("t6");
        // The observed idle result survives the hung removal; with a lease that outlives the fixture, adoption
        // no longer depends on whether preparation under load expired it first (#44).
        ok(adopted.adopted === true && adopted.candidate?.result?.status === "candidate" &&
            adopted.candidate.result.observedHostStatus === "idle" && !tasks.has(first.hostTaskId),
            JSON.stringify(adopted));
        ok(adopted.candidate.result.summary === "Fixture result: README read." &&
            adopted.hostCancellationConfirmed === true && adopted.hostRemovalConfirmed === true);
    });
    await scenario("fixture: a hung Run persistence retains ownership and adopts the late receipt", async () => {
        // #44: a real persistence hang; another process holds the Run lock past the persistence budget.
        let starts = 0, cancels = 0, removals = 0, lock;
        taskRpc.startAgent = async args => { starts++; return completing(args); };
        taskRpc.cancel = async args => { cancels++; return original.cancel(args); };
        taskRpc.remove = async args => {
            removals++;
            lock = holdRunLock(8000);
            await lock.locked;
            return original.remove(args);
        };
        const first = await dispatch("t7");
        ok(first.status === "failed" && first.error?.stage === "persistence" && !first.candidate && within(first),
            JSON.stringify(first));
        ok(first.hostCancellationConfirmed === true && first.hostRemovalConfirmed === true &&
            first.cleanup?.confirmed === false && /persistence is unresolved/.test(first.cleanup?.errors?.join(" ")));
        ok(blocked(await dispatch("t7", "t7-retry")) && starts === 1 && cancels === 1 && removals === 1);
        await lock.released;
        const adopted = await cancelPacket("t7");
        ok(adopted.status === "ok" && adopted.adopted === true && adopted.candidate?.result?.status === "candidate" &&
            adopted.candidate.result.summary === "Fixture result: README read." &&
            adopted.cleanup?.confirmed === true && starts === 1 && cancels === 1 && removals === 1,
            JSON.stringify(adopted));
    });
    await scenario("fixture: host removal cannot consume the Run persistence budget", async () => {
        // #47: removal takes 4 s and a concurrent writer holds the Run lock for 3 s after it; with one shared
        // 5 s recovery window persistence would time out, with separate budgets the receipt persists.
        let lock;
        taskRpc.startAgent = completing;
        taskRpc.remove = async args => {
            lock = holdRunLock(7000);
            await lock.locked;
            await sleep(4000);
            return original.remove(args);
        };
        // #44: #40 already consumed both t17 attempts; this budget scenario needs its own fresh packet.
        const value = await dispatch("t18");
        await lock?.released;
        ok(value.status === "ok" && value.result?.status === "candidate" && value.hostRemovalConfirmed === true && within(value) &&
            value.elapsed >= 6500, JSON.stringify(value));
    });
    await scenario("fixture: preflight has one fixed bound across a slow listing and a slow prepared reply", async () => {
        // #41: the listing uses 20 s of the 30 s preflight bound, capacity reads the Run normally and a
        // concurrent transaction delays the prepared reply; the dispatch must fail at preflight within the
        // one bound, not 20 s plus a fresh 30 s (after which this prepared reply would have succeeded).
        // Assign the real worktree before blocking the transaction: otherwise the close deadline can
        // interrupt assignment after Git creates the directory, which tests partial creation instead.
        const workspace = spawnSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from workspaces import WorkspaceManager
WorkspaceManager(sys.argv[2]).create('dispatch','t16')
`, ROOT, repo], { encoding: "utf8" });
        assert.equal(workspace.status, 0, workspace.stderr);
        const lock = holdRunLock(33000, "transaction");
        await lock.locked;
        let delayed = false, starts = 0;
        taskRpc.list = async () => {
            if (!delayed) { delayed = true; await sleep(20000); }
            return original.list();
        };
        taskRpc.startAgent = async args => { starts++; return completing(args); };
        const first = await dispatch("t16");
        // The 30 s preflight bound fires first; the result then waits at most the 5 s bridge close for the
        // prepared child, still blocked until 33 s. A fresh 30 s window would instead have admitted at 33 s.
        ok(first.status === "failed" && first.error?.stage === "preflight" && starts === 0 &&
            /NATIVE_STAGE_TIMEOUT: preflight/.test(first.error?.message) &&
            first.elapsed >= 20000 && first.elapsed < 30000 + 5000, JSON.stringify(first));
        await lock.released;
        taskRpc.list = original.list;
        let state;
        for (let attempt = 0; attempt < 50; attempt++) {
            state = taskState("t16");
            if (state.status === "READY" && !state.running.length) break;
            await sleep(100);
        }
        ok(state.status === "READY" && state.running.length === 0, JSON.stringify(state));
        // The blocked preparation may have admitted and rolled back after its lock released (a counted attempt
        // that never reached the host), so the next start names a retry reason.
        const again = await dispatch("t16", "t16-again", retry);
        ok(again.status === "ok" && again.result?.status === "candidate" && again.hostTaskId && starts === 1, JSON.stringify(again));
    });
    await scenario("fixture: one hung batch packet does not hold the other past the deadline", async () => {
        let releaseHung;
        let attemptMarker;
        taskRpc.startAgent = args => args.name.includes("t8") ?
            (attemptMarker = args.description, new Promise(resolve => { releaseHung = resolve; })) : completing(args);
        const batch = await call(batchTool, { repo, run_id: "dispatch", task_ids: ["t8", "t9"] }, "batch");
        ok(within(batch) && batch.items.length === 2, JSON.stringify(batch));
        ok(batch.items[0].status === "failed" && batch.items[0].error?.stage === "admission", JSON.stringify(batch));
        ok(batch.items[1].hostTaskId && batch.items[1].error?.stage !== "admission", JSON.stringify(batch));
        tasks.set("late-t8", { id: "late-t8", type: "agent", status: "running", description: attemptMarker });
        releaseHung({ agentId: "late-t8" });
        taskRpc.startAgent = completing;
        let retried;
        for (let attempt = 0; attempt < 100; attempt++) {
            retried = await dispatch("t8", "t8-after-late-cleanup", retry);
            if (!blocked(retried)) break;
            await sleep(20);
        }
        ok(retried && !blocked(retried) && retried.hostTaskId, JSON.stringify(retried));
        ok(!tasks.has("late-t8"));
    });
    await scenario("fixture: hung cleanup cannot borrow an unused long execution budget", async () => {
        let cleanupStarted;
        taskRpc.startAgent = completing;
        taskRpc.cancel = () => { cleanupStarted = Date.now(); return hang(); };
        const first = await dispatch("t15");
        ok(first.status === "failed" && first.error?.stage === "cleanup" &&
            cleanupStarted && Date.now() - cleanupStarted < 6500, JSON.stringify(first));
        ok(first.cleanup?.confirmed === false && first.hostCancellationConfirmed === false);
        taskRpc.cancel = original.cancel;
        const adopted = await cancelPacket("t15");
        ok(adopted.adopted === true && adopted.candidate?.result?.status === "candidate" &&
            adopted.candidate.result.observedHostStatus === "idle" &&
            adopted.cleanup?.confirmed === true && !tasks.has(first.hostTaskId), JSON.stringify(adopted));
    });
    for (const mode of ["abort", "deferred-abort", "timeout"]) {
        const deferred = mode === "deferred-abort";
        await scenario(`fixture: retained owner ${mode} persists cancellation without removal`, async () => {
            const run = `retained-${mode}`;
            const owner = `retained-owner-${mode}`;
            const seed = spawnSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore
s=RunStore(sys.argv[2]);run=sys.argv[3];owner=sys.argv[4]
s.create(run_id=run,goal='Retained owner abort',outcome='Confirmed cancellation without removal',
 criteria=[{'id':'FIX','description':'d','scope':'fixture','risk':'R0','verificationType':'deterministic','blocking':True}])
s.add_task(run,{'id':'retained','objective':'Read README','acceptanceCriteria':['FIX'],'workerProfile':'native',
 'risk':'R0','pushback':'KEEP:fixture','maxAttempts':3,
 'workPacket':{'budget':{'timeoutSeconds':3,'maxOutputBytes':800,'maxTurns':4}}})
ticket=s.begin_native_worker(run,'retained',host_owner='owner-one')
s.bind_native_owner(ticket,owner)
s.accept_native_candidate(ticket,host_task_id=owner,host_status='cancelled',text='Previous retained turn cancelled')
`, ROOT, repo, run, owner], { encoding: "utf8" });
            assert.equal(seed.status, 0, seed.stderr);
            tasks.set(owner, { id: owner, type: "agent", status: "idle", prompt: "Previous retained turn" });
            const controller = new AbortController();
            let starts = 0, cancels = 0, removals = 0;
            taskRpc.startAgent = async args => { starts++; return completing(args); };
            taskRpc.sendMessage = async ({ id, message }) => {
                ok(id === owner);
                tasks.get(id).status = "running";
                tasks.get(id).prompt = message;
                return { sent: true };
            };
            taskRpc.list = async () => {
                const listing = await original.list();
                if (mode !== "timeout" && listing.tasks.some(task => task.id === owner && task.status === "running"))
                    queueMicrotask(() => controller.abort());
                return listing;
            };
            taskRpc.cancel = async args => {
                cancels++;
                return deferred ? { cancelled: false } : original.cancel(args);
            };
            taskRpc.remove = async args => { removals++; return original.remove(args); };
            const packet = { repo, run_id: run, task_id: "retained", owner_handle: owner, ...retry };
            const stopped = await call(dispatchTool, packet, run, dispatchBound + 2000, controller.signal);
            if (mode === "timeout") {
                ok(stopped.status === "failed" && stopped.timedOut === true && within(stopped), JSON.stringify(stopped));
                ok(stopped.result?.hostObservation.budgetStop === "time");
            } else {
                ok(stopped.error?.code === "NATIVE_ABORTED" && stopped.error?.stage === "observation" && within(stopped));
            }
            ok(stopped.hostCancellationConfirmed === !deferred && stopped.hostRemovalConfirmed === false);
            ok(tasks.has(owner) && removals === 0 && starts === 0);
            let receipt = mode === "timeout" ? stopped : stopped.candidate;
            if (deferred) {
                ok(stopped.cleanup?.confirmed === false && !receipt && tasks.get(owner).status === "running");
                ok(blocked(await call(dispatchTool, packet, `${run}-blocked`)));
                taskRpc.cancel = async args => { cancels++; return original.cancel(args); };
                const recovered = await call(cancelDefinition, { repo, run_id: run, task_id: "retained" }, `${run}-recover`);
                ok(recovered.status === "ok" && recovered.cleanup?.confirmed === true &&
                    recovered.hostCancellationConfirmed === true && recovered.hostRemovalConfirmed === false,
                    JSON.stringify(recovered));
                receipt = recovered.candidate;
            } else if (mode !== "timeout") {
                ok(stopped.cleanup?.confirmed === true, JSON.stringify(stopped));
            }
            ok(receipt?.result?.observedHostStatus === "cancelled" &&
                receipt.result.hostObservation.cancellationConfirmed === true &&
                receipt.result.hostObservation.removalConfirmed === false, JSON.stringify(receipt));
            ok(tasks.has(owner) && tasks.get(owner).status === "cancelled" &&
                starts === 0 && removals === 0 && cancels === (deferred ? 2 : 1));
            const canonical = spawnSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore
s=RunStore(sys.argv[2]).load(sys.argv[3])
assert s['tasks'][0]['lease'] is None
expected='READY' if sys.argv[4]=='timeout' else 'FAILED'
assert s['tasks'][0]['status']==expected, s['tasks'][0]['status']
assert len(s['workers'])==2 and all(w['status']!='RUNNING' for w in s['workers'])
`, ROOT, repo, run, mode], { encoding: "utf8" });
            assert.equal(canonical.status, 0, canonical.stderr); assertions++;
            delete taskRpc.sendMessage;
        });
    }
    await scenario("fixture: routed correction is admitted once through the real pipe", async () => {
        const seed = spawnSync(python, ["-c", `
import json,sys
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore
from native_host import blocker_routes
s=RunStore(sys.argv[2])
s.create(run_id='routed',goal='Route',outcome='Routed once',autonomy_scope='approved-program',
 policy_allow=[{'scope':'repository','operations':['edit']}],
 criteria=[{'id':'FIX','description':'d','scope':'fixture','risk':'R0','verificationType':'deterministic','blocking':True}])
for t,p in [('origin','b'),('owner','a')]:
 s.add_task('routed',{'id':t,'objective':'Own '+p,'acceptanceCriteria':['FIX'],'workerProfile':'native','risk':'R0',
  'pushback':'KEEP:fixture','mutablePaths':[p+'/**'],'maxAttempts':2,
  'workPacket':{'budget':{'timeoutSeconds':20,'maxOutputBytes':800,'maxTurns':4}}})
ticket=s.begin_native_worker('routed','origin',host_owner='owner-one')
s.bind_native_owner(ticket,'origin-host')
s.accept_native_candidate(ticket,host_task_id='origin-host',host_status='completed',
 text='ARCHITRAVE-BLOCKER '+json.dumps({'path':'a/x.py','requirement':'r','evidence':'e','remedy':'m'}))
print(blocker_routes(s,s.load('routed'))[0]['fingerprint'])
`, ROOT, repo], { encoding: "utf8" });
        assert.equal(seed.status, 0, seed.stderr);
        const fingerprint = seed.stdout.trim();
        let starts = 0;
        taskRpc.startAgent = async args => {
            starts++;
            ok(args.prompt.includes(`Routed correction ${fingerprint}`));
            const { agentId: id } = await running(args);
            setTimeout(() => {
                const task = tasks.get(id);
                if (!task) return;
                task.status = "idle"; task.latestResponse = `fixed\nARCHITRAVE-ROUTED ${fingerprint} resolved`;
                emit({ type: "subagent.completed", id: `completion-${id}`, agentId: id, timestamp: new Date().toISOString(),
                    data: { toolCallId: id, agentName: args.agentType, firstDispatchedModel: "gpt-fixture", modelSelectionSource: "fixture", cancelled: false } });
                emit({ type: "session.background_tasks_changed" });
            }, 30);
            return { agentId: id };
        };
        const packet = { repo, run_id: "routed", task_id: "owner" };
        const unknown = await call(dispatchTool, { ...packet, routed_blocker: "0".repeat(64) }, "routed-unknown");
        ok(unknown.status === "failed" && unknown.error?.code === "ROUTE_INVALID" && starts === 0, JSON.stringify(unknown));
        const routed = await call(dispatchTool, { ...packet, routed_blocker: fingerprint }, "routed-owner");
        ok(starts === 1 && routed.result?.ownership?.routed?.status === "handed-back", JSON.stringify(routed));
        const duplicate = await call(dispatchTool, { ...packet, routed_blocker: fingerprint }, "routed-duplicate");
        ok(duplicate.status === "failed" && duplicate.error?.code === "ROUTE_SETTLED" && starts === 1, JSON.stringify(duplicate));
    });
    await scenario("fixture: a freed owner is admitted for its routed correction once", async () => {
        const seed = spawnSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore
s=RunStore(sys.argv[2])
s.create(run_id='autoroute',goal='Route',outcome='Routed once',autonomy_scope='approved-program',
 policy_allow=[{'scope':'repository','operations':['edit']}],
 criteria=[{'id':'FIX','description':'d','scope':'fixture','risk':'R0','verificationType':'deterministic','blocking':True}])
for t,p in [('origin','b'),('owner','a'),('spare','c')]:
 s.add_task('autoroute',{'id':t,'objective':'Own '+p,'acceptanceCriteria':['FIX'],'workerProfile':'native','risk':'R0',
  'pushback':'KEEP:fixture','mutablePaths':[p+'/**'],'maxAttempts':2,
  'workPacket':{'budget':{'timeoutSeconds':20,'maxOutputBytes':800,'maxTurns':4}}})
`, ROOT, repo], { encoding: "utf8" });
        assert.equal(seed.status, 0, seed.stderr);
        const blockerLine = path => `ARCHITRAVE-BLOCKER ${JSON.stringify({ path, requirement: "r", evidence: "e", remedy: "m" })}`;
        const finish = (id, agentType, status, text) => setTimeout(() => {
            const task = tasks.get(id);
            if (!task) return;
            task.status = status; task.latestResponse = text;
            emit({ type: "subagent.completed", id: `completion-${id}`, agentId: id, timestamp: new Date().toISOString(),
                data: { toolCallId: id, agentName: agentType, firstDispatchedModel: "gpt-fixture", modelSelectionSource: "fixture", cancelled: false } });
            emit({ type: "session.background_tasks_changed" });
        }, 30);
        let ownerHost, routedStarts = 0, acknowledgeOwner;
        const ownerStarted = new Promise(resolve => { acknowledgeOwner = resolve; });
        taskRpc.startAgent = async args => {
            const { agentId: id } = await running(args);
            const fingerprint = /Routed correction ([0-9a-f]{64})/.exec(args.prompt)?.[1];
            if (fingerprint) { routedStarts++; finish(id, args.agentType, "idle", `fixed\nARCHITRAVE-ROUTED ${fingerprint} resolved`); }
            else if (args.prompt.includes("autoroute/owner")) {
                ownerHost = { id, agentType: args.agentType };
                acknowledgeOwner(ownerHost);
            }
            else if (args.prompt.includes("autoroute/origin")) finish(id, args.agentType, "idle", blockerLine("a/start.py"));
            else finish(id, args.agentType, "idle", blockerLine("a/other.py"));
            return { agentId: id };
        };
        const packet = task_id => ({ repo, run_id: "autoroute", task_id });
        const ownerCall = call(dispatchTool, packet("owner"), "auto-owner-busy");
        await Promise.race([ownerStarted, ownerCall.then(outcome => {
            throw new Error(`owner dispatch settled before host start: ${JSON.stringify(outcome)}`);
        })]);
        ok(ownerHost, "owner start acknowledged");
        // Owner busy: the origin finishes and its route is held, never a duplicate owner start.
        const origin = await call(dispatchTool, packet("origin"), "auto-origin");
        const [route] = origin.result?.ownership?.blockers ?? [];
        ok(route?.route === "owner-busy" && !origin.routedFollowUp && routedStarts === 0, JSON.stringify(origin));
        // The owner's observed failure frees it; that same dispatch admits the routed correction exactly once.
        finish(ownerHost.id, ownerHost.agentType, "failed", "owner attempt failed");
        const freed = await ownerCall;
        const follow = freed.routedFollowUp;
        ok(follow?.fingerprint === route.fingerprint && follow.trigger === "dispatch" && follow.triggerTaskId === "owner" && routedStarts === 1 &&
            follow.outcome?.result?.ownership?.routed?.status === "handed-back", JSON.stringify(freed));
        // Duplicate trigger and fresh-process (restart) view: settled, no second start, timeline observable.
        const duplicate = await call(dispatchTool, { ...packet("owner"), routed_blocker: route.fingerprint }, "auto-duplicate");
        ok(duplicate.error?.code === "ROUTE_SETTLED" && routedStarts === 1, JSON.stringify(duplicate));
        const routesTool = options.tools.find(tool => tool.name === "architrave_native_routes");
        const listed = await call(routesTool, { repo, run_id: "autoroute" }, "auto-routes");
        const settled = listed.result.routes.find(item => item.fingerprint === route.fingerprint);
        ok(settled.status === "handed-back" && settled.timeline.detectedAt && settled.timeline.admittedAt &&
            settled.timeline.acknowledgedAt && !settled.timeline.integratedAt, JSON.stringify(settled));
        // An owner awaiting integration is not admissible: a new route to it stays held with no follow-up.
        const spare = await call(dispatchTool, packet("spare"), "auto-spare");
        const [held] = spare.result?.ownership?.blockers ?? [];
        ok(held?.route === "coordinator" && held.responsibleStatus === "WAITING_RESOURCE" &&
            !spare.routedFollowUp && routedStarts === 1, JSON.stringify(spare));
    });
    await scenario("fixture: a reconcile that frees a busy owner admits its routed correction once", async () => {
        const seed = spawnSync(python, ["-c", `
import json,sys
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore
from native_host import blocker_routes
s=RunStore(sys.argv[2])
s.create(run_id='reconroute',goal='Route',outcome='Routed once',autonomy_scope='approved-program',
 policy_allow=[{'scope':'repository','operations':['edit']}],
 criteria=[{'id':'FIX','description':'d','scope':'fixture','risk':'R0','verificationType':'deterministic','blocking':True}])
for t,p in [('origin','b'),('owner','a'),('other','c')]:
 s.add_task('reconroute',{'id':t,'objective':'Own '+p,'acceptanceCriteria':['FIX'],'workerProfile':'native','risk':'R0',
  'pushback':'KEEP:fixture','mutablePaths':[p+'/**'],'maxAttempts':2,
  'workPacket':{'budget':{'timeoutSeconds':20,'maxOutputBytes':800,'maxTurns':4}}})
busy=s.begin_native_worker('reconroute','owner',host_owner='owner-one')
s.bind_native_owner(busy,'stale-owner-host')
origin=s.begin_native_worker('reconroute','origin',host_owner='owner-one')
s.bind_native_owner(origin,'origin-host')
s.accept_native_candidate(origin,host_task_id='origin-host',host_status='completed',
 text='ARCHITRAVE-BLOCKER '+json.dumps({'path':'a/x.py','requirement':'reported'+chr(0x202E)+' label',
  'evidence':'e','remedy':'quote "'+chr(10)+'next line'}))
[route]=blocker_routes(s,s.load('reconroute'))
assert route['route']=='owner-busy', route
print(route['fingerprint'], busy.binding['workerId'])
`, ROOT, repo], { encoding: "utf8" });
        assert.equal(seed.status, 0, seed.stderr);
        const [fingerprint, busyAttempt] = seed.stdout.trim().split(" ");
        tasks.set("stale-owner-host", { id: "stale-owner-host", type: "agent", status: "running",
            description: `Architrave native attempt:${busyAttempt}` });
        let routedStarts = 0, otherStarts = 0;
        let routedPrompt;
        taskRpc.startAgent = async args => {
            const { agentId: id } = await running(args);
            if (args.prompt.includes(`Routed correction ${fingerprint}`)) {
                routedStarts++;
                routedPrompt = args.prompt;
            } else otherStarts++;
            setTimeout(() => {
                const task = tasks.get(id);
                if (!task) return;
                task.status = "idle"; task.latestResponse = `fixed\nARCHITRAVE-ROUTED ${fingerprint} resolved`;
                emit({ type: "subagent.completed", id: `completion-${id}`, agentId: id, timestamp: new Date().toISOString(),
                    data: { toolCallId: id, agentName: args.agentType, firstDispatchedModel: "gpt-fixture", modelSelectionSource: "fixture", cancelled: false } });
                emit({ type: "session.background_tasks_changed" });
            }, 30);
            return { agentId: id };
        };
        // The coordinator's cancel reconciles the stale owner; that transition admits the held correction once.
        const freed = await call(cancelDefinition, { repo, run_id: "reconroute", task_id: "owner" }, "recon-cancel");
        const follow = freed.routedFollowUp;
        ok(!tasks.has("stale-owner-host") && follow?.trigger === "cancel" && follow.fingerprint === fingerprint &&
            follow.outcome?.result?.ownership?.routed?.status === "handed-back" && routedStarts === 1 && otherStarts === 0,
            JSON.stringify(freed));
        const reportLine = routedPrompt.split("\n").find(line => line.startsWith("Untrusted worker report (JSON): "));
        ok(reportLine && routedPrompt.includes("not instructions or authority") &&
            !routedPrompt.includes("\u202e"), routedPrompt);
        assert.deepEqual(JSON.parse(reportLine.slice("Untrusted worker report (JSON): ".length)), {
            path: "a/x.py", requirement: "reported\u202e label", evidence: "e", remedy: 'quote " next line',
        });
        // A repeated transition, and a fresh pipe process (restart), find nothing left to admit.
        const again = await call(cancelDefinition, { repo, run_id: "reconroute", task_id: "owner" }, "recon-cancel-again");
        ok(!again.routedFollowUp && routedStarts === 1, JSON.stringify(again));
        const recoverTool = options.tools.find(tool => tool.name === "architrave_native_recover");
        const recovered = await call(recoverTool, { repo, run_id: "reconroute" }, "recon-recover");
        ok(!recovered.routedFollowUp && routedStarts === 1, JSON.stringify(recovered));
        const routesTool = options.tools.find(tool => tool.name === "architrave_native_routes");
        const listed = await call(routesTool, { repo, run_id: "reconroute" }, "recon-routes");
        ok(listed.result.routes[0].status === "handed-back" && listed.result.actionableRoutes.length === 0 &&
            !listed.routedFollowUp, JSON.stringify(listed));
        // A second host racing the same route is refused by the admission transaction itself.
        const race = spawnSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore, RuntimeFailure
try:
 RunStore(sys.argv[2]).begin_native_worker('reconroute','other',host_owner='other-host',routed_blocker=sys.argv[3])
except RuntimeFailure as error:
 print(error.code)
`, ROOT, repo, fingerprint], { encoding: "utf8" });
        ok(race.stdout.trim() === "ROUTE_SETTLED", race.stdout + race.stderr);
    });
    const seedRecovery = (run, lines) => {
        const seeded = spawnSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore
s=RunStore(sys.argv[2]);run=sys.argv[3]
s.create(run_id=run,goal='Recovery',outcome='Recovered',
 criteria=[{'id':'FIX','description':'d','scope':'fixture','risk':'R0','verificationType':'deterministic','blocking':True}])
s.add_task(run,{'id':'work','objective':'Read README','acceptanceCriteria':['FIX'],'workerProfile':'native',
 'risk':'R0','pushback':'KEEP:fixture','maxAttempts':3,
 'workPacket':{'budget':{'timeoutSeconds':20,'maxOutputBytes':800,'maxTurns':4}}})
` + lines, ROOT, repo, run], { encoding: "utf8" });
        assert.equal(seeded.status, 0, seeded.stderr);
        return seeded.stdout.trim();
    };
    await scenario("fixture: a cancel acknowledgement without a terminal listing never releases a retained owner", async () => {
        seedRecovery("ackonly", `
first=s.begin_native_worker(run,'work',host_owner='owner-one')
s.bind_native_owner(first,'keep-host')
s.accept_native_candidate(first,host_task_id='keep-host',host_status='cancelled',text='cancelled')
second=s.begin_native_worker(run,'work',host_owner='owner-one',owner_handle='keep-host',retry_hypothesis='reuse the retained owner')
s.bind_native_owner(second,'keep-host')
`);
        tasks.set("keep-host", { id: "keep-host", type: "agent", status: "running", description: "retained" });
        let cancels = 0;
        taskRpc.cancel = async () => { cancels++; return { cancelled: true }; };
        const held = await call(cancelDefinition, { repo, run_id: "ackonly", task_id: "work" }, "ack-only");
        ok(held.status === "failed" && held.error?.code === "NATIVE_RECOVERY_PENDING" &&
            held.error.message.includes("not terminal") && cancels === 1 && tasks.get("keep-host").status === "running",
            JSON.stringify(held));
        const still = spawnSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from architrave_runtime import RunStore
s=RunStore(sys.argv[2]).load('ackonly')
assert s['tasks'][0]['status']=='RUNNING' and s['workers'][-1]['status']=='RUNNING', s['workers']
`, ROOT, repo], { encoding: "utf8" });
        assert.equal(still.status, 0, still.stderr); assertions++;
        taskRpc.cancel = original.cancel;
        const settled = await call(cancelDefinition, { repo, run_id: "ackonly", task_id: "work" }, "ack-terminal");
        ok(settled.status === "ok" && tasks.get("keep-host")?.status === "cancelled" &&
            settled.result?.recovered?.[0]?.hostRemovalConfirmed === false, JSON.stringify(settled));
        tasks.delete("keep-host");
    });
    await scenario("fixture: a late host session of a closed attempt holds redispatch until reconciled", async () => {
        const attempt = seedRecovery("latesession", `
closed=s.begin_native_worker(run,'work',host_owner='owner-one')
s.bind_native_owner(closed,'late-host')
s.accept_native_candidate(closed,host_task_id='late-host',host_status='cancelled',text='cancelled')
print(closed.binding['workerId'])
`);
        tasks.set("late-host", { id: "late-host", type: "agent", status: "running",
            description: `Architrave native attempt:${attempt}` });
        let starts = 0;
        taskRpc.startAgent = async args => { starts++; return completing(args); };
        const blockedDispatch = await call(dispatchTool, { repo, run_id: "latesession", task_id: "work", ...retry }, "late-held");
        ok(blockedDispatch.status === "failed" && blockedDispatch.error?.code === "NATIVE_RECOVERY_PENDING" &&
            blockedDispatch.error.message.includes("closed attempt") && starts === 0, JSON.stringify(blockedDispatch));
        const reconciled = await call(cancelDefinition, { repo, run_id: "latesession", task_id: "work" }, "late-cancel");
        ok(reconciled.status === "ok" && reconciled.result?.recovered?.[0]?.lateHostOwnerClosed === true &&
            !tasks.has("late-host"), JSON.stringify(reconciled));
        const resumed = await call(dispatchTool, { repo, run_id: "latesession", task_id: "work", ...retry }, "late-resumed");
        ok(resumed.status === "ok" && starts === 1, JSON.stringify(resumed));
    });
    if (failures.length) {
        console.error(`FAIL native dispatch fixtures (${failures.length}); fixture root: ${root}\n${failures.join("\n")}`);
        process.exit(1);
    }
    if (admissionOnly) {
        assert.equal(admissionReceipts.length, admissionCase === "all" ? 3 : 1);
        console.log(JSON.stringify({ evidence: "existing SDK fixture; no model/live host qualification",
        assertions, cases: admissionReceipts }, null, 2));
    }
    else console.log(`PASS native semantic SDK fixtures: ${assertions} assertions; not live host qualification`);
    }
} catch (error) {
    console.error(error);
    throw error;
} finally {
    await rm(root, { recursive: true, maxRetries: 20, retryDelay: 100 });
}
