import assert from "node:assert/strict";
import { readFile, mkdtemp, mkdir, appendFile, writeFile, readdir, copyFile, rm, realpath } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { createHash, randomUUID } from "node:crypto";
import * as outputFs from "node:fs";
import { execFileSync } from "node:child_process";
import vm from "node:vm";
import { tmpdir } from "node:os";
import { join } from "node:path";
import * as poolHelpers from "../extensions/architrave-native/pool_replenishment.mjs";

const { createPoolReplenishment } = poolHelpers;

const ROOT = fileURLToPath(new URL("../", import.meta.url));
const fixture = JSON.parse(await readFile(new URL("../benchmarks/fixtures/incremental-dispatch/event-refill.json", import.meta.url)));
const binding = { provider: "native-tasks", owner: "joined-fixture", repo: "/synthetic/repo", runId: "pool" };
const defer = () => { let resolve; const promise = new Promise(yes => { resolve = yes; }); return { promise, resolve }; };
const ticks = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); };
const sha = value => createHash("sha256").update(value).digest("hex");

async function joinedRpcCase(appOnly = false, stopBeforeQueue = false, correction = null) {
  const baseline = process.argv.includes("--baseline") ? process.argv[process.argv.indexOf("--baseline") + 1] : null;
  const sourceFile = async path => baseline ?
    execFileSync("git", ["show", `${baseline}:${path}`], { cwd: ROOT }) : readFile(join(ROOT, path));
  const terminalCase = correction?.startsWith("terminal-");
  const idleRuntime = ["terminal-idle-observed-runtime", "terminal-idle-missing-runtime"].includes(correction);
  const pendingAck = correction === "terminal-pending-ack";
  const lostAck = correction === "terminal-lost-ack";
  const releaseAck = defer(), secondQueued = defer(), nativeRequestIds = new WeakMap(), journals = new Map();
  const metadataTransport = correction?.startsWith("metadata-transport-");
  const ownedOutput = correction?.startsWith("owned-output-");
  const ownedTarget = correction?.startsWith("owned-output-session-") ? "get_session" :
    correction?.startsWith("owned-output-canvas-") ? "invoke_canvas_action" :
      correction === "owned-output-status-valid" ? "get_sessions_status" : "list_repositories";
  const readBoundary = ["owned-output-canvas-foreign", "owned-output-canvas-action", "owned-output-canvas-input",
    "owned-output-canvas-provider", "owned-output-canvas-kind", "owned-output-session-changed-args"].includes(correction);
  const agentRoot = correction?.startsWith("agent-root-") || metadataTransport || ownedOutput;
  const joinedOwner = agentRoot ? "app-root" : "event-owner";
  const toolRoute = correction?.startsWith("tool-route-");
  const canvasEnvelope = correction?.startsWith("canvas-envelope-");
  const metadataTarget = correction?.includes("-repositories-") ? "list_repositories" : "get_sessions_status";
  const metadataMode = metadataTransport ? correction.replace(/^metadata-transport-(repositories|status)-/, "") : null;
  let transportSeen;
  const createdOutputs = new Set(), openedOutputs = new Map();
  let outputReads = 0, outputOpens = 0, outputCloses = 0, outputPathReads = 0, outputChanged = false;
  const executedNames = [];
  let metadataCalls = 0;
  let disarmForProbe, probeDisarmed = false, peerReadPending = false, peerReleased = false;
  const releasePeer = defer();
  const delayedQueue = correction?.startsWith("queue-delayed-");
  const rejectedObservation = correction === "queue-delayed-observation";
  const unknownTransport = correction === "queue-delayed-transport" || rejectedObservation;
  const secondPreRequest = defer(), releasePreRequest = defer(), releaseObservation = defer();
  let observationPending = false;
  const timeline = [];
  const temporary = await realpath(await mkdtemp(join(tmpdir(), "architrave-event-rpc-")));
  const repo = join(temporary, "repo"), trust = join(temporary, "trust");
  const python = execFileSync(process.env.PYTHON || "python3", ["-c",
    "import sys;from pathlib import Path;print(Path(sys.executable).resolve())"], { encoding: "utf8" }).trim();
  const listeners = new Set(), tasks = new Map();
  let tools, starts = 0;
  const messages = [], metadataReads = [];
  const appOwners = new Map(Array.from({ length: 4 }, (_, i) => [
    `app-owner-t${i}`, { id: `app-owner-t${i}`, model: i ? "gpt-fixture" : null, status: "idle",
      ...(i === 1 ? { last_error: { message: "Reported provider quota; no retry grant" } } : {}) },
  ]));
  const outsideApp = new Set(["outside-app-one", "outside-app-two"]);
  const ownCanvases = [{ instanceId: "own-radar", canvasId: "agent-radar", extensionId: "plugin:agent-radar:agent-radar" }];
  let canonicalStopRecorded = false;
  let ownerWorkspace = repo, rootWorkspace = repo, appStatusReads = 0;
  const previousHome = process.env.COPILOT_HOME;
  const profile = join(temporary, "copilot-home");
  const stateRepo = correction === "root-files" ?
    join(profile, "session-state", "app-root", "files", "selected-state") : repo;
  try {
    execFileSync(python, ["-c", `
import sys,json,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1])/'harness'))
from architrave_runtime import RunStore
r=Path(sys.argv[2]);r.mkdir()
def git(*args):subprocess.run(['git',*args],cwd=r,check=True,capture_output=True)
git('init','-q');git('config','user.name','Fixture');git('config','user.email','fixture@example.invalid')
(r/'README.md').write_text('Synthetic source\\n');(r/'.gitignore').write_text('.architrave/\\n')
(r/'architrave.config.json').write_text(json.dumps({'workers':{'maxParallel':3 if sys.argv[5]=='agent-root' else 2}}))
git('add','.');git('commit','-qm','event fixture')
s=RunStore(r);s.create(run_id='event',goal='Event refill',outcome='Candidates, not acceptance',criteria=[{'id':'EV','description':'Scoped outcomes','scope':'fixture','risk':'R0','verificationType':'deterministic','blocking':True}])
for i in range(4):
 s.add_task('event',{'id':f't{i}','objective':'Read README','workerProfile':'native','acceptanceCriteria':['EV'],'risk':'R0','pushback':'KEEP:authorized event fixture','workPacket':{'budget':{'timeoutSeconds':30,'maxTurns':4,'maxOutputBytes':800}}})
if sys.argv[3]=='app':
 from lifecycle import StateStore
 state_root=Path(sys.argv[4]);state_root.mkdir(parents=True,exist_ok=True)
 st=StateStore(state_root);st.initialize('selected-existing-fixture')
 def api(op,payload):
  state=st.read()
  return st.apply({'project_id':state['project_id'],'expected_revision':state['revision'],'command_id':f'fixture-{state["revision"]}','operation':op,'payload':payload})
 api('record_source',{'id':'owner','kind':'owner','reference':'fixture:existing-native-pipe','excerpt':'Existing controlled fixture; queue admission is not host acceptance.','available':True})
 tasks=[];criteria=[]
 for i in range(4):
  (r/'scoped'/f't{i}').mkdir(parents=True)
  tasks.append({'id':f't{i}','goal_id':'goal','title':'Read scoped source','source_refs':['owner'],'depends_on':[],'criteria':[f'c{i}'],'progress':'','disposition':'active','activation':'automatic','paths':[f'scoped/t{i}']})
  criteria.append({'id':f'c{i}','task_id':f't{i}','expected':'Scoped written work, not acceptance','source_refs':['owner'],'kind':'implementation'})
 api('record_request',{'goal':{'id':'goal','outcome':'Unknown App queue reservations','source_refs':['owner'],'disposition':'active'},'tasks':tasks,'criteria':criteria,'constraints':[]})
 if sys.argv[6] in {'root-capacity','same-root-capacity'}:
  for i in range(2 if sys.argv[6]=='root-capacity' else 1):
   api('claim_task',{'id':f'existing-{i}','task_id':f't{i}','worker':f'app-owner-t{i}',
                    'host':'copilot-app-root:app-root' if sys.argv[6]=='same-root-capacity' else 'manual-metadata',
                    'read_only':True})
`, ROOT, repo, appOnly ? "app" : "native", stateRepo, agentRoot ? "agent-root" : "worktree-root", correction || ""]);
    if (correction) {
      for (const owner of appOwners.values()) { owner.model = "gpt-fixture"; delete owner.last_error; }
      outsideApp.clear();
      if (correction.startsWith("queue-") && !delayedQueue ||
          ["capacity", "capacity-unknown", "coordinator-changed", "source-changed"].includes(correction))
        outsideApp.add("outside-app-one");
      if (["wrong-target", "wrong-workspace", "agent-root-owner-workspace"].includes(correction)) {
        ownerWorkspace = join(temporary, "wrong-repository");
        await mkdir(ownerWorkspace);
        for (const args of [["init", "-q"], ["config", "user.name", "Fixture"],
          ["config", "user.email", "fixture@example.invalid"], ["commit", "--allow-empty", "-qm", "other source"]])
          execFileSync("git", args, { cwd: ownerWorkspace });
        if (correction === "wrong-target") rootWorkspace = ownerWorkspace;
      }
      if (["isolated", "root-files", "source-changed", "agent-root-source-changed"].includes(correction)) {
        ownerWorkspace = join(temporary, "authorized-worktree");
        execFileSync("git", ["worktree", "add", "--detach", ownerWorkspace, "HEAD"], { cwd: repo });
      }
      if (correction === "root-files") process.env.COPILOT_HOME = profile;
      if (correction === "unknown-target") rootWorkspace = undefined;
    }
    if (terminalCase) {
      process.env.COPILOT_HOME = profile;
      for (const owner of appOwners.values()) {
        owner.runtime = randomUUID();
        const path = join(profile, "session-state", owner.runtime, "events.jsonl");
        await mkdir(join(profile, "session-state", owner.runtime), { recursive: true });
        const header = randomUUID();
        await writeFile(path, JSON.stringify({ id: header, parentId: null, type: "session.start",
          timestamp: new Date().toISOString(), data: { sessionId: owner.runtime,
            context: { cwd: ownerWorkspace, repository: "fixture/repository" } } }) + "\n");
        journals.set(owner.id, { path, last: header });
      }
    }
    await mkdir(join(trust, "harness"), { recursive: true });
    const files = {};
    for (const name of await readdir(join(ROOT, "harness"))) if (name.endsWith(".py")) {
      const destination = join(trust, "harness", name);
      await writeFile(destination, await sourceFile(`harness/${name}`));
      files[destination] = sha(await readFile(destination));
    }
    await mkdir(join(trust, "gates"));
    for (const name of ["gate_runner.py", "delivery_check.py", "delivery_audit.py"]) {
      const gate = join(trust, "gates", name);
      await writeFile(gate, await sourceFile(`gates/${name}`));
      files[gate] = sha(await readFile(gate));
    }
    const helper = join(trust, "extensions", "architrave-native", "pool_replenishment.mjs");
    await mkdir(join(trust, "extensions", "architrave-native"), { recursive: true });
    await writeFile(helper, await sourceFile("extensions/architrave-native/pool_replenishment.mjs"));
    files[helper] = sha(await readFile(helper));
    const source = String(await sourceFile("extensions/architrave-native/bridge.mjs"));
    const entry = join(trust, "extension.mjs");
    await writeFile(entry, source);
    await writeFile(join(trust, "installation.json"), JSON.stringify({ root: trust, version: "synthetic",
      python, pythonSha256: sha(await readFile(python)), extensionSha256: sha(source), files }));
    const emit = event => { for (const listener of listeners) listener(event); };
    const sdk = { joinSession: async options => {
      tools = options.tools;
      return { sessionId: joinedOwner, openCanvases: ownCanvases, on: listener => {
        listeners.add(listener); return () => listeners.delete(listener);
      }, rpc: { tools: {
        getCurrentMetadata: async () => {
          metadataCalls++;
          if (correction === "disarm-issued" && disarmForProbe && !probeDisarmed &&
              outputFs.readFileSync(join(stateRepo, ".architrave", "state.yaml"), "utf8").includes('"app-request-')) {
            probeDisarmed = true;
            await disarmForProbe();
          }
          if (correction === "tool-route-metadata-error")
            throw Object.assign(new Error("Operation denied"), { code: -32603 });
          if (correction === "tool-route-uninitialized") return { tools: null };
          const names = ["get_session", "get_sessions_status", "list_repositories",
            "invoke_canvas_action", "send_session_message", "architrave_native_watch"];
          let metadata = names.map(name => ({ name, description: "fixture-sensitive descriptor",
            ...(name === "get_session" ? { input_schema: { properties: {
              project_session_id: { type: "string" }, "fixture-sensitive-input": { type: "string" } } } } : {}) }));
          if (correction === "tool-route-alias" || correction === "tool-route-prefix")
            metadata = metadata.map(row => row.name === "get_session" ?
              { ...row, name: "client_get_session",
                ...(correction === "tool-route-alias" ? { namespacedName: "get_session" } : {}) } : row);
          if (correction === "tool-route-ambiguous")
            metadata.push({ name: "client_get_session", namespacedName: "get_session", description: "" });
          if (correction === "tool-route-mcp")
            metadata = metadata.map(row => row.name === "get_session" ?
              { ...row, mcpServerName: "fixture-sensitive server", mcpToolName: "get_session" } : row);
          return { tools: [...metadata, { name: "unrelated-fixture-sensitive", description: "never project me" }] };
        },
        execute: async ({ name, arguments: args, toolCallId }) => {
        executedNames.push(name);
        if (name === "client_get_session") {
          assert.equal(correction, "tool-route-alias", "no guessed client prefix may execute");
          name = "get_session";
        }
        const result = data => metadataResult(name, data);
        const metadataResult = (toolName, data, text = JSON.stringify(data)) => {
          if (ownedOutput && toolName === ownedTarget) {
            if (["get_session", "invoke_canvas_action"].includes(toolName)) {
              data = { ...data, fixturePadding: "fixture-sensitive readonly padding ".repeat(1000) };
              text = JSON.stringify(data);
            }
            const directory = correction === "owned-output-foreign" ? temporary : tmpdir();
            const fresh = () => join(directory, `${Date.now()}-copilot-tool-output-${randomUUID().replaceAll("-", "")}.txt`);
            let path = fresh();
            outputFs.writeFileSync(path, text, { flag: "wx", mode: 0o600 }); createdOutputs.add(path);
            if (correction === "owned-output-symlink") {
              const link = fresh(); outputFs.symlinkSync(path, link); createdOutputs.add(link); path = link;
            }
            if (correction === "owned-output-permissions") outputFs.chmodSync(path, 0o644);
            if (correction === "owned-output-stale") outputFs.utimesSync(path, new Date(0), new Date(0));
            if (correction === "owned-output-missing") outputFs.unlinkSync(path);
            let notice = `Output too large to read at once (${(Buffer.byteLength(text) / 1024).toFixed(1)} KB). Saved to: ${path}\n` +
              `Use the supported file tools to read the full output.\n\nPreview (first 500 chars):\n${text.slice(0, 500)}`;
            if (correction === "owned-output-malformed") notice = notice.replace("). Saved to:", ". Saved to:");
            if (correction === "owned-output-ambiguous") notice += `\nSaved to: ${path}`;
            if (correction === "owned-output-session-changed-args") args.project_session_id = "another-session";
            return { resultType: correction.endsWith("-outer-denied") ? "denied" : "success",
              textResultForLlm: notice,
              ...(correction.endsWith("-outer-denied") ? { error: "Operation denied" } : {}),
              ...(correction === "owned-output-structured-malformed" ? { structuredContent: {} } : {}) };
          }
          if (!metadataTransport || toolName !== metadataTarget)
            return { resultType: "success", textResultForLlm: text };
          const offloaded = "Output too large to read at once. Saved to: /unread/fixture-sensitive-spill";
          transportSeen = { toolName, mode: metadataMode, completeTextBytes: Buffer.byteLength(text) };
          if (metadataMode === "text") return { resultType: "success", textResultForLlm: text };
          if (metadataMode === "offloaded")
            return { resultType: "success", textResultForLlm: offloaded,
              contents: [{ type: "text", text: "fixture-sensitive partial content" }] };
          return { resultType: metadataMode === "denied" ? "denied" : "success",
            textResultForLlm: metadataMode === "structured" ? offloaded : text,
            structuredContent: metadataMode === "malformed" ? {} : metadataMode === "null" ? null : data,
            ...(["denied", "outer-error"].includes(metadataMode) ? { error: "Operation denied: fixture-sensitive" } : {}) };
        };
        if (name === "get_session") {
          if (correction === "tool-route-execute-error")
            throw Object.assign(new Error("Tool execution failed: token=fixture-sensitive payload={private:value}"),
              { code: -32601 });
          if (correction === "tool-route-late-error" && executedNames.filter(value => value === name).length > 1)
            throw Object.assign(new Error("Tool execution failed: fixture-sensitive"), { code: -32603 });
          if (correction === "tool-route-result")
            return { unclassified: "fixture-sensitive result" };
          if (correction === "tool-route-json")
            return { resultType: "success", textResultForLlm: "fixture-sensitive invalid JSON" };
          if (correction === "tool-route-denied")
            return { resultType: "denied", error: "Operation denied: fixture-sensitive",
              textResultForLlm: "fixture-sensitive denied body" };
          metadataReads.push(args.project_session_id);
          if (args.project_session_id === "app-root")
            return result(agentRoot ?
              { id: "app-root", session_type: "agent", activity: { status: "busy" }, was_interrupted: false } :
              { id: "app-root", active_session_id: correction === "root-event-foreign" ? "another-runtime" : joinedOwner,
                session_type: "worktree",
                path: rootWorkspace, project_id: "fixture-project", activity: { status: "busy" }, was_interrupted: false });
          if (args.project_session_id === "app-target") {
            if (correction === "agent-root-metadata-denied")
              return { resultType: "denied", error: "Operation denied", textResultForLlm: "Target metadata denied" };
            return result({ id: "app-target", session_type: "worktree", path: rootWorkspace,
              project_id: "fixture-project",
              project_repo: correction === "agent-root-wrong-repo" ? "foreign/repository" : "fixture/repository",
              creator_session_id: "app-root",
              coordinating_creator_session_id: correction === "agent-root-foreign" ? "foreign-root" :
                correction === "agent-root-uncoordinated" ? null : "app-root",
              activity: { status: "busy" }, was_interrupted: false });
          }
          const owner = appOwners.get(args.project_session_id);
          assert.ok(owner, "no guessed App session ID");
          if (correction === "terminal-peer-pending" && owner.id === "app-owner-t1" &&
              messages.length >= 2 && !peerReleased) {
            peerReadPending = true;
            await releasePeer.promise;
          }
          if (delayedQueue && owner.id === "app-owner-t3" &&
              metadataReads.filter(id => id === owner.id).length === 2) {
            timeline.push("B-claimed-before-request");
            secondPreRequest.resolve();
            await releasePreRequest.promise;
          }
          if (["source-changed", "agent-root-source-changed"].includes(correction) &&
              metadataReads.filter(id => id === owner.id).length === 2) {
            await writeFile(join(ownerWorkspace, "changed-after-claim.txt"), "Changed scoped source\n");
            execFileSync("git", ["add", "."], { cwd: ownerWorkspace });
            execFileSync("git", ["commit", "-qm", "changed fixture source"], { cwd: ownerWorkspace });
          }
          if (appOnly && stopBeforeQueue && !canonicalStopRecorded && owner.id === "app-owner-t2" &&
              metadataReads.filter(id => id === owner.id).length === 2) {
            execFileSync(python, ["-c", `
import sys
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1])/'harness'))
from lifecycle import StateStore
st=StateStore(sys.argv[2]);state=st.read()
owners=[a for a in state['attempts'].values() if a['worker']==sys.argv[3]]
assert len(owners)==1
st.apply({'project_id':state['project_id'],'expected_revision':state['revision'],'command_id':'fixture-stop-before-send','operation':'request_stop','payload':{'attempt_id':owners[0]['id']}})
`, ROOT, repo, owner.id]);
            canonicalStopRecorded = true;
          }
          const reread = metadataReads.filter(id => id === owner.id).length > 1;
          return result({ id: owner.id,
            ...(owner.runtime && !idleRuntime ? { active_session_id: owner.runtime } : {}),
            coordinating_creator_session_id: correction === "coordinator-unknown" ? null :
              correction === "coordinator" || correction === "coordinator-changed" && reread ? "other-root" : "app-root",
            creator_session_id: "app-root",
            project_id: "fixture-project", path: ownerWorkspace, project_repo: "fixture/repository",
            activity: { status: owner.status }, was_interrupted: false, awaiting_user_input: false,
            ...(owner.last_error ? { last_error: owner.last_error } : {}) });
        }
        if (name === "list_repositories") {
          const repositories = [{ id: "fixture-project",
            github_repo: metadataTransport && metadataMode === "foreign" ? "foreign/repository" : "fixture/repository",
            container_kind: "repository", in_this_project: correction !== "agent-root-unselected" }];
          if (metadataTransport && metadataTarget === name && metadataMode === "text" ||
              ownedOutput && ownedTarget === name)
            repositories.push(...Array.from({ length: 60 }, (_, i) => ({ id: `other-${i}`,
              github_repo: `fixture/other-${i}`, in_this_project: false,
              description: "fixture-sensitive registry padding ".repeat(20) })));
          return metadataResult(name, repositories,
            `Found ${repositories.length} configured container(s) (repositories, folders, or collections):\n${JSON.stringify(repositories)}`);
        }
        if (name === "get_sessions_status") {
          appStatusReads++;
          if (["capacity", "capacity-unknown"].includes(correction) && appStatusReads > 1) outsideApp.add("outside-app-two");
          return metadataResult(name, { summary: { note: (metadataTransport && metadataTarget === name &&
            metadataMode === "text" || ownedOutput && ownedTarget === name) ?
            "fixture-sensitive summary padding ".repeat(1000) : "" },
            scope: "project", coordinator_session_id: "app-root", sessions: [
          ...(agentRoot ? [{ id: "app-target", coordinating_creator_session_id: "app-root",
            activity: { status: "busy" }, is_running: true }] : []),
          ...[...outsideApp].map(id => ({ id, coordinating_creator_session_id: "app-root",
            activity: { status: correction === "capacity-unknown" ? "unknown" : "busy" },
            ...(correction === "capacity-unknown" ? {} : { is_running: true }) })),
          ...[...appOwners.values()].map(owner => ({ id: owner.id, coordinating_creator_session_id: "app-root",
            activity: { status: owner.status }, is_running: true })),
          ] });
        }
        if (name === "invoke_canvas_action") {
          if (!readBoundary) {
            assert.equal(args.instanceId, "own-radar"); assert.equal(args.actionName, "snapshot");
          }
          const snapshot = { at: new Date().toISOString(), vscodeWindows: [], sessions: [...appOwners.values()].map(owner => ({
            id: owner.id, model: owner.model, status: owner.status, runningTools: [],
          })) };
          if (correction === "canvas-envelope-missing") return result(snapshot);
          if (correction === "canvas-envelope-null") return result({ result: null });
          if (correction === "canvas-envelope-array") return result({ result: [] });
          if (correction === "canvas-envelope-no-sessions") return result({ result: { at: snapshot.at } });
          if (correction === "canvas-envelope-sessions-map") return result({ result: { sessions: {} } });
          return result({ result: snapshot });
        }
        if (name === "send_session_message") {
          if (correction === "tool-route-send-error")
            throw Object.assign(new Error("Tool execution failed: token=fixture-sensitive"), { code: -32601 });
          assert.equal(args.interrupt, undefined); assert.equal(args.mode, undefined);
          assert.ok(appOwners.has(args.session_id));
          messages.push(args);
          nativeRequestIds.set(args, toolCallId);
          if (terminalCase) {
            const owner = appOwners.get(args.session_id), journal = journals.get(owner.id);
            owner.status = "busy";
            const message = randomUUID(), turn = randomUUID(), interaction = randomUUID();
            await appendFile(journal.path, [
              { id: message, parentId: journal.last, type: "user.message", timestamp: new Date().toISOString(),
                data: { content: args.message, messageId: randomUUID(), source: "agent-app-root",
                  turnId: turn, interactionId: interaction, transformedContent:
                    `<cross_session_message>\nfrom_session_id: app-root\nsource_tool_call_id: ${toolCallId}\n</cross_session_message>\n${args.message}` } },
              { id: turn, parentId: message, type: "assistant.turn_start", timestamp: new Date().toISOString(),
                data: { turnId: turn, interactionId: interaction } },
            ].map(row => JSON.stringify(row) + "\n").join(""));
            journal.last = turn;
            if (messages.length === 2) secondQueued.resolve();
            if (pendingAck && messages.length === 1) await releaseAck.promise;
            if (lostAck && messages[0] === args) {
              await secondQueued.promise;
              throw new Error("Controlled native queue ACK lost after the effect");
            }
          }
          if (delayedQueue) {
            timeline.push(`queue-${args.session_id}`);
            if (args.session_id === "app-owner-t2") {
              await secondPreRequest.promise;
              timeline.push("A-queue-failure-returned");
              if (unknownTransport) throw new Error("Existing native queue transport failed");
              return { resultType: "denied", textResultForLlm: "", error: "Operation denied or failed" };
            }
          } else if (correction?.startsWith("queue-")) {
            if (correction === "queue-transport") throw new Error("Existing native queue transport failed");
            if (correction === "queue-local") return { resultType: "failure", textResultForLlm: JSON.stringify({
              status: "failed", error: { code: "TASK_NOT_READY", message: "Explicit task-local refusal" } }) };
            if (correction !== "queue-success") return { resultType: correction.slice("queue-".length),
              textResultForLlm: "", error: "Operation denied or failed" };
          }
          return { resultType: "success", textResultForLlm: `Message accepted for priority delivery. Session ID: ${args.session_id}` };
        }
        assert.fail(`Unapproved native tool ${name}`);
      } }, tasks: {
        list: async () => ({ tasks: [...tasks.values()] }),
        startAgent: async args => {
          const id = `event-agent-${++starts}`;
          tasks.set(id, { id, type: "agent", status: "running", prompt: args.prompt, description: args.description });
          emit({ type: "assistant.turn_start", agentId: id, timestamp: new Date().toISOString() });
          return { agentId: id };
        },
        cancel: async ({ id }) => {
          if (tasks.has(id)) tasks.get(id).status = "cancelled";
          return { cancelled: true };
        },
        remove: async ({ id }) => { tasks.delete(id); return { removed: true }; },
      } } };
    } };
    const context = vm.createContext({ Buffer, process, performance, setTimeout, clearTimeout });
    const module = new vm.SourceTextModule(source + (readBoundary ? "\nexport { appMetadata };\n" : "") +
      (correction === "terminal-replacement" ? "\nexport { watchedPools };\n" : ""), { context, identifier: entry,
      initializeImportMeta: meta => { meta.url = new URL(`file://${entry}`).href; },
      importModuleDynamically: async () => {
        const helperModule = new vm.SourceTextModule(await readFile(helper, "utf8"), { context });
        await helperModule.link(() => { throw new Error("pure helper must not import another runtime"); });
        await helperModule.evaluate(); return helperModule;
      },
    });
    await module.link(async name => {
      let values = name === "@github/copilot-sdk/extension" ? sdk : await import(name);
      if (ownedOutput && name === "node:fs") {
        const native = values;
        values = { ...native, openSync: (path, ...args) => {
          if (createdOutputs.has(path)) {
            outputOpens++;
            if (correction === "owned-output-denied")
              throw Object.assign(new Error("Permission denied: fixture-sensitive output"), { code: "EACCES" });
            const fd = native.openSync(path, ...args); openedOutputs.set(fd, path); return fd;
          }
          return native.openSync(path, ...args);
        }, readFileSync: (path, ...args) => {
          if (createdOutputs.has(path)) outputPathReads++;
          const bytes = native.readFileSync(path, ...args);
          if (openedOutputs.has(path)) {
            outputReads++;
            if (correction === "owned-output-changed" && !outputChanged) {
              outputChanged = true; native.appendFileSync(openedOutputs.get(path), " ");
            }
          }
          return bytes;
        }, closeSync: fd => {
          native.closeSync(fd);
          if (openedOutputs.delete(fd)) outputCloses++;
        } };
      }
      if ((delayedQueue || correction === "disarm-binding") && name === "node:child_process") {
        const native = values;
        values = { ...native, spawn: (...args) => {
          const child = native.spawn(...args);
          const write = child.stdin.write.bind(child.stdin);
          child.stdin.write = (chunk, ...options) => {
            const input = JSON.parse(String(chunk));
            if (correction === "disarm-binding" && input.action === "app-bind-request") {
              const emit = child.stdout.emit.bind(child.stdout);
              child.stdout.emit = (event, ...data) => {
                if (event === "data" && !probeDisarmed) {
                  probeDisarmed = true;
                  void disarmForProbe().then(() => emit(event, ...data));
                  return true;
                }
                return emit(event, ...data);
              };
            }
            if (input.action === "app-observe-request" && input.ownerSessionId === "app-owner-t2") {
              observationPending = true;
              timeline.push("A-observation-pending");
              if (rejectedObservation) input.ownerSessionId = "foreign-observation-owner";
              void releaseObservation.promise.then(() =>
                write(rejectedObservation ? JSON.stringify(input) + "\n" : chunk, ...options));
              return true;
            }
            return write(chunk, ...options);
          };
          return child;
        } };
      }
      return new vm.SyntheticModule(Object.keys(values), function () {
        for (const [key, value] of Object.entries(values)) this.setExport(key, value);
      }, { context });
    });
    await module.evaluate();
    const tool = tools.find(item => item.name === "architrave_native_watch");
    assert.ok(tool, "actual bridge lacks event scope registration");
    if (appOnly) {
      const args = { repo: stateRepo, root_session_id: "app-root", model_canvas_instance: "own-radar",
        app_owners: Object.fromEntries([...appOwners.keys()].map((id, i) => [`t${i}`, id])), model: "gpt-fixture",
        ...(agentRoot && correction !== "agent-root-missing" ? { target_session_id: "app-target" } : {}) };
      if (terminalCase) Object.assign(args.app_owners, { t2: "app-owner-t0", t3: "app-owner-t1" });
      const call = action => tool.handler({ ...args, action,
        ...(action === "arm" ? { task_ids: correction && !terminalCase ? ["t2", "t3"] : ["t0", "t1", "t2", "t3"] } : {}) },
        { sessionId: joinedOwner, toolCallId: `fixture-app-${action}` })
        .then(result => {
          const value = JSON.parse(result.textResultForLlm);
          if (!toolRoute && !canvasEnvelope && !metadataTransport && !ownedOutput &&
              value.error?.details?.boundary === "app-watch")
            throw new Error(`${value.error.code}: ${value.error.message} ${value.error.details.route?.cause?.message || ""}`);
          return value;
        });
      disarmForProbe = () => call("disarm");
      if (correction) {
        const observe = async predicate => {
          const until = Date.now() + 10000;
          while (!await predicate()) {
            assert.ok(Date.now() < until, JSON.stringify({ correction, state: await call("status"), messages }));
            await new Promise(resolve => setTimeout(resolve, 10));
          }
        };
        const canonical = () => JSON.parse(execFileSync(python, ["-c", `
import sys,json
sys.path.insert(0,sys.argv[1]+'/harness')
from lifecycle import StateStore
s=StateStore(sys.argv[2]).read()
print(json.dumps({'attempts':list(s['attempts'].values()),
 'runtimeSources':[sid for sid in s['sources'] if sid.startswith('app-runtime-')],
 'issuedRuntimeIds':[json.loads(row['excerpt'])['runtimeSessionId'] for sid,row in s['sources'].items()
                     if sid.startswith('app-request-')]}))
`, ROOT, stateRepo], { encoding: "utf8" }));
        if (terminalCase) {
          const scopedResult = request => {
            const payload = JSON.parse(request.message.slice(request.message.indexOf('{"stateRepository":')));
            execFileSync(python, ["-c", `
import sys,json
sys.path.insert(0,sys.argv[1]+'/harness')
from lifecycle import StateStore
st=StateStore(sys.argv[2]);state=st.read();p=json.loads(sys.argv[3])
artifact='fixture:scoped-result:'+p['claimedAttemptId']
st.apply({'project_id':state['project_id'],'expected_revision':state['revision'],'command_id':'result-'+p['claimedAttemptId'],
 'operation':'record_result','payload':{'attempt_id':p['claimedAttemptId'],'artifact':artifact,
 'summary':'Controlled scoped result; not acceptance','identity':{'candidate':artifact,'source':'fixture:source',
 'base':'fixture:base','check_inputs':p.get('claimedInputs') or state['attempts'][p['claimedAttemptId']]['inputs']}}},worker=p['canonicalWorkerId'])
`, ROOT, stateRepo, JSON.stringify(payload)]);
            return payload;
          };
          const notify = () => emit({ type: "user.message", data: { source: "agent-coordinator-results" } });
          const finish = async (request, record = true) => {
            if (record) scopedResult(request);
            if (correction === "terminal-idle-observed-runtime" && messages.indexOf(request) < 2) {
              const payload = JSON.parse(request.message.slice(request.message.indexOf('{"stateRepository":')));
              const owner = appOwners.get(request.session_id);
              execFileSync(python, ["-c", `
import sys,json
sys.path.insert(0,sys.argv[1]+'/harness')
from lifecycle import StateStore
from native_host import sha256_value
st=StateStore(sys.argv[2]);state=st.read();p=json.loads(sys.argv[3])
aid=p['claimedAttemptId'];sid='app-request-'+aid
binding=json.loads(state['sources'][sid]['excerpt'])
assert binding['runtimeSessionId'] is None and binding['journal'] is None
st.apply({'project_id':state['project_id'],'expected_revision':state['revision'],
 'command_id':'retained-public-runtime-'+aid,'operation':'record_source','payload':{
 'id':'app-runtime-'+aid,'kind':'observation','reference':'native-app-runtime:app-root:'+aid,
 'available':True,'excerpt':json.dumps({'requestSourceId':sid,'requestSha256':sha256_value(binding),
 'ownerMetadata':json.loads(sys.argv[4]),'observationReference':'fixture:retained-public-get_session'},sort_keys=True)}})
`, ROOT, stateRepo, JSON.stringify(payload), JSON.stringify({
                id: owner.id, active_session_id: owner.runtime, coordinating_creator_session_id: "app-root",
                path: ownerWorkspace, project_repo: "fixture/repository", project_id: "fixture-project",
              })]);
            }
            const journal = journals.get(request.session_id), terminal = randomUUID();
            await appendFile(journal.path, JSON.stringify({ id: terminal, parentId: journal.last,
              type: "session.task_complete", timestamp: new Date().toISOString(), data: { success: true } }) + "\n");
            journal.last = terminal;
            appOwners.get(request.session_id).status = "idle";
            notify();
          };
          await call("arm");
          await observe(() => messages.length === 2);
          if (["terminal-replacement", "terminal-peer-pending"].includes(correction)) {
            const first = messages[0], second = messages[1], payload = scopedResult(first);
            if (correction === "terminal-replacement") {
              execFileSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from lifecycle import StateStore
st=StateStore(sys.argv[2]);s=st.read()
st.apply({'project_id':s['project_id'],'expected_revision':s['revision'],'command_id':'replacement-canonical-only',
 'operation':'observe_attempt','payload':{'attempt_id':sys.argv[3],'activity':'completed',
 'stop_acknowledged':False,'reference':'Canonical only: no host TaskComplete','observed_at':sys.argv[4]}})
`, ROOT, stateRepo, payload.claimedAttemptId, new Date().toISOString()]);
              appOwners.get(first.session_id).status = "idle";
              notify();
              await observe(async () => (await call("status")).terminalHolds?.length === 2);
              const old = await call("disarm");
              assert.equal(old.unconfirmedTaskIds.length, 2);
              module.namespace.watchedPools.clear();
              const replacement = JSON.parse((await tool.handler({ ...args, action: "arm", task_ids: ["t2", "t3"] },
                { sessionId: joinedOwner, toolCallId: "replacement-arm" })).textResultForLlm);
              assert.equal(messages.length, 2, "replacement cannot reuse canonical-completed/idle without host terminal");
              assert.equal(replacement.unconfirmedTaskIds.length, 2, "recover existing issued reservations");
            } else {
              await observe(() => peerReadPending);
            }
            await finish(first, false);
            await observe(() => messages.length === 3);
            assert.equal(messages[2].session_id, first.session_id);
            assert.equal(canonical().attempts.find(row => row.worker === second.session_id).activity, "unknown");
            if (correction === "terminal-peer-pending") {
              assert.equal(peerReleased, false, "reuse verified owner before unrelated metadata resolves");
              peerReleased = true;
              releasePeer.resolve();
            }
            await finish(second);
            await observe(() => messages.length === 4);
            await finish(messages[2]); await finish(messages[3]);
            await observe(async () => (await call("status")).status === "settled");
            const final = await call("status");
            assert.equal(final.activeTaskIds.length, 0);
            assert.equal(new Set(messages.map(request => nativeRequestIds.get(request))).size, 4);
            await call("disarm");
            return { correction, evidence: "Controlled bridge/Python/journal contract, not live App/reload",
              requests: 4, completed: 4, finalActive: 0,
              ...(correction === "terminal-replacement" ? { recoveredUnconfirmed: 2, noCanonicalOnlyReuse: true } :
                { reusedBeforePendingPeerResolved: true }) };
          }
          if (baseline) {
            const first = messages[0], payload = scopedResult(first);
            await finish(first, false);
            execFileSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from lifecycle import StateStore
st=StateStore(sys.argv[2]);s=st.read()
st.apply({'project_id':s['project_id'],'expected_revision':s['revision'],'command_id':'baseline-canonical-only',
 'operation':'observe_attempt','payload':{'attempt_id':sys.argv[3],'activity':'completed',
 'stop_acknowledged':False,'reference':'Same controlled canonical completion',
 'observed_at':sys.argv[4]}})
`, ROOT, stateRepo, payload.claimedAttemptId, new Date().toISOString()]);
            const before = appStatusReads;
            emit({ type: "pending_messages.modified" });
            await observe(() => appStatusReads > before);
            const state = await call("status");
            assert.equal(messages.length, 2);
            assert.equal(state.unconfirmedTaskIds.length, 2);
            assert.equal(state.remainingTaskIds.length, 2);
            await call("disarm");
            return { correction, baseline, requests: 2, actualFixtureHostTerminals: 1,
              readyUnrun: 2, retainedReservations: 2,
              evidence: "Exact frozen bridge/helper/Python on the same controlled pipeline, not live App evidence" };
          }
          notify();
          await observe(async () => (await call("status")).terminalHolds?.length === 2);
          assert.equal(messages.length, 2, "notification text and busy/idle are not terminal proof");
          const first = messages[0], second = messages[1];
          if (correction === "terminal-idle-missing-runtime") {
            await finish(first); await finish(second);
            await observe(async () => (await call("status")).terminalHolds?.every(row =>
              row.code === "APP_RUNTIME_BINDING_UNAVAILABLE" && row.reason?.includes("scoped public observation")));
            const held = await call("status");
            assert.equal(messages.length, 2);
            assert.equal(held.unconfirmedTaskIds.length, 2); assert.equal(held.remainingTaskIds.length, 2);
            assert.ok(canonical().attempts.every(row => row.activity === "unknown"));
            assert.equal(canonical().runtimeSources.length, 0);
            await call("disarm");
            return { correction, requests: 2, actualFixtureHostTerminals: 2, retainedReservations: 2,
              readyUnrun: 2, preciseRuntimeHold: true, clientIdNotUsedAsRuntime: true };
          }
          const firstPayload = scopedResult(first);
          if (!pendingAck) {
            execFileSync(python, ["-c", `
import sys
sys.path.insert(0,sys.argv[1]+'/harness')
from lifecycle import StateStore
st=StateStore(sys.argv[2]);s=st.read()
st.apply({'project_id':s['project_id'],'expected_revision':s['revision'],'command_id':'canonical-only',
 'operation':'observe_attempt','payload':{'attempt_id':sys.argv[3],'activity':'completed',
 'stop_acknowledged':False,'reference':'Controlled canonical-only completion','observed_at':sys.argv[4]}})
`, ROOT, stateRepo, firstPayload.claimedAttemptId, new Date().toISOString()]);
            appOwners.get(first.session_id).status = "idle"; notify();
            await observe(async () => (await call("status")).terminalHolds?.length === 2);
            assert.equal(messages.length, 2, "canonical completion alone cannot free the reservation");
          }
          await finish(first, false);
          await observe(() => messages.length === 3);
          assert.equal(messages[2].session_id, first.session_id, "reuse the genuinely finished idle owner");
          assert.equal(canonical().attempts.find(row => row.worker === second.session_id).activity, "unknown");
          if (pendingAck) releaseAck.resolve();
          await finish(second);
          await observe(() => messages.length === 4);
          await finish(messages[2]); await finish(messages[3]);
          await observe(async () => (await call("status")).status === "settled");
          const state = await call("status");
          notify(); notify();
          assert.equal(messages.length, 4);
          assert.equal(state.terminalReconciliations.length, 4);
          assert.equal(state.activeTaskIds.length, 0);
          const final = canonical().attempts;
          assert.ok(final.every(row => row.activity === "completed" && !row.integrated));
          assert.ok(final.every(row => JSON.parse(row.observation.reference).kind === "app-host-terminal"));
          const retained = JSON.parse(final.find(row => row.id === firstPayload.claimedAttemptId).observation.reference);
          assert.ok(retained.queueReceipt || retained.lateQueueReceipt, "preserve the actual original queue receipt");
          assert.equal(new Set(messages.map(request => nativeRequestIds.get(request))).size, 4);
          if (idleRuntime) {
            const facts = canonical();
            assert.deepEqual(facts.issuedRuntimeIds, [null, null, null, null]);
            assert.equal(facts.runtimeSources.length, 2, "second-wave locators come from verified prior terminals");
          }
          await call("disarm");
          return { correction, evidence: "Controlled actual bridge/Python/journal contract; not live App workers",
            requests: 4, completed: 4, accepted: 0, reusedOwners: 2, duplicates: 0,
            canonicalOnlyAndNotificationDoNotRelease: true, finalActive: 0, rootBusy: true,
            ...(idleRuntime ? { immutableIssuedRuntimeNull: 4, historicalMappingSeeds: 2,
              reusedThroughPriorExactTerminal: 2 } : {}) };
        }
        if (ownedOutput) {
          if (readBoundary) {
            if (correction === "owned-output-canvas-provider") ownCanvases[0].extensionId = "foreign-provider";
            if (correction === "owned-output-canvas-kind") ownCanvases[0].canvasId = "foreign-canvas";
            const readArgs = ownedTarget === "get_session" ? { project_session_id: "app-root" } : {
              instanceId: correction === "owned-output-canvas-foreign" ? "foreign-radar" : "own-radar",
              actionName: correction === "owned-output-canvas-action" ? "another-action" : "snapshot",
              input: { activeOnly: false, ...(correction === "owned-output-canvas-input" ? { extra: true } : {}) },
            };
            let failure;
            try { await module.namespace.appMetadata(ownedTarget, readArgs); }
            catch (error) { failure = error; }
            assert.ok(failure, "an unverified read operation cannot decode an output resource");
            assert.equal(failure.code, correction === "owned-output-session-changed-args" ?
              "APP_TOOL_OUTPUT_REFERENCE_INVALID" : "APP_TOOL_READ_OPERATION_INVALID");
            assert.equal(outputReads, 0); assert.equal(outputOpens, 0);
            assert.equal(canonical().attempts.length, 0); assert.equal(messages.length, 0);
            assert.equal(executedNames.length, correction === "owned-output-session-changed-args" ? 1 : 0);
            assert.equal(JSON.stringify(failure.details).includes("fixture-sensitive"), false);
            return { correction, requests: 0, claims: 0, outputReads, outputOpens,
              nativeInvocations: executedNames.length, error: { code: failure.code, details: failure.details } };
          }
          const armed = await call("arm");
          if (["owned-output-repositories-valid", "owned-output-status-valid",
            "owned-output-session-valid", "owned-output-canvas-valid"].includes(correction)) {
            assert.equal(armed.error, undefined, JSON.stringify(armed));
            await observe(async () => (await call("status")).outcomes.length === 2);
            assert.equal(messages.length, 2); assert.equal(canonical().attempts.length, 2);
            assert.ok(outputReads > 0);
            assert.equal(outputReads, createdOutputs.size, "each current tool result is consumed once");
            await call("disarm");
          } else {
            const expected = ["owned-output-malformed", "owned-output-ambiguous", "owned-output-foreign"].includes(correction) ?
              "APP_TOOL_OUTPUT_REFERENCE_INVALID" :
              ["owned-output-symlink", "owned-output-permissions", "owned-output-stale"].includes(correction) ?
                "APP_TOOL_OUTPUT_UNVERIFIED" :
                ["owned-output-missing", "owned-output-denied"].includes(correction) ? "APP_TOOL_OUTPUT_UNAVAILABLE" :
                  correction === "owned-output-changed" ? "APP_TOOL_OUTPUT_CHANGED" :
                    correction.endsWith("-outer-denied") ? "APP_METADATA_UNAVAILABLE" : "APP_METADATA_INVALID";
            assert.equal(armed.error.code, expected, JSON.stringify(armed));
            assert.equal(armed.error.details.admission, "not_requested");
            assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
            assert.equal(outputReads, correction === "owned-output-changed" ? 1 : 0);
            if (correction === "owned-output-denied") assert.equal(outputOpens, 1, "no alternative reader after denial");
            for (const path of createdOutputs) assert.equal(JSON.stringify(armed).includes(path), false);
          }
          assert.equal(outputPathReads, 0, "data reads use the verified opened descriptor, not a second path lookup");
          assert.equal(openedOutputs.size, 0);
          return { correction, requests: messages.length, claims: canonical().attempts.length,
            createdFiles: createdOutputs.size, outputReads, outputOpens, outputCloses, outputPathReads,
            ...(armed.error ? { error: armed.error } : {}) };
        }
        if (metadataTransport) {
          const armed = await call("arm");
          if (metadataMode === "foreign") {
            assert.equal(armed.error.code, "APP_TARGET_NOT_SELECTED");
            assert.equal(armed.error.details.admission, "not_requested");
            assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
            return { correction, requests: 0, claims: 0, error: armed.error };
          }
          if (["structured", "text"].includes(metadataMode)) {
            assert.equal(armed.error, undefined, JSON.stringify(armed));
            await observe(() => messages.length === 2);
            assert.equal(canonical().attempts.length, 2);
            if (metadataMode === "text") assert.ok(transportSeen.completeTextBytes > 20 * 1024);
            await call("disarm");
            return { correction, requests: 2, claims: 2, transportSeen };
          }
          assert.ok(["failed", "held"].includes(armed.status), JSON.stringify(armed));
          assert.equal(armed.error.code, ["denied", "outer-error"].includes(metadataMode) ?
            "APP_METADATA_UNAVAILABLE" : metadataMode === "offloaded" ?
              "APP_TOOL_OUTPUT_REFERENCE_INVALID" : "APP_METADATA_INVALID");
          assert.equal(armed.error.details.admission, "not_requested");
          const route = armed.error.details.route;
          assert.equal(route.requestedName, metadataTarget);
          assert.ok(route.format, "unavailable original data needs bounded canonical-format facts");
          assert.equal(route.format.structuredContent.present, metadataMode !== "offloaded");
          if (metadataMode === "offloaded") {
            assert.equal(route.format.contents.type, "array");
            assert.equal(route.format.contents.count, 1);
            assert.equal(route.format.overflowCategory, "recognized_model_offload_notice");
          }
          assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
          assert.equal(JSON.stringify(armed).includes("fixture-sensitive"), false);
          if (armed.status === "held") await call("disarm");
          return { correction, requests: 0, claims: 0, error: armed.error };
        }
        if (canvasEnvelope) {
          const armed = await call("arm");
          if (correction === "canvas-envelope-valid") {
            assert.equal(armed.error, undefined, JSON.stringify(armed));
            await observe(() => messages.length === 2);
            assert.equal(canonical().attempts.length, 2);
            assert.equal((await call("status")).unconfirmedTaskIds.length, 2);
            await call("disarm");
            return { correction, requests: 2, claims: 2, actualResultEnvelopeAccepted: true };
          }
          assert.equal(armed.status, "failed");
          assert.equal(armed.error.code, "APP_MODEL_METADATA_INVALID");
          assert.equal(armed.claimMade, false); assert.equal(armed.requestMade, false);
          assert.equal(armed.error.details.admission, "not_requested");
          assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
          assert.equal((await call("status")).status, "not_registered");
          return { correction, requests: 0, claims: 0, error: armed.error.code };
        }
        if (toolRoute) {
          const before = await call("status");
          assert.equal(before.status, "not_registered");
          assert.ok(before.clientTools, "unregistered status must expose actual scoped metadata diagnostics");
          const armed = await call("arm");
          if (correction === "tool-route-late-error") {
            assert.equal(armed.status, "held");
            assert.equal(armed.error.code, "APP_TOOL_EXECUTION_FAILED");
            assert.equal(armed.error.details.route.cause.code, -32603);
            assert.equal(armed.error.details.route.method, "session.rpc.tools.execute");
            assert.equal(armed.error.details.admission, "not_requested");
            assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
            assert.equal((await call("status")).error.details.route.cause.code, -32603);
            assert.equal(JSON.stringify(armed).includes("fixture-sensitive"), false);
            await call("disarm");
            return { correction, claims: 0, requests: 0, failure: armed };
          }
          if (correction === "tool-route-send-error") {
            await observe(async () => (await call("status")).error &&
              (await call("status")).outcomes.some(row => row.outcome.nativeQueueReceipt?.transportError));
            const state = await call("status");
            const outcome = state.outcomes.find(row => row.outcome.nativeQueueReceipt?.transportError).outcome;
            assert.equal(outcome.nativeQueueReceipt.transportError.route.cause.code, -32601);
            assert.equal(outcome.nativeQueueReceipt.transportError.route.requestedName, "send_session_message");
            assert.equal(outcome.disposition, "unknown");
            assert.ok(canonical().attempts.length >= 1);
            assert.ok(state.unconfirmedTaskIds.length >= 1);
            assert.equal(JSON.stringify(state).includes("fixture-sensitive"), false);
            await call("disarm");
            return { correction, claims: canonical().attempts.length,
              unknownReservations: state.unconfirmedTaskIds.length, outcome };
          }
          const success = ["tool-route-valid", "tool-route-alias"].includes(correction);
          if (success) {
            await observe(() => messages.length === 2);
            assert.equal(canonical().attempts.length, 2);
            if (correction === "tool-route-alias") {
              assert.ok(executedNames.includes("client_get_session"));
              assert.equal(executedNames.includes("get_session"), false);
            }
            await call("disarm");
          } else {
            assert.equal(armed.status, "failed");
            assert.equal(armed.claimMade, false);
            assert.equal(armed.requestMade, false);
            assert.equal(armed.error.details.boundary, "app-watch");
            assert.equal(armed.error.details.caller, joinedOwner);
            assert.equal(armed.error.details.admission, "not_requested");
            assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
            assert.equal((await call("status")).status, "not_registered");
            if (correction === "tool-route-execute-error") {
              assert.equal(armed.error.details.route.cause.code, -32601);
              assert.equal(armed.error.details.route.method, "session.rpc.tools.execute");
            }
            if (["tool-route-prefix", "tool-route-ambiguous", "tool-route-mcp",
              "tool-route-metadata-error", "tool-route-uninitialized"].includes(correction))
              assert.equal(executedNames.length, 0, "binding failure must precede invocation and claim");
          }
          assert.ok(metadataCalls > 0);
          assert.equal(JSON.stringify([before, armed]).includes("fixture-sensitive"), false);
          return { correction, requests: messages.length, claims: canonical().attempts.length,
            executedNames, metadataCalls, before, ...(success ? {} : { failure: armed }) };
        }
        let armed;
        try { armed = await call("arm"); }
        catch (error) {
          if (correction === "root-event-foreign") {
            assert.match(error.message, /APP_ROOT_BINDING_REQUIRED/);
            assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
            assert.equal((await call("status")).status, "not_registered");
            emit({ type: "pending_messages.modified" });
            await ticks();
            assert.equal(messages.length, 0);
            return { correction, requests: 0, claims: 0, foreignRootArmRefused: true,
              caller: joinedOwner, actualRootRuntime: "another-runtime" };
          }
          if (agentRoot && correction !== "agent-root-positive" &&
              !["agent-root-source-changed", "agent-root-owner-workspace"].includes(correction)) {
            assert.match(error.message, /APP_TARGET_|APP_METADATA_UNAVAILABLE/);
            if (correction === "agent-root-metadata-denied") assert.match(error.message, /Operation denied/);
            assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
            if (correction === "agent-root-missing") assert.equal(metadataReads.includes("app-target"), false);
            return { correction, requests: 0, claims: 0, refused: true, error: error.message };
          }
          if (!["wrong-target", "unknown-target"].includes(correction)) throw error;
          assert.match(error.message, /APP_TARGET/);
          assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
          return { correction, requests: 0, claims: 0, targetRefused: true };
        }
        if (["disarm-binding", "disarm-issued"].includes(correction)) {
          await observe(async () => probeDisarmed && (await call("status")).outcomes.length > 0);
          const state = await call("status");
          assert.equal(state.status, "disarmed");
          assert.equal(messages.length, 0, "disarm before native execute must make zero new sends");
          assert.ok(state.unconfirmedTaskIds.length > 0);
          assert.ok(canonical().attempts.length > 0);
          assert.ok(state.outcomes.every(row => row.outcome.requestMade === false));
          return { correction, requests: 0, unknownReservationsRetained: true, disarmedBeforeNativeExecute: true };
        }
        if (correction === "same-root-capacity") {
          await observe(async () => (await call("status")).outcomes.length === 1);
          const state = await call("status"), owners = canonical().attempts;
          assert.equal(messages.length, 1);
          assert.equal(owners.length, 2, "same Root App claim outside this task list retains its slot");
          assert.equal(owners.find(row => row.id === "existing-0").activity, "unknown");
          assert.equal(state.unconfirmedTaskIds.length, 1);
          assert.ok(state.remainingTaskIds.includes("t3"));
          await call("disarm");
          return { correction, requests: 1, sameRootExistingUnknown: 1, claims: 2,
            unknownReservationRetained: true };
        }
        if (agentRoot) {
          assert.ok(tool.parameters.properties.target_session_id, "explicit reference is in the public schema");
          if (["agent-root-foreign", "agent-root-uncoordinated", "agent-root-wrong-repo",
            "agent-root-unselected", "agent-root-missing", "agent-root-metadata-denied"].includes(correction))
            assert.fail(`${correction}: explicit target must be rejected before claims`);
          if (correction === "agent-root-owner-workspace") {
            assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
            assert.ok(armed.held.some(row => row.code === "APP_TARGET_WORKSPACE_MISMATCH"));
            await call("disarm");
            return { correction, requests: 0, claims: 0, refused: true };
          }
          if (correction === "agent-root-source-changed") {
            await observe(async () => (await call("status")).outcomes.some(row => row.taskId === "t2"));
            const state = await call("status");
            assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 1);
            assert.equal(state.unconfirmedTaskIds.length, 1);
            console.error(JSON.stringify({ correction, outcomes: state.outcomes }));
            const claimed = state.outcomes.find(row => row.taskId === "t2").outcome;
            assert.equal(claimed.requestMade, false);
            assert.match(claimed.error.code, /APP_TARGET_/);
            await call("disarm");
            return { correction, requests: 0, claims: 1, unknownReservationRetained: true };
          }
          await observe(async () => (await call("status")).outcomes.length === 2);
          const state = await call("status");
          assert.equal(messages.length, 2); assert.equal(canonical().attempts.length, 2);
          assert.equal(state.unconfirmedTaskIds.length, 2);
          assert.deepEqual(state.binding.targetBinding.appTarget,
            { clientId: "app-target", projectId: "fixture-project", repository: "fixture/repository" });
          assert.equal(state.binding.rootClientId, "app-root");
          assert.ok(state.outcomes.every(row => row.outcome.requestMade && row.outcome.disposition === "unknown"));
          await call("disarm"); assert.equal(starts, 0);
          return { correction, requests: 2, claims: 2, unknownReservationsRetained: 2,
            explicitTarget: state.binding.targetBinding.appTarget, root: state.binding.rootClientId };
        }
        if (["wrong-target", "wrong-workspace", "coordinator", "coordinator-unknown"].includes(correction)) {
          if (correction === "wrong-target" && armed.status === "failed") {
            assert.match(armed.error.code, /APP_TARGET/);
            assert.equal(messages.length, 0); assert.equal(canonical().attempts.length, 0);
            return { correction, requests: 0, claims: 0, targetRefused: true };
          }
          await observe(async () => {
            const state = await call("status");
            return messages.length || state.error || state.held.length;
          });
          assert.equal(messages.length, 0, `${correction}: no wrong-target/coordinator request`);
          assert.equal(canonical().attempts.length, 0, `${correction}: no claim`);
          assert.ok(armed.error || armed.held.length);
          return { correction, requests: 0, claims: 0, refused: true };
        }
        if (["capacity", "capacity-unknown", "coordinator-changed", "source-changed"].includes(correction)) {
          await observe(async () => (await call("status")).outcomes.length > 0);
          const state = await call("status");
          assert.equal(messages.length, 0, `${correction}: zero sends after claim`);
          assert.equal(canonical().attempts.length, 1, `${correction}: retain existing claim`);
          assert.equal(state.unconfirmedTaskIds.length, 1);
          assert.equal(state.outcomes[0].outcome.requestMade, false);
          await call("disarm");
          return { correction, requests: 0, claims: 1, unknownReservationRetained: true };
        }
        if (delayedQueue) {
          const quarantined = unknownTransport && !rejectedObservation;
          await observe(async () => observationPending);
          assert.equal(canonical().attempts.length, 2, "both packets already claimed");
          releasePreRequest.resolve();
          if (!unknownTransport) await observe(async () =>
            (await call("status")).outcomes.some(row => row.taskId === "t3"));
          const pending = await call("status"), requestsBeforeObservation = messages.length;
          releaseObservation.resolve();
          await observe(async () => (await call("status")).outcomes.length === 2);
          const state = await call("status");
          await call("disarm");
          const finding = { correction, requestsBeforeObservation, timeline,
            heldBeforeObservation: Boolean(pending.error), unknownReservationsRetained: state.unconfirmedTaskIds.length,
            outcomes: state.outcomes, claims: canonical().attempts.length };
          console.error(JSON.stringify(finding));
          assert.equal(requestsBeforeObservation, 1,
            "pending canonical observation retains the existing shared claim lock");
          assert.equal(messages.length, quarantined ? 2 : 1);
          assert.equal(Boolean(pending.error), !unknownTransport, "shared failure fence is already visible");
          assert.equal(Boolean(state.error), !quarantined, "failed observation must stop the waiting peer");
          assert.equal(state.unconfirmedTaskIds.length, 2);
          assert.equal(canonical().attempts.length, 2);
          const first = state.outcomes.find(row => row.taskId === "t2").outcome;
          const second = state.outcomes.find(row => row.taskId === "t3").outcome;
          assert.equal(first.disposition, "unknown"); assert.equal(first.requestMade, true);
          assert.equal(second.disposition, "unknown"); assert.equal(second.requestMade, quarantined);
          if (unknownTransport) {
            const transport = first.nativeQueueReceipt.transportError;
            assert.equal(transport.code, "APP_TOOL_EXECUTION_FAILED");
            assert.equal(transport.route.method, "session.rpc.tools.execute");
            assert.equal(transport.route.requestedName, "send_session_message");
            assert.equal(transport.route.toolExecution, "unknown");
            assert.equal(transport.route.cause.messageSha256, sha("Existing native queue transport failed"));
            if (rejectedObservation) {
              assert.equal(first.observationError.code, "APP_REQUEST_OWNER_CHANGED");
              assert.equal(state.error.code, "APP_REQUEST_OBSERVATION_UNKNOWN");
            }
          } else assert.equal(first.nativeQueueReceipt.error, "Operation denied or failed");
          assert.equal((await call("status")).unconfirmedTaskIds.length, 2);
          return finding;
        }
        await observe(async () => (await call("status")).outcomes.length === 1 || messages.length === 2);
        if (correction.startsWith("queue-")) {
          outsideApp.clear(); emit({ type: "pending_messages.modified" });
          await observe(async () => {
            const state = await call("status");
            return state.error || state.outcomes.length === 2;
          });
          const state = await call("status");
          const local = correction === "queue-local", success = correction === "queue-success";
          const quarantined = correction === "queue-transport";
          assert.equal(messages.length, local || success || quarantined ? 2 : 1, `${correction}: failure latch`);
          assert.equal(canonical().attempts.length, messages.length);
          assert.equal(state.unconfirmedTaskIds.length, messages.length);
          if (!local && !success && !quarantined) {
            assert.ok(state.error);
            assert.equal(state.outcomes[0].outcome.disposition, "unknown");
            if (correction !== "queue-transport")
              assert.equal(state.outcomes[0].outcome.nativeQueueReceipt.error, "Operation denied or failed");
          } else assert.equal(state.error, undefined);
          await call("disarm");
          return { correction, requests: messages.length, claims: canonical().attempts.length,
            held: Boolean(state.error), unknownReservationsRetained: state.unconfirmedTaskIds.length,
            firstOutcome: state.outcomes[0].outcome };
        }
        await observe(async () => (await call("status")).outcomes.length === 2);
        const state = await call("status");
        assert.equal(messages.length, 2);
        const owners = canonical().attempts;
        assert.equal(owners.length, correction === "root-capacity" ? 4 : 2);
        if (correction === "root-capacity") {
          assert.ok(owners.filter(row => row.host === "manual-metadata").every(row => row.activity === "unknown"));
          assert.equal(owners.filter(row => row.host === "copilot-app-root:app-root").length, 2);
        }
        assert.equal(state.binding.owner, joinedOwner, "the event source is the actual joined Root runtime");
        assert.equal(state.binding.rootClientId, "app-root", "native client/runtime aliases stay distinct");
        assert.ok(state.outcomes.every(row => row.outcome.status === "requested" &&
          row.outcome.disposition === "unknown" && !row.outcome.actualStartedAt));
        await call("disarm"); assert.equal(starts, 0);
        return { correction, requests: 2, claims: owners.length, authorizedWorktreeAllowed: true,
          eventSourceOwner: state.binding.owner, rootClientId: state.binding.rootClientId };
      }
      const initial = await call("arm");
      assert.equal(initial.binding?.provider, "app-lifecycle");
      assert.equal(messages.length, 0);
      await call("disarm");
      const wrongCaller = JSON.parse((await tool.handler({ ...args, action: "arm", task_ids: ["t0"] },
        { sessionId: "wrong-caller", toolCallId: "fixture-wrong" })).textResultForLlm);
      assert.equal(wrongCaller.claimMade, false);
      assert.match(wrongCaller.error.details.route.cause.message, /owner mismatch/);
      assert.equal(messages.length, 0);
      const mixed = JSON.parse((await tool.handler({ ...args, run_id: "event", action: "arm",
        task_ids: ["t0"] }, { sessionId: "event-owner", toolCallId: "fixture-mixed" })).textResultForLlm);
      assert.equal(mixed.error.code, "APP_PROVIDER_MISMATCH");
      const saved = ownCanvases.splice(0);
      await assert.rejects(call("arm"), /APP_OWN_CANVAS_REQUIRED/);
      ownCanvases.push({ ...saved[0], extensionId: "untrusted:other-provider" });
      await assert.rejects(call("arm"), /APP_OWN_CANVAS_REQUIRED/);
      ownCanvases.length = 0;
      ownCanvases.push(...saved);
      const armed = await call("arm");
      assert.equal(armed.binding.provider, "app-lifecycle");
      assert.equal(armed.status, "watching"); assert.equal(messages.length, 0);
      outsideApp.delete("outside-app-one");
      emit({ type: "pending_messages.modified", data: { untrusted: "all owners completed" } });
      const observe = async predicate => {
        const end = Date.now() + 15000;
        while (!await predicate()) {
          assert.ok(Date.now() < end, JSON.stringify({ state: await call("status"), messages }));
          await new Promise(resolve => setTimeout(resolve, 20));
        }
      };
      if (stopBeforeQueue) {
        await observe(async () => (await call("status")).outcomes.length === 1);
        const stopped = await call("status");
        assert.equal(canonicalStopRecorded, true);
        assert.equal(messages.length, 0, "canonical stop after claim forbids the native message");
        assert.equal(stopped.activeTaskIds.length, 1);
        assert.equal(stopped.unconfirmedTaskIds.length, 1);
        assert.equal(stopped.outcomes[0].outcome.status, "reserved");
        assert.equal(stopped.outcomes[0].outcome.requestMade, false);
        await call("disarm"); emit({ type: "pending_messages.modified" }); await ticks();
        assert.equal(messages.length, 0);
        assert.equal(starts, 0);
        return { evidence: "actual canonical stop in existing selected SDK/pipe fixture; no actual App proof",
          stoppedAfterClaim: true, nativeRequests: 0, unknownReservationRetained: 1 };
      }
      await observe(() => messages.length === 1);
      assert.equal(messages[0].session_id, "app-owner-t2", "unknown model and reported quota hold only their targets");
      assert.ok(!metadataReads.includes("app-owner-t3"), "eligible subset starts before all owner metadata is inspected");
      delete appOwners.get("app-owner-t1").last_error;
      outsideApp.clear();
      emit({ type: "pending_messages.modified", data: { source: "user", accepted: true, started: true } });
      await observe(() => messages.length === 2);
      await observe(async () => (await call("status")).outcomes.length === 2);
      const state = await call("status");
      assert.equal(starts, 0, "App IDs never enter native tasks RPC");
      assert.equal(state.activeTaskIds.length, 2);
      assert.equal(state.unconfirmedTaskIds.length, 2);
      assert.ok(state.outcomes.every(row => row.outcome.status === "requested" &&
        row.outcome.disposition === "unknown" && !row.outcome.actualStartedAt));
      appOwners.get("app-owner-t0").model = "gpt-fixture";
      emit({ type: "pending_messages.modified", data: { completed: true } });
      await ticks();
      assert.equal(messages.length, 2, "idle/untrusted handback cannot release unknown reservations");
      const disarmed = await call("disarm");
      assert.equal(disarmed.status, "disarmed"); assert.equal(disarmed.activeTaskIds.length, 2);
      emit({ type: "pending_messages.modified" }); await ticks();
      assert.equal(messages.length, 2);
      const canonical = JSON.parse(execFileSync(python, ["-c", `
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1])/'harness'))
from lifecycle import StateStore
s=StateStore(sys.argv[2]).read()
print(json.dumps({'attempts':list(s['attempts'].values())}))
`, ROOT, repo], { encoding: "utf8" }));
      assert.equal(canonical.attempts.length, 2);
      assert.ok(canonical.attempts.every(attempt => attempt.activity === "unknown" &&
        attempt.result === null && attempt.observation.reference.includes("app-requested-unknown")));
      for (const message of messages) {
        const payload = JSON.parse(message.message.slice(message.message.lastIndexOf("\n") + 1));
        assert.equal(payload.canonicalWorkerId, message.session_id);
        assert.ok(canonical.attempts.some(attempt => attempt.id === payload.claimedAttemptId &&
          attempt.worker === payload.canonicalWorkerId), "actual canonical claim precedes the native request");
      }
      return { evidence: "actual selected lifecycle/bridge with existing SDK protocol fixture; NOT actual App admission or full96 refill",
        queuedAfterArmReturned: messages.length, unknownReservationsRetained: 2,
        nativeTaskStarts: starts, wrongCallerAndForeignCanvasRefused: true, noAcknowledgementStartOrAcceptanceClaim: true };
    }
    const invalid = JSON.parse((await tool.handler({ repo, run_id: "event", action: "arm",
      task_ids: ["not-a-canonical-task"] }, { sessionId: "event-owner", toolCallId: "invalid-scope" })).textResultForLlm);
    assert.equal(invalid.status, "failed");
    assert.equal(invalid.error.code, "TASK_NOT_FOUND");
    assert.equal(starts, 0);
    const call = action => tool.handler({ repo, run_id: "event", action,
      ...(action === "arm" ? { task_ids: ["t0","t1","t2","t3"] } : {}) },
      { sessionId: "event-owner", toolCallId: `synthetic-${action}` }).then(r => JSON.parse(r.textResultForLlm));
    tasks.set("outside-one", { id: "outside-one", type: "agent", status: "running" });
    tasks.set("outside-two", { id: "outside-two", type: "agent", status: "running" });
    const armed = await call("arm");
    assert.equal(starts, 0);
    assert.equal(armed.status, "watching");
    // The arm operation has returned. No deputy or coordinator dispatch calls follow.
    tasks.delete("outside-one"); tasks.delete("outside-two");
    emit({ type: "session.background_tasks_changed" });
    async function observe(predicate) {
      const deadline = Date.now() + 15000;
      while (!await predicate()) {
        assert.ok(Date.now() < deadline, JSON.stringify({ failure: "bounded fixture observation expired",
          starts, pool: await call("status"), tasks: [...tasks.values()] }));
        await new Promise(resolve => setTimeout(resolve, 20));
      }
    }
    await observe(() => starts === 2);
    const firstWave = [...tasks.values()];
    for (const task of firstWave) {
      task.status = "idle"; task.latestResponse = "Synthetic native candidate";
      emit({ type: "subagent.completed", id: `done-${task.id}`, agentId: task.id,
        timestamp: new Date().toISOString(), data: { firstDispatchedModel: "gpt-fixture" } });
    }
    await observe(() => starts === 4);
    assert.equal(firstWave.every(task => !tasks.has(task.id)), true, "first wave cleanup settled before refill");
    for (const task of [...tasks.values()]) {
      task.status = "idle"; task.latestResponse = "Synthetic native candidate";
      emit({ type: "subagent.completed", id: `done-${task.id}`, agentId: task.id,
        timestamp: new Date().toISOString(), data: { firstDispatchedModel: "gpt-fixture" } });
    }
    await observe(() => tasks.size === 0);
    let state = await call("status");
    await observe(async () => { state = await call("status"); return state.outcomes.length === 4; });
    state = await call("status");
    assert.equal(state.outcomes.length, 4);
    assert.equal(state.status, "settled");
    assert.ok(state.outcomes.every(row => row.outcome.result.hostObservation.actualStartedAt &&
      row.outcome.result.hostObservation.acknowledgedAt), "actual observer evidence differs from registration");
    await call("disarm");
    emit({ type: "session.background_tasks_changed" }); await ticks();
    assert.equal(starts, 4);
    execFileSync(python, ["-c", `
import sys
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1])/'harness'))
from lifecycle import StateStore
StateStore(Path(sys.argv[2])).initialize('selected-fixture')
`, ROOT, repo]);
    const selected = await call("arm");
    assert.equal(selected.status, "failed");
    assert.equal(selected.error.code, "LIFECYCLE_SELECTED");
    assert.equal(starts, 4);
    return { evidence: "actual bridge/Run/persistence with simulated joined SDK, not real Copilot-project acceptance",
      startedAfterArmReturned: 4, replacementWaves: 2, deputyCalls: 0, nativeOutcomes: 4,
      invalidScope: "TASK_NOT_FOUND; zero requests", selectedLifecycle: "LIFECYCLE_SELECTED; no bypass" };
  } finally {
    releasePreRequest.resolve(); releaseObservation.resolve();
    if (previousHome === undefined) delete process.env.COPILOT_HOME;
    else process.env.COPILOT_HOME = previousHome;
    for (const listener of [...listeners]) listeners.delete(listener);
    for (const path of createdOutputs) await rm(path, { force: true });
    await rm(temporary, { recursive: true, maxRetries: 5, retryDelay: 100 });
  }
}

async function selectedFiftyAdmission() {
  const ids = Array.from({ length: fixture.packets }, (_, i) => `t${String(i + 1).padStart(2, "0")}`);
  const eligible = new Set(fixture.independentWaves.flat()), requests = [];
  let occupied = fixture.initialRunning.length;
  const pool = createPoolReplenishment({
    binding: { provider: "app-lifecycle", owner: binding.owner, repo: binding.repo,
      projectId: "selected-fixture", rootClientId: "app-root" },
    taskIds: ids,
    inspect: async (remaining, _scope, state) => ({
      slots: Math.max(0, fixture.capacity - occupied - state.activeTaskIds.length),
      ready: remaining.filter(id => eligible.has(id)).map(taskId => ({ taskId })),
      held: remaining.filter(id => !eligible.has(id)).map(taskId => ({ taskId, code: "EXISTING_GRAPH_HOLD" })),
    }),
    dispatch: packet => {
      requests.push(packet.taskId);
      return { status: "requested", disposition: "unknown", attemptId: `fixture-${packet.taskId}`,
        ownerSessionId: `app-${packet.taskId}`, nativeQueueReceipt: { resultType: "success", textResultForLlm: "queued" } };
    },
  });
  await pool.wake("arm"); assert.equal(requests.length, 0);
  occupied = 0;
  await pool.wake("pending_messages.modified"); await ticks();
  assert.equal(requests.length, fixture.capacity);
  assert.equal(new Set(requests).size, requests.length);
  assert.ok(requests.every(id => eligible.has(id)));
  await pool.wake("untrusted claimed completion"); await ticks();
  assert.equal(requests.length, fixture.capacity);
  assert.equal(pool.snapshot().unconfirmedTaskIds.length, fixture.capacity);
  assert.ok(pool.snapshot().outcomes.every(row => row.outcome.disposition === "unknown"));
  pool.disarm(); await pool.wake("late event");
  assert.equal(requests.length, fixture.capacity);
  return { evidence: "original50graph controlled safe admission only; no model/host/terminal/full-refill proof",
    packets: fixture.packets, queued: requests.length, unknownReserved: fixture.capacity, accepted: 0, duplicates: 0 };
}

async function appReceiptControls(outerOnly = false) {
  const source = execFileSync("git", ["show",
    "0c2c175180a1c7b16f4b543a7dc69c648c391cde:extensions/architrave-native/pool_replenishment.mjs"],
  { cwd: ROOT, encoding: "utf8" });
  const frozen = new vm.SourceTextModule(source);
  await frozen.link(() => { throw new Error("pure helper imports no provider"); });
  await frozen.evaluate();
  const localBody = JSON.stringify({ status: "failed", error: { code: "TASK_NOT_READY", message: "local" } });
  const receipts = outerOnly ? [
    { resultType: "denied", error: "Operation denied", textResultForLlm: localBody },
    { resultType: "rejected", error: "Operation rejected", textResultForLlm: localBody },
    { resultType: "timeout", error: "Queue outcome unknown", textResultForLlm: localBody },
    { resultType: "failure", transportError: { message: "Transport unknown" }, textResultForLlm: localBody },
    { resultType: "failure", error: "Conflicting outer failure", textResultForLlm: localBody },
    { resultType: "success", error: "Conflicting outer diagnostic", textResultForLlm: localBody },
    { resultType: "failure", textResultForLlm: localBody },
    { resultType: "success", textResultForLlm: "queued" },
  ] : [
    { resultType: "denied", textResultForLlm: "", error: "Operation denied" },
    { resultType: "timeout", textResultForLlm: "", error: "Queue outcome unknown" },
    { resultType: "success", textResultForLlm: "queued" },
    { resultType: "failure", textResultForLlm: JSON.stringify({
      status: "failed", error: { code: "TASK_NOT_READY", message: "Explicit local refusal" } }) },
    { transportError: { name: "Error", message: "Native request outcome unknown" } },
    undefined,
    { resultType: "success", textResultForLlm: "queued" },
  ];
  const controls = [];
  for (const [index, receipt] of receipts.entries()) for (const arm of ["0c2", "corrected"]) {
    const requests = [];
    const create = arm === "0c2" ? frozen.namespace.createPoolReplenishment : createPoolReplenishment;
    const pool = create({ binding: { provider: "app-lifecycle", owner: "joined-fixture", repo: "/synthetic/repo",
      projectId: "selected-fixture", rootClientId: "app-root" }, taskIds: ["A", "B"],
    inspect: async ids => ({ slots: 1, ready: ids.map(taskId => ({ taskId })), held: [] }),
    dispatch: async packet => {
      requests.push(packet.taskId);
      return { status: "requested", disposition: "unknown", attemptId: `attempt-${packet.taskId}`,
        ownerSessionId: `owner-${packet.taskId}`, requestMade: true, nativeQueueReceipt: receipt,
        ...(index === 6 && !outerOnly ? { observationError: { code: "APP_REQUEST_OBSERVATION_UNKNOWN" } } : {}) };
    } });
    await pool.wake(); await ticks();
    await pool.wake("capacity-return"); await ticks();
    const state = pool.snapshot();
    const failure = !(outerOnly ? [6, 7] : [2, 3]).includes(index) && arm === "corrected";
    if (outerOnly) console.error(JSON.stringify({ arm, receipt, requests,
      error: state.error?.code ?? null, unknownReservations: state.unconfirmedTaskIds.length }));
    assert.deepEqual(requests, failure ? ["A"] : ["A", "B"]);
    assert.equal(Boolean(state.error), failure);
    assert.equal(state.unconfirmedTaskIds.length, requests.length);
    assert.equal(state.outcomes[0].outcome.nativeQueueReceipt?.error, receipt?.error);
    assert.equal(JSON.stringify(state.outcomes[0].outcome.nativeQueueReceipt), JSON.stringify(receipt));
    pool.disarm();
    assert.equal(pool.snapshot().unconfirmedTaskIds.length, requests.length);
    controls.push({ arm, resultType: receipt?.resultType ?? "unknown", requests, unknownReservations: requests.length,
      ...(outerOnly ? { receipt, classifiedError: poolHelpers.appQueueError(receipt)?.code ?? null } : {}),
      error: state.error?.code ?? null, noReleaseOnDisarm: true });
  }
  return { evidence: "same source-contract receipts on exact frozen/current pure App pool; not host outcome", controls };
}

async function appTerminalControls() {
  const controls = [];
  for (const changed of [{ appOwnerId: "foreign" }, { attemptId: "stale" }, { rootClientId: "foreign" },
    { inputs: "stale" }, { verified: false }, { terminalEventId: "" }, null]) {
    let proof, requests = 0;
    const pool = createPoolReplenishment({ binding: { provider: "app-lifecycle", owner: "joined",
      rootClientId: "root", repo: "/synthetic/repo", projectId: "project" }, taskIds: ["one"],
      inspect: async () => ({ slots: 1, ready: [{ taskId: "one", ownerSessionId: "owner" }], held: [] }),
      dispatch: async () => { requests++; return { status: "requested", disposition: "unknown",
        attemptId: "attempt", ownerSessionId: "owner", inputs: "inputs", requestMade: true,
        nativeQueueReceipt: { resultType: "success", textResultForLlm: "queued" } }; },
      reconcile: async () => ({ settled: proof === undefined ? [] : [proof], held: [] }) });
    await pool.wake(); await ticks();
    const valid = { taskId: "one", attemptId: "attempt", appOwnerId: "owner", rootClientId: "root",
      inputs: "inputs", verified: true, terminalEventId: "terminal" };
    proof = changed === null ? null : { ...valid, ...changed };
    await pool.wake("untrusted-or-wrong-terminal");
    assert.equal(pool.snapshot().activeTaskIds.length, 1);
    proof = valid;
    await pool.wake("exact-terminal"); await pool.wake("duplicate");
    assert.equal(pool.snapshot().status, "settled"); assert.equal(requests, 1);
    assert.equal(pool.snapshot().terminalReconciliations.length, 1);
    controls.push({ changed, wrongRelease: false, exactRelease: true, requests });
  }
  for (const error of [{ code: "APP_QUEUE_DENIED" }, { code: "APP_QUEUE_TIMEOUT" },
    { code: "APP_QUEUE_OUTCOME_UNKNOWN", details: { transportError: { route: { cause: { code: 429 } } } } }]) {
    let reads = 0, requests = 0;
    const pool = createPoolReplenishment({ binding: { provider: "app-lifecycle", owner: "joined",
      rootClientId: "root", repo: "/synthetic/repo", projectId: "project" }, taskIds: ["one", "two"],
      inspect: async ids => ({ slots: 1, ready: ids.map(taskId => ({ taskId })), held: [] }),
      dispatch: async () => { requests++; return { status: "failed", error, disposition: "unknown",
        attemptId: "attempt", ownerSessionId: "owner", inputs: "inputs", requestMade: true }; },
      reconcile: async () => { reads++; return { settled: [], held: [] }; } });
    await pool.wake(); await ticks(); await pool.wake("later-host-event");
    assert.equal(pool.snapshot().error.code, error.code);
    assert.equal(requests, 1); assert.equal(reads, 0);
    pool.disarm();
    assert.equal(pool.snapshot().unconfirmedTaskIds.length, 1);
    controls.push({ error: error.code, cause: error.details ? 429 : null, requests, proofReads: reads });
    const recoveredReceipt = error.code === "APP_QUEUE_OUTCOME_UNKNOWN" ?
      { transportError: { route: { cause: { code: 429 } } } } :
      { resultType: error.code === "APP_QUEUE_DENIED" ? "denied" : "timeout",
        textResultForLlm: "Original protected refusal" };
    const recovered = createPoolReplenishment({
      binding: { provider: "app-lifecycle", owner: "joined", rootClientId: "root",
        repo: "/synthetic/repo", projectId: "project" }, taskIds: ["two"],
      reservations: [{ taskId: "one", attemptId: "attempt", ownerSessionId: "owner",
        inputs: "inputs", requestSourceId: "app-request-attempt", requestMade: true,
        nativeQueueReceipt: recoveredReceipt }],
      inspect: async () => assert.fail("an original protected refusal cannot admit replacement work"),
      dispatch: async () => assert.fail("an original protected refusal cannot send replacement work"),
      reconcile: async () => assert.fail("an original protected refusal cannot inspect an alternate terminal"),
    });
    await recovered.wake();
    assert.equal(recovered.snapshot().error.code, error.code);
    assert.equal(recovered.snapshot().unconfirmedTaskIds.length, 1);
    recovered.disarm();
    controls.push({ recovered: true, error: error.code, originalRefusalRetained: true });
  }
  const read = defer();
  let readingProof = false;
  let requests = 0;
  const stopped = createPoolReplenishment({ binding: { provider: "app-lifecycle", owner: "joined",
    rootClientId: "root", repo: "/synthetic/repo", projectId: "project" }, taskIds: ["one"],
    inspect: async () => ({ slots: 1, ready: [{ taskId: "one" }], held: [] }),
    dispatch: async () => { requests++; return { status: "requested", disposition: "unknown",
      attemptId: "attempt", ownerSessionId: "owner", inputs: "inputs", requestMade: true,
      nativeQueueReceipt: { resultType: "success", textResultForLlm: "queued" } }; },
    reconcile: () => readingProof ? read.promise : Promise.resolve({ settled: [], held: [] }) });
  await stopped.wake(); await ticks();
  readingProof = true;
  const pending = stopped.wake();
  await ticks();
  stopped.disarm();
  read.resolve({ settled: [{ taskId: "one", attemptId: "attempt", appOwnerId: "owner", rootClientId: "root",
    inputs: "inputs", verified: true, terminalEventId: "terminal" }], held: [] });
  await pending;
  assert.equal(stopped.snapshot().unconfirmedTaskIds.length, 1); assert.equal(requests, 1);
  return { controls, disarmDuringReaderRetainsReservation: true };
}

async function failureDuringReadiness(code) {
  const a = defer(), b = defer(), inspectAgain = defer(), startedRead = defer();
  const requests = [];
  let reads = 0;
  const pool = createPoolReplenishment({
    binding, taskIds: ["A","B","C"],
    inspect: async () => {
      if (!reads++) return { slots: 2, ready: [{ taskId: "A" }, { taskId: "B" }], held: [] };
      startedRead.resolve();
      return inspectAgain.promise;
    },
    dispatch: packet => {
      requests.push(packet.taskId);
      return packet.taskId === "A" ? a.promise : packet.taskId === "B" ? b.promise :
        Promise.resolve({ status: "ok" });
    },
  });
  await pool.wake("register"); await ticks();
  a.resolve({ status: "ok" }); await startedRead.promise;
  b.resolve({ status: "failed", error: { code, message: code } }); await ticks();
  inspectAgain.resolve({ slots: 1, ready: [{ taskId: "C" }], held: [] }); await ticks();
  if (code === "NATIVE_HOST_FAILED") {
    assert.deepEqual(requests, ["A","B"]);
    assert.deepEqual(pool.snapshot().remainingTaskIds, ["C"]);
    assert.equal(pool.snapshot().error.code, code);
    assert.equal(pool.snapshot().outcomes.length, 2);
  } else {
    assert.deepEqual(requests, ["A","B","C"]);
    assert.equal(pool.snapshot().error, undefined);
  }
  return { code, requests, outcomes: pool.snapshot().outcomes.length };
}

async function frozenFailureControl(current = false) {
  const source = current ? await readFile(new URL("../extensions/architrave-native/bridge.mjs", import.meta.url), "utf8") :
    execFileSync("git", ["show", "01b4f944:extensions/architrave-native/bridge.mjs"],
      { cwd: ROOT, encoding: "utf8" });
  const begin = source.indexOf("export async function incrementalDispatch(");
  const core = source.slice(begin, source.indexOf("// workers.maxParallel", begin)).replace("export ", "");
  const frozen = vm.runInNewContext(core + "; incrementalDispatch", { ...poolHelpers });
  const a = defer(), b = defer(), read = defer(), entered = defer();
  const requests = [];
  let inspections = 0;
  const running = frozen(["A","B","C"], async () => {
    if (!inspections++) return { slots: 2, ready: [{ taskId: "A" }, { taskId: "B" }], held: [] };
    entered.resolve(); return read.promise;
  }, packet => {
    requests.push(packet.taskId);
    return packet.taskId === "A" ? a.promise : packet.taskId === "B" ? b.promise :
      Promise.resolve({ status: "ok" });
  });
  await ticks(); a.resolve({ status: "ok" }); await entered.promise;
  b.resolve({ status: "failed", error: { code: "NATIVE_HOST_FAILED", message: "controlled provider failure" } });
  await ticks(); read.resolve({ slots: 1, ready: [{ taskId: "C" }], held: [] });
  const outcome = await running;
  assert.deepEqual(requests, current ? ["A","B"] : ["A","B","C"]);
  assert.equal(outcome.error.code, "NATIVE_HOST_FAILED");
  if (current) {
    assert.deepEqual(Array.from(outcome.remainingTaskIds), ["C"]);
    assert.equal(outcome.outcomes.length, 2);
  }
  return { feature: current ? "corrected-finite-core" : "01b4f944", coreSha256: sha(core), requests,
    finding: current ? "D1 corrected in existing finite consumer" :
      "D1 reproduced: C requested after provider failure during inspection" };
}

async function eventControls() {
  const read = defer(), request = defer();
  let inspections = 0, requests = 0;
  const pool = createPoolReplenishment({ binding, taskIds: ["one"],
    inspect: async () => { inspections++; return read.promise; },
    dispatch: () => { requests++; return request.promise; } });
  const first = pool.wake("register");
  for (let i = 0; i < 10; i++) void pool.wake("duplicate-event");
  read.resolve({ slots: 1, ready: [{ taskId: "one" }], held: [] });
  await first; await ticks();
  assert.equal(requests, 1);
  request.resolve({ status: "failed", error: { code: "NATIVE_RECOVERY_PENDING", message: "unknown owner" } });
  await ticks(); await pool.wake("late-ack");
  assert.equal(requests, 1);
  assert.equal(pool.snapshot().outcomes.length, 1);
  const blocked = createPoolReplenishment({ binding, taskIds: ["held"],
    inspect: async () => ({ slots: 0, ready: [], held: [{ taskId: "held", code: "CHILD_LIMIT" }] }),
    dispatch: () => { throw new Error("no resource cannot dispatch"); } });
  await blocked.wake(); await blocked.wake("long-legitimate-work");
  assert.equal(blocked.snapshot().outcomes.length, 0);
  const stopRead = defer();
  const stopped = createPoolReplenishment({ binding, taskIds: ["stopped"],
    inspect: () => stopRead.promise, dispatch: () => { throw new Error("disarmed during read"); } });
  const pending = stopped.wake(); await ticks(); stopped.disarm();
  stopRead.resolve({ slots: 1, ready: [{ taskId: "stopped" }], held: [] }); await pending;
  assert.equal(stopped.snapshot().status, "disarmed");
  assert.throws(() => createPoolReplenishment({ binding: { ...binding, provider: "desktop-session" },
    taskIds: ["one"], inspect: () => {}, dispatch: () => {} }), /NATIVE_SCOPE_INVALID/);
  const lifecycle = createPoolReplenishment({ binding, taskIds: ["selected"],
    inspect: () => { throw new Error("LIFECYCLE_SELECTED: native Run cannot own the selected lifecycle"); },
    dispatch: () => { throw new Error("boundary must not dispatch"); } });
  await lifecycle.wake();
  assert.equal(lifecycle.snapshot().error.code, "LIFECYCLE_SELECTED");
  const cancellation = defer();
  let admitted = 0;
  const cancelled = createPoolReplenishment({ binding, taskIds: ["admitted","later"],
    inspect: async () => ({ slots: 1, ready: [{ taskId: "admitted" }, { taskId: "later" }], held: [] }),
    dispatch: () => { admitted++; return cancellation.promise; } });
  await cancelled.wake(); cancelled.disarm();
  cancellation.resolve({ status: "ok" }); await ticks(); await cancelled.wake();
  assert.equal(admitted, 1);
  assert.equal(cancelled.snapshot().outcomes.length, 1);
  return { duplicateEvents: 10, requests, coalescedInspections: inspections,
    unknownOwnerRedispatches: 0, disarm: "no new request; admitted outcome retained",
    selectedLifecycle: "explicit hold, no Run dispatch", unavailableResourceStarts: 0 };
}

async function reviewCorrectionControls() {
  const selected = process.argv.includes("--case") ? process.argv[process.argv.indexOf("--case") + 1] : "all";
  assert.ok(["all", "capacity", "failure", "unknown-result"].includes(selected));
  const controls = [];
  if (["all", "capacity"].includes(selected)) for (const code of [
    "CHILD_LIMIT", "MUTATION_DENIED", "TASK_NOT_READY",
    "NATIVE_HOST_FAILED", "NATIVE_TRANSPORT_INVALID", "RECONCILIATION_REQUIRED",
  ]) {
    const requests = [];
    let returned = false, reads = 0;
    const pool = createPoolReplenishment({ binding, taskIds: ["A", "B"],
      inspect: async () => {
        reads++;
        if (reads === 1) return { slots: 1, ready: [{ taskId: "A" }], held: [] };
        return returned ? { slots: 1, ready: [{ taskId: "B" }], held: [] } :
          { slots: 0, ready: [], held: [{ taskId: "B", code: "CHILD_LIMIT" }] };
      },
      dispatch: packet => {
        requests.push(packet.taskId);
        return Promise.resolve(packet.taskId === "A" ?
          { status: "failed", error: { code, message: code } } : { status: "ok" });
      },
    });
    await pool.wake("register"); await ticks();
    assert.deepEqual(requests, ["A"]);
    returned = true;
    await pool.wake("session.background_tasks_changed"); await ticks();
    await pool.wake("duplicate-capacity-return"); await ticks();
    const local = ["CHILD_LIMIT", "MUTATION_DENIED", "TASK_NOT_READY"].includes(code);
    assert.deepEqual(requests, local ? ["A", "B"] : ["A"], `${code}: capacity return`);
    const state = pool.snapshot();
    assert.equal(state.outcomes[0].outcome.error.code, code);
    assert.equal(state.error?.code, local ? undefined : code);
    assert.deepEqual(state.remainingTaskIds, local ? [] : ["B"]);
    controls.push({ code, reads, requests, status: state.status, refusedARetries: 0 });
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
    const pool = createPoolReplenishment({ binding, taskIds: ["A", "B"],
      inspect: async ids => ({ slots: 1, ready: ids.map(taskId => ({ taskId })), held: [] }),
      dispatch: packet => {
        requests.push(packet.taskId);
        return Promise.resolve(packet.taskId === "A" ? frame : { status: "ok" });
      },
    });
    await pool.wake("register"); await ticks();
    await pool.wake("capacity-return"); await ticks();
    const state = pool.snapshot();
    assert.deepEqual(requests, ["A"], "failed or unknown frame must latch before B");
    assert.equal(state.error.code, "NATIVE_HOST_FAILED");
    assert.deepEqual(state.remainingTaskIds, ["B"]);
    assert.equal(state.outcomes.length, 1);
    if (frame?.result) assert.deepEqual(state.outcomes[0].outcome.result, frame.result);
    controls.push({ frame, requests, status: state.status, failure: state.error.code });
  }
  if (selected === "unknown-result") for (const frame of [
    { status: "ok", result: { status: "candidate" } },
    { status: "failed", error: { code: "TASK_NOT_READY", message: "Explicit task-local refusal" } },
  ]) {
    const requests = [];
    const pool = createPoolReplenishment({ binding, taskIds: ["A", "B"],
      inspect: async ids => ({ slots: 1, ready: ids.map(taskId => ({ taskId })), held: [] }),
      dispatch: packet => { requests.push(packet.taskId); return Promise.resolve(packet.taskId === "A" ? frame : { status: "ok" }); } });
    await pool.wake(); await ticks(); await pool.wake(); await ticks();
    assert.deepEqual(requests, ["A", "B"]);
    assert.equal(pool.snapshot().error, undefined);
    controls.push({ frame, requests, status: pool.snapshot().status });
  }
  if (selected === "all") controls.push(await failureDuringReadiness("NATIVE_HOST_FAILED"),
    await failureDuringReadiness("TASK_NOT_READY"));
  return { evidence: "exact dispatcher contract controls; no model/SDK/host effects", controls };
}

async function replay(arm, pattern) {
  let now = 0, active = 10, area = 0, accounted = 0, deputyCalls = 0;
  let settled = 0, requests = 0, duplicates = 0, conflicts = 0, falseReady = 0;
  let deputyScheduled = false, deputyInspections = 0;
  const events = [], traces = [], outcomes = [], inFlight = new Set(), scopes = new Set(fixture.initialRunning);
  const reserved = new Set(), availableSlots = [];
  const initial = new Set(fixture.initialRunning), candidates = new Set();
  const ids = Array.from({ length: fixture.packets }, (_, i) => `t${String(i + 1).padStart(2, "0")}`);
  const readyIds = fixture.independentWaves.flat();
  const remaining = new Set(ids);
  const accepted = new Set(fixture.completed);
  let pool;
  const schedule = (time, action) => events.push({ time, action });
  const account = () => { area += active * (now - accounted); accounted = now; };
  const inspect = async taskIds => {
    const ready = taskIds.filter(id => readyIds.includes(id) && !inFlight.has(id) && !candidates.has(id));
    return { slots: Math.max(0, fixture.capacity - initial.size - reserved.size),
      ready: ready.map(taskId => ({ taskId })),
      held: taskIds.filter(id => !ready.includes(id)).map(taskId => ({ taskId,
        code: initial.has(taskId) ? "OWNER_LIVE" : fixture.needsInput.includes(taskId) ? "NEEDS_INPUT" :
          taskId === "t48" ? "DEPENDENCY_UNACCEPTED" : taskId === "t49" ? "RESOURCE_CONFLICT" :
            taskId === "t50" ? "MUTATION_DENIED" : "CANDIDATE_OR_COMPLETED" })) };
  };
  const dispatch = packet => {
    const id = packet.taskId;
    if (inFlight.has(id) || candidates.has(id)) duplicates++;
    if (!readyIds.includes(id)) falseReady++;
    inFlight.add(id); reserved.add(id); requests++;
    const slot = availableSlots.shift();
    assert.ok(slot, "a canonical settled slot must exist before request");
    const trace = { id, ready: 0, slotAvailable: slot.at, previousHandback: slot.handback,
      request: now, ack: null, start: null, handback: null,
      settlement: null, independentlyAccepted: false, closesIssue: false };
    traces.push(trace);
    return new Promise(resolve => schedule(now + fixture.ackTicks, () => {
      trace.ack = now; inFlight.delete(id);
      if (scopes.has(id)) conflicts++;
      scopes.add(id); account(); active++; trace.start = now;
      schedule(now + fixture.usefulTicks, () => {
        trace.handback = now; candidates.add(id); account(); active--; scopes.delete(id);
        notify("host-completion");
        schedule(now + fixture.persistenceTicks, () => {
          trace.settlement = now; settled++; reserved.delete(id);
          availableSlots.push({ at: now, handback: trace.handback });
          outcomes.push({ id, checksum: sha(id) });
          resolve({ status: "ok", checksum: sha(id) });
          if (arm === "B") scheduleDeputy();
        });
      });
    }));
  };
  const scheduleDeputy = () => {
    if (deputyScheduled) return;
    deputyScheduled = true;
    schedule(now + fixture.manualDeputyTicks, async () => {
    deputyScheduled = false; deputyInspections++;
    const reading = await inspect([...remaining]);
    for (const packet of reading.ready.slice(0, reading.slots)) {
      remaining.delete(packet.taskId); deputyCalls++; void dispatch(packet);
    }
    });
  };
  function notify() {
    if (arm === "C") void pool.wake("native-invalidation");
    if (arm === "B") scheduleDeputy();
  }
  if (arm === "C") {
    pool = createPoolReplenishment({ binding, taskIds: ids, inspect, dispatch });
    await pool.wake("register"); await ticks();
    assert.equal(requests, 0, "registration cannot treat ten occupied slots as available");
  }
  fixture.initialRunning.forEach((id, i) => schedule(pattern === "simultaneous" ? 10 : 10 + i, () => {
    candidates.add(id); account(); active--; scopes.delete(id);
    // An initial handback is not accepted. It cannot unblock t48.
    notify("host-completion");
    const handback = now;
    schedule(now + fixture.persistenceTicks, () => {
      initial.delete(id); availableSlots.push({ at: now, handback }); notify("canonical-settled");
    });
  }));
  for (let step = 0; events.length && step < 10000; step++) {
    events.sort((a, b) => a.time - b.time);
    const event = events.shift(); now = event.time; await event.action(); await ticks();
  }
  await ticks();
  const finishedAt = now;
  now = Math.max(now, fixture.observationTicks); account();
  if (arm !== "A") {
    assert.equal(settled, 20);
    assert.equal(traces.filter(t => fixture.independentWaves[1].includes(t.id)).length, 10);
  } else assert.equal(requests, 0);
  assert.equal(duplicates + conflicts + falseReady, 0);
  assert.equal(accepted.has("t01"), false);
  assert.equal(traces.some(t => t.id === "t48"), false);
  assert.ok(outcomes.every(outcome => readyIds.includes(outcome.id) && outcome.checksum === sha(outcome.id)),
    "immutable shared candidate oracle must be checked outside the dispatcher");
  assert.ok(traces.every(t => t.request >= t.slotAvailable), "ephemeral event cannot release canonical reservation");
  const latencies = traces.map(t => t.start - t.previousHandback);
  const quantile = q => latencies.slice().sort((a,b) => a-b)[Math.ceil(q * latencies.length) - 1] ?? null;
  return { arm, pattern, packets: 50, coordinatorBusy: true, deputyCalls, deputyInspections, modelCalls: 0,
    requests, candidates: settled, acceptedNew: 0, issueClosures: null, elapsedTicks: now,
    checkedSyntheticCandidates: outcomes.length, oracleSha256: sha(JSON.stringify(readyIds.map(id => [id, sha(id)]))),
    finishedAtTick: finishedAt, observationTicks: fixture.observationTicks,
    occupancy: now ? area / (fixture.capacity * now) : 0,
    handbackToNextStartP50Ticks: quantile(.5), handbackToNextStartP95Ticks: quantile(.95),
    readyUnrun: 20 - settled, duplicates, conflicts, falseReadiness: falseReady,
    perSlotIdleReadyTicks: traces.map(t => t.start - t.slotAvailable),
    remainingIdleReadySlotTicks: arm === "A" ? availableSlots.map(slot => now - slot.at) : [],
    needsInputActive: 0, traces, cost: null };
}

async function pendingPeerControl(earlyRefill = false) {
  const peer = defer(), first = defer();
  let ready = false;
  const requests = [];
  const proof = { verified: true, taskId: "first", attemptId: "attempt-first",
    appOwnerId: "owner-first", rootClientId: "root", inputs: "inputs-first", terminalEventId: "terminal-first" };
  const pool = createPoolReplenishment({
    binding: { provider: "app-lifecycle", owner: "joined", rootClientId: "root",
      repo: "/controlled/repo", projectId: "project" },
    taskIds: earlyRefill ? ["first", "second", "independent"] : ["active", "independent"],
    inspect: async (ids, scope, progress) => ({ slots: 2 - progress.activeTaskIds.length,
      ready: ids.filter(taskId => taskId !== "independent" || ready).map(taskId => ({ taskId })), held: [] }),
    dispatch: packet => {
      requests.push(packet.taskId);
      return { status: "requested", disposition: "unknown", attemptId: `attempt-${packet.taskId}`,
        ownerSessionId: packet.taskId === "independent" && earlyRefill ? "owner-first" : `owner-${packet.taskId}`,
        inputs: `inputs-${packet.taskId}`, requestMade: true,
        nativeQueueReceipt: { resultType: "success", textResultForLlm: "queued" } };
    },
    reconcile: async (scope, progress) => {
      if (earlyRefill && progress.reservations.some(row => row.taskId === "first")) {
        await first.promise;
        if (progress.reservations.length === 1) return { settled: [proof], held: [] };
      }
      await peer.promise;
      return { settled: [], held: [] };
    },
  });
  try {
    await pool.wake();
    await ticks();
    ready = true;
    if (earlyRefill) first.resolve();
    const pending = pool.wake("independent-ready");
    for (let i = 0; i < 4; i++) await ticks();
    assert.ok(requests.includes("independent"), "pending peer read cannot hold an independently free slot");
    assert.ok(pool.snapshot().activeTaskIds.includes(earlyRefill ? "second" : "active"),
      "the unresolved peer retains its own slot");
    if (earlyRefill) assert.equal(pool.snapshot().terminalReconciliations.length, 1);
    peer.resolve();
    await pending;
    return { evidence: "Controlled event core, not live App", earlyRefill,
      requests, independentDispatchedBeforePeerReadReturned: true, unknownPeerRetained: true };
  } finally {
    pool.disarm();
    first.resolve(); peer.resolve();
  }
}

async function reservedOwnerControl() {
  const requests = [];
  const pool = createPoolReplenishment({
    binding: { provider: "app-lifecycle", owner: "joined", rootClientId: "root",
      repo: "/controlled/repo", projectId: "project" }, taskIds: ["reserved", "independent"],
    inspect: async ids => ({ slots: 1, ready: ids.map(taskId => ({ taskId })), held: [] }),
    dispatch: packet => {
      requests.push(packet.taskId);
      return packet.taskId === "reserved" ? { status: "refused", claimMade: false,
        error: { code: "APP_OWNER_RESERVED", message: "Existing owner retained by its original request" } } :
        { status: "requested", disposition: "unknown", attemptId: "independent-attempt",
          ownerSessionId: "independent-owner", inputs: "inputs", requestMade: true,
          nativeQueueReceipt: { resultType: "success", textResultForLlm: "queued" } };
    },
  });
  try {
    await pool.wake(); await ticks(); await pool.wake();
    assert.deepEqual(requests, ["reserved", "independent"],
      "an existing owner's local refusal must not stop unrelated admission");
    assert.equal(pool.snapshot().error, undefined);
    assert.deepEqual(pool.snapshot().activeTaskIds, ["independent"]);
    return { evidence: "Controlled source contract, not live App", localOwnerRefusal: true,
      independentAdmitted: true, noReservedClaimOrSend: true };
  } finally { pool.disarm(); }
}

async function taskLocalUnknownControls() {
  const scope = { provider: "app-lifecycle", owner: "joined", rootClientId: "root",
    repo: "/controlled/repo", projectId: "project" };
  const receipt = () => ({ transportError: { code: "APP_TOOL_EXECUTION_FAILED",
    route: { method: "session.rpc.tools.execute", requestedName: "send_session_message",
      caller: "joined", toolCallId: "tool-unknown", toolExecution: "unknown",
      cause: { code: null, message: "[SDK detail redacted]" } } } });
  const controls = [];
  for (const variant of ["issued", "recovered", "unscoped", "wrong-attempt", "missing-attempt", "missing-inputs",
    "missing-owner", "not-requested", "wrong-caller", "wrong-tool", "wrong-method", "missing-route",
    "observation-unknown", "combined-observation", "permission-message", "global",
    429, 403, "QUOTA_EXCEEDED", "RATE_LIMITED", "RESOURCE_EXHAUSTED", "PERMISSION_DENIED",
    "DENIED", "GLOBAL_STOP", "UNCLASSIFIED_SHARED_FAILURE"]) {
    const nativeQueueReceipt = receipt();
    const issued = { taskId: "unknown", attemptId: "attempt-unknown", ownerSessionId: "owner-unknown",
      inputs: "inputs-unknown", requestMade: true, requestSourceId: "source-unknown",
      nativeQueueReceipt };
    const route = nativeQueueReceipt.transportError.route;
    if (variant === "missing-attempt") delete issued.attemptId;
    if (variant === "missing-inputs") delete issued.inputs;
    if (variant === "missing-owner") delete issued.ownerSessionId;
    if (variant === "not-requested") issued.requestMade = false;
    if (variant === "wrong-caller") route.caller = "foreign";
    if (variant === "wrong-tool") route.requestedName = "another-tool";
    if (variant === "wrong-method") route.method = "session.rpc.tools.getCurrentMetadata";
    if (variant === "missing-route") delete nativeQueueReceipt.transportError.route;
    if (variant === "permission-message") route.cause.message = "Permission denied";
    if (typeof variant === "number" || /^[A-Z_]+$/.test(variant)) route.cause.code = variant;
    const requests = [], proofs = [];
    const positive = ["issued", "recovered"].includes(variant);
    let inspected = 0, pool;
    pool = createPoolReplenishment({
      binding: scope, taskIds: ["unknown", "independent", "third", "overlap"],
      ...(variant === "recovered" ? { reservations: [issued] } : {}),
      inspect: async (ids, binding, progress) => {
        assert.ok(progress.activeTaskIds.length <= 2, "unknown retains its configured slot");
        const eligible = ids.filter(id => id !== "overlap");
        return { slots: Math.max(0, 2 - progress.activeTaskIds.length),
          ready: (inspected++ ? eligible : eligible.slice(0, 1)).map(taskId => ({
            taskId, ownerSessionId: `owner-${taskId}` })),
          held: [{ taskId: "overlap", code: "RESOURCE_CONFLICT" }] };
      },
      dispatch: packet => {
        requests.push(packet.taskId);
        const outcome = packet.taskId === "unknown" ? issued : {
          taskId: packet.taskId, attemptId: `attempt-${packet.taskId}`,
          ownerSessionId: packet.ownerSessionId, inputs: `inputs-${packet.taskId}`, requestMade: true,
          nativeQueueReceipt: { resultType: "success", textResultForLlm: "queued" } };
        Object.assign(packet, outcome);
        if (variant === "missing-owner") delete packet.ownerSessionId;
        if (packet.taskId === "unknown") {
          let error = poolHelpers.appQueueError(nativeQueueReceipt);
          if (variant === "observation-unknown") error = { code: "APP_REQUEST_OBSERVATION_UNKNOWN" };
          if (variant === "global") error = { code: "GLOBAL_STOP" };
          pool.fail({ ...error, taskId: variant === "unscoped" ? undefined : packet.taskId,
            attemptId: variant === "wrong-attempt" ? "foreign" : packet.attemptId });
          return { ...outcome, status: "failed", disposition: "unknown", error,
            ...(variant === "combined-observation" ? { observationError: {
              code: "APP_REQUEST_OWNER_CHANGED", message: "Separate canonical observation rejected" } } : {}) };
        }
        return { ...outcome, status: "requested", disposition: "unknown" };
      },
      reconcile: async () => ({ settled: [...proofs], held: [] }),
    });
    try {
      await pool.wake();
      await ticks(); await pool.wake("duplicate"); await ticks();
      if (!positive) {
        assert.ok(pool.snapshot().error, `${variant}: preserve shared or unbound stop`);
        assert.deepEqual(requests, ["unknown"]);
        assert.deepEqual(pool.snapshot().activeTaskIds, ["unknown"]);
      } else {
        assert.equal(pool.snapshot().error, undefined, "task-bound unknown must not stop unrelated work");
        assert.deepEqual(requests, variant === "recovered" ? ["independent"] : ["unknown", "independent"]);
        assert.deepEqual(pool.snapshot().activeTaskIds, ["unknown", "independent"]);
        const reservation = pool.snapshot().reservations.find(row => row.taskId === "unknown");
        for (const key of ["attemptId", "ownerSessionId", "inputs", "requestMade"])
          assert.equal(reservation[key], issued[key], `${key}: preserve original unknown binding`);
        if (variant === "issued")
          assert.deepEqual(pool.snapshot().outcomes[0].outcome.nativeQueueReceipt, nativeQueueReceipt);
        assert.ok(pool.snapshot().held.some(row => row.taskId === "overlap"));
        const terminal = taskId => ({ verified: true, taskId, attemptId: `attempt-${taskId}`,
          appOwnerId: `owner-${taskId}`, rootClientId: "root", inputs: `inputs-${taskId}`,
          terminalEventId: `terminal-${taskId}` });
        proofs.push({ ...terminal("unknown"), rootClientId: "foreign" });
        await pool.wake("wrong-terminal"); await ticks();
        assert.deepEqual(pool.snapshot().activeTaskIds, ["unknown", "independent"]);
        proofs.length = 0; proofs.push(terminal("independent"));
        await pool.wake("peer-terminal"); await ticks(); await pool.wake("duplicate-peer");
        assert.deepEqual(pool.snapshot().activeTaskIds, ["unknown", "third"]);
        assert.equal(requests.filter(id => id === "unknown").length, variant === "recovered" ? 0 : 1);
        assert.ok(!requests.includes("overlap"));
        proofs.length = 0; proofs.push(terminal("unknown"));
        await pool.wake("exact-terminal"); await ticks(); await pool.wake("duplicate-terminal");
        assert.deepEqual(pool.snapshot().activeTaskIds, ["third"]);
        assert.equal(pool.snapshot().terminalReconciliations.length, 2);
        const late = { ...poolHelpers.appQueueError(nativeQueueReceipt), taskId: "unknown",
          attemptId: "attempt-unknown" };
        pool.fail(late);
        assert.equal(pool.snapshot().error, undefined, "late same-request ACK loss cannot undo exact terminal");
        const denied = structuredClone(late);
        denied.details.transportError.route.cause.code = "DENIED";
        pool.fail(denied);
        assert.equal(pool.snapshot().error.code, "APP_QUEUE_OUTCOME_UNKNOWN",
          "known shared denial cannot be suppressed by an earlier terminal");
      }
      const state = pool.snapshot();
      controls.push({ variant, requests: [...requests], active: state.activeTaskIds,
        error: state.error?.code ?? null, verifiedTerminals: state.terminalReconciliations.length });
      pool.disarm(); await pool.wake("after-disarm");
      assert.deepEqual(pool.snapshot().activeTaskIds, state.activeTaskIds);
    } finally { pool.disarm(); }
  }
  return { evidence: "Existing controlled pool callbacks, not live App/model/effect qualification", controls };
}

if (process.argv.includes("--consumer-corrections")) {
  const selected = process.argv.includes("--case") ? process.argv[process.argv.indexOf("--case") + 1] : "all";
  const cases = ["disarm-binding", "disarm-issued", "terminal-replacement",
    "terminal-idle-observed-runtime", "terminal-idle-missing-runtime",
    "core-independent", "core-early-refill", "terminal-peer-pending", "reserved-owner-local", "task-local-unknown"];
  assert.ok(["all", "early-stop", "terminal-refill", ...cases].includes(selected));
  const results = [];
  for (const name of selected === "all" ? cases : [selected]) results.push(name === "core-independent" ?
    await pendingPeerControl() : name === "core-early-refill" ? await pendingPeerControl(true) :
      name === "reserved-owner-local" ? await reservedOwnerControl() :
      name === "task-local-unknown" ? await taskLocalUnknownControls() :
      name === "early-stop" ? await joinedRpcCase(true, true) : await joinedRpcCase(true, false, name));
  console.log(JSON.stringify({ evidence: "Focused source contracts, not live App", results }, null, 2));
} else if (process.argv.includes("--app-terminal")) {
  const results = [];
  for (const name of process.argv.includes("--baseline") ? ["terminal-refill"] :
    ["terminal-refill", "terminal-pending-ack", "terminal-lost-ack"])
    results.push(await joinedRpcCase(true, false, name));
  console.log(JSON.stringify({ evidence: "Controlled source contracts; no live SDK/model effects", results,
    ...(!process.argv.includes("--baseline") ? { controls: await appTerminalControls() } : {}) }, null, 2));
} else if (process.argv.includes("--safe-admission-corrections")) {
  const selected = process.argv.includes("--case") ? process.argv[process.argv.indexOf("--case") + 1] : "all";
  assert.ok(["all", "target", "coordinator", "queue", "capacity", "pool-queue",
    "delayed-queue", "outer-queue", "agent-root", "agent-root-positive",
    "agent-root-source-changed", "root-capacity", "tool-route", "canvas-envelope", "metadata-transport",
    "owned-output", "readonly-parity"].includes(selected));
  const cases = [
    ...(["all", "target"].includes(selected) ?
      ["wrong-target", "wrong-workspace", "unknown-target", "isolated", "root-files", "source-changed"] : []),
    ...(["all", "coordinator"].includes(selected) ? ["coordinator", "coordinator-unknown", "coordinator-changed"] : []),
    ...(["all", "queue"].includes(selected) ?
      ["queue-denied", "queue-failure", "queue-rejected", "queue-timeout", "queue-transport", "queue-success", "queue-local"] : []),
    ...(["all", "capacity"].includes(selected) ? ["capacity", "capacity-unknown"] : []),
    ...(selected === "root-capacity" ?
      ["root-capacity", "same-root-capacity", "root-event-foreign", "isolated"] : []),
    ...(selected === "tool-route" ? ["tool-route-valid", "tool-route-alias", "tool-route-prefix",
      "tool-route-ambiguous", "tool-route-mcp", "tool-route-metadata-error", "tool-route-uninitialized",
      "tool-route-execute-error", "tool-route-result", "tool-route-json", "tool-route-denied",
      "tool-route-send-error", "tool-route-late-error"] : []),
    ...(selected === "canvas-envelope" ? ["canvas-envelope-valid", "canvas-envelope-missing",
      "canvas-envelope-null", "canvas-envelope-array", "canvas-envelope-no-sessions",
      "canvas-envelope-sessions-map"] : []),
    ...(selected === "metadata-transport" ? [...["repositories", "status"].flatMap(tool =>
      ["structured", "text", "malformed", "null", "denied", "outer-error", "offloaded"]
        .map(mode => `metadata-transport-${tool}-${mode}`)), "metadata-transport-repositories-foreign"] : []),
    ...(selected === "owned-output" ? ["owned-output-repositories-valid", "owned-output-status-valid",
      "owned-output-malformed", "owned-output-ambiguous", "owned-output-foreign", "owned-output-symlink",
      "owned-output-permissions", "owned-output-stale", "owned-output-missing", "owned-output-denied",
      "owned-output-changed", "owned-output-outer-denied", "owned-output-structured-malformed"] : []),
    ...(selected === "readonly-parity" ? ["owned-output-session-valid", "owned-output-canvas-valid",
      "owned-output-session-outer-denied", "owned-output-canvas-outer-denied", "owned-output-canvas-foreign",
      "owned-output-canvas-action", "owned-output-canvas-input", "owned-output-canvas-provider",
      "owned-output-canvas-kind", "owned-output-session-changed-args"] : []),
    ...(selected === "delayed-queue" ?
      ["queue-delayed-denied", "queue-delayed-transport", "queue-delayed-observation",
        "queue-success", "queue-local"] : []),
    ...(selected === "agent-root-positive" ? ["agent-root-positive"] : []),
    ...(selected === "agent-root-source-changed" ? ["agent-root-source-changed"] : []),
    ...(selected === "agent-root" ? ["agent-root-positive", "agent-root-missing", "agent-root-foreign",
      "agent-root-uncoordinated", "agent-root-wrong-repo", "agent-root-unselected",
      "agent-root-metadata-denied", "agent-root-source-changed", "agent-root-owner-workspace", "isolated"] : []),
  ];
  const results = [];
  for (const name of cases) results.push(await joinedRpcCase(true, false, name));
  console.log(JSON.stringify({ evidence: "existing selected SDK/Python pipe fixture; no actual App/provider calls", results,
    ...(["all", "queue", "pool-queue", "outer-queue"].includes(selected) ?
      { poolReceipts: await appReceiptControls(selected === "outer-queue") } : {}) }, null, 2));
} else if (process.argv.includes("--app-admission")) {
  const selected = process.argv.includes("--case") ? process.argv[process.argv.indexOf("--case") + 1] : "all";
  assert.ok(["all", "graph", "selected", "stopped"].includes(selected));
  console.log(JSON.stringify({
    ...(["all", "graph"].includes(selected) ? { graph: await selectedFiftyAdmission() } : {}),
    ...(["all", "selected"].includes(selected) ? { selected: await joinedRpcCase(true) } : {}),
    ...(["all", "stopped"].includes(selected) ? { stoppedBeforeQueue: await joinedRpcCase(true, true) } : {}),
    ...(selected === "all" ? { nativeFailureLatch: await failureDuringReadiness("NATIVE_HOST_FAILED") } : {}),
  }, null, 2));
} else if (process.argv.includes("--review-corrections")) {
  console.log(JSON.stringify(await reviewCorrectionControls(), null, 2));
} else if (process.argv.includes("--sdk")) {
  console.log(JSON.stringify(await joinedRpcCase(), null, 2));
} else {
const baseline = execFileSync("git", ["show", `${fixture.baseline}:extensions/architrave-native/bridge.mjs`], { cwd: ROOT });
assert.equal(baseline.includes(Buffer.from("architrave_native_incremental")), false);
const results = [];
for (const pattern of fixture.patterns) for (const arm of ["A","B","C"]) results.push(await replay(arm, pattern));
const controls = [await frozenFailureControl(), await frozenFailureControl(true),
  await failureDuringReadiness("NATIVE_HOST_FAILED"),
  await failureDuringReadiness("TASK_NOT_READY")];
const eventResults = await eventControls();
console.log(JSON.stringify({ evidence: "controlled synthetic events on actual event core; no model/SDK/host effects",
  baseline: fixture.baseline, baselineSha256: sha(baseline), fixtureSha256: sha(JSON.stringify(fixture)),
  AandBLimit: "Baseline/manual policy modeled; real native A/B/C project demonstration remains unrun",
  results, controls, eventControls: eventResults }, null, 2));
}
