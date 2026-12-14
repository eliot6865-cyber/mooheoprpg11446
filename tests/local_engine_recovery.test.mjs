import assert from "node:assert/strict";
import test from "node:test";
import { webcrypto } from "node:crypto";
import { encodeLocalSave } from "../app/static/local-save.mjs";

globalThis.crypto ??= webcrypto;

const currentMetadata = {
  rule_version: "1.1",
  world_version: "2.0",
  rules_hash: "sha256:" + "b".repeat(64),
};
const oldMetadata = { ...currentMetadata, rules_hash: "sha256:" + "a".repeat(64) };

function makeRecord(metadata, saveId) {
  return {
    save_id: saveId,
    save_version: 1,
    created_at: "2026-12-13T00:00:00+00:00",
    in_game_datetime: "900년 1월 1일 자시",
    parent_save_id: null,
    rule_version: metadata.rule_version,
    world_version: metadata.world_version,
    rules_hash: metadata.rules_hash,
    validator_version: null,
    validation_execution_id: null,
    last_validated_at: null,
    validation_result: "미검증",
    rollback_save_id: null,
    change_summary: null,
    state: { world_tick_shijin: 0, player: null },
  };
}

class FakeWorker {
  constructor() { this.listeners = new Map(); }
  addEventListener(type, callback) { this.listeners.set(type, callback); }
  postMessage({ id, payload }) {
    let result;
    if (payload.action === "initialize") {
      result = { ...currentMetadata, start: {}, starting_backgrounds: [], snapshot: {} };
    } else if (payload.action === "export_save") {
      result = { record: makeRecord(currentMetadata, "fresh-save") };
    } else {
      result = { snapshot: {} };
    }
    queueMicrotask(() => this.listeners.get("message")?.({ data: { id, ok: true, result } }));
  }
  terminate() {}
}

class FakeSaveStore {
  constructor(contents) { this.active = contents; this.archives = []; }
  async open() {}
  async load() { return this.active; }
  async archive(contents) { this.archives.push(contents); return "archive-1"; }
  async write(contents) { this.active = contents; }
  close() {}
}

test("initialize archives a save with mismatched canonical metadata and starts cleanly", async () => {
  const oldSave = await encodeLocalSave(makeRecord(oldMetadata, "old-save"), oldMetadata);
  const store = new FakeSaveStore(oldSave);
  globalThis.Worker = FakeWorker;
  const { LocalGameEngine } = await import("../app/static/local-engine.mjs");
  const engine = new LocalGameEngine({ saveStore: store });

  const initialized = await engine.initialize();

  assert.equal(initialized.resumed, false);
  assert.equal(initialized.saveRecovery.archived, true);
  assert.equal(initialized.saveRecovery.reason, "canonical-version-mismatch");
  assert.deepEqual(store.archives, [oldSave]);
  assert.notEqual(store.active, oldSave);
  assert.match(store.active, /fresh-save/);
  engine.terminate();
});


test("initialization does not archive a save after termination during load", async () => {
  const oldSave = await encodeLocalSave(makeRecord(oldMetadata, "old-save"), oldMetadata);
  class BlockingLoadStore extends FakeSaveStore {
    loadStarted = false;
    releaseLoad = null;
    archiveCalls = 0;
    async load() {
      this.loadStarted = true;
      await new Promise(resolve => { this.releaseLoad = resolve; });
      return oldSave;
    }
    async archive(contents) {
      this.archiveCalls += 1;
      return super.archive(contents);
    }
  }

  const store = new BlockingLoadStore(oldSave);
  globalThis.Worker = FakeWorker;
  const { LocalGameEngine } = await import("../app/static/local-engine.mjs");
  const engine = new LocalGameEngine({ saveStore: store });
  const initializing = engine.initialize();
  while (!store.releaseLoad) await new Promise(resolve => setTimeout(resolve, 0));

  engine.terminate();
  store.releaseLoad();

  await assert.rejects(initializing, /Local game engine is closed/);
  assert.equal(store.archiveCalls, 0, "Terminated initialization must not reopen storage to archive a save");
});

test("concurrent player mutations and save writes are serialized", async () => {
  const mutationOrder = [];
  class OrderedWorker extends FakeWorker {
    postMessage(message) {
      if (message.payload.action === "record_mutation") mutationOrder.push(message.payload.marker);
      super.postMessage(message);
    }
  }
  class DelayedSaveStore extends FakeSaveStore {
    activeWrites = 0;
    maxConcurrentWrites = 0;
    async write(contents) {
      this.activeWrites += 1;
      this.maxConcurrentWrites = Math.max(this.maxConcurrentWrites, this.activeWrites);
      await new Promise(resolve => setTimeout(resolve, 10));
      this.active = contents;
      this.activeWrites -= 1;
    }
  }

  const store = new DelayedSaveStore(null);
  globalThis.Worker = OrderedWorker;
  const { LocalGameEngine } = await import("../app/static/local-engine.mjs");
  const engine = new LocalGameEngine({ saveStore: store });
  await engine.initialize();
  store.maxConcurrentWrites = 0;

  await Promise.all([
    engine.runAction("record_mutation", { marker: "first" }),
    engine.runAction("record_mutation", { marker: "second" }),
  ]);

  assert.deepEqual(mutationOrder, ["first", "second"]);
  assert.equal(store.maxConcurrentWrites, 1, "Concurrent actions must not race while writing IndexedDB saves");
  assert.ok(store.active, "The serialized mutations must leave an active save");
  engine.terminate();
});


test("failed manual save export restores the worker to the last persisted save", async () => {
  const actions = [];
  class TrackingWorker extends FakeWorker {
    postMessage(message) {
      actions.push(message.payload.action);
      super.postMessage(message);
    }
  }
  class FailingSaveStore extends FakeSaveStore {
    failNextWrite = false;
    async write(contents) {
      if (this.failNextWrite) {
        this.failNextWrite = false;
        throw new Error("simulated IndexedDB quota failure");
      }
      await super.write(contents);
    }
  }

  const store = new FailingSaveStore(null);
  globalThis.Worker = TrackingWorker;
  const { LocalGameEngine } = await import("../app/static/local-engine.mjs");
  const engine = new LocalGameEngine({ saveStore: store });
  await engine.initialize();
  actions.length = 0;
  store.failNextWrite = true;

  await assert.rejects(engine.exportSave(), /Save export was not persisted locally: simulated IndexedDB quota failure/);

  assert.deepEqual(actions, ["export_save", "import_save"]);
  assert.ok(store.active, "The previously persisted save remains active");
  engine.terminate();
});

test("state reads wait until an in-flight mutation has been persisted", async () => {
  const actions = [];
  class TrackingWorker extends FakeWorker {
    postMessage(message) {
      actions.push(message.payload.action);
      super.postMessage(message);
    }
  }
  class DelayedSaveStore extends FakeSaveStore {
    writeStarted = false;
    async write(contents) {
      this.writeStarted = true;
      await new Promise(resolve => setTimeout(resolve, 25));
      this.active = contents;
    }
  }

  const store = new DelayedSaveStore(null);
  globalThis.Worker = TrackingWorker;
  const { LocalGameEngine } = await import("../app/static/local-engine.mjs");
  const engine = new LocalGameEngine({ saveStore: store });
  await engine.initialize();
  actions.length = 0;
  store.writeStarted = false;

  const mutation = engine.runAction("record_mutation");
  while (!store.writeStarted) await new Promise(resolve => setTimeout(resolve, 0));
  const read = engine.readPlayerView();
  await new Promise(resolve => setTimeout(resolve, 0));

  assert.equal(actions.includes("read_player_view"), false, "A read must not observe an unpersisted intermediate state");
  await Promise.all([mutation, read]);
  assert.equal(actions.at(-1), "read_player_view");
  engine.terminate();
});


test("worker crashes and unreadable messages reject pending requests and close the engine", async () => {
  class UnstableWorker extends FakeWorker {
    postMessage({ id, payload }) {
      if (payload.action === "initialize" || payload.action === "export_save") {
        return super.postMessage({ id, payload });
      }
      this.pendingId = id;
    }
    emit(type, event = {}) {
      this.listeners.get(type)?.(event);
    }
  }

  globalThis.Worker = UnstableWorker;
  const { LocalGameEngine } = await import("../app/static/local-engine.mjs");
  const engine = new LocalGameEngine({ saveStore: new FakeSaveStore(null) });
  await engine.initialize();

  const pending = engine.request({ action: "never_returns" });
  engine.worker.emit("error", { message: "simulated worker crash" });
  await assert.rejects(pending, /simulated worker crash/);
  assert.equal(engine.closed, true);
  await assert.rejects(engine.request({ action: "after_crash" }), /Local game engine is closed/);

  const secondEngine = new LocalGameEngine({ saveStore: new FakeSaveStore(null) });
  await secondEngine.initialize();
  const unreadable = secondEngine.request({ action: "unreadable_response" });
  secondEngine.worker.emit("messageerror");
  await assert.rejects(unreadable, /unreadable message/);
  assert.equal(secondEngine.closed, true);
});

test("queued operations do not reopen storage after the engine is terminated", async () => {
  class BlockingLoadStore extends FakeSaveStore {
    loadCalls = 0;
    blockNextLoad = false;
    releaseLoad = null;
    async load() {
      this.loadCalls += 1;
      if (this.blockNextLoad) {
        this.blockNextLoad = false;
        await new Promise(resolve => { this.releaseLoad = resolve; });
      }
      return this.active;
    }
  }

  const store = new BlockingLoadStore(null);
  globalThis.Worker = FakeWorker;
  const { LocalGameEngine } = await import("../app/static/local-engine.mjs");
  const engine = new LocalGameEngine({ saveStore: store });
  await engine.initialize();

  store.loadCalls = 0;
  store.blockNextLoad = true;
  const inFlight = engine.runAction("record_mutation", { marker: "in-flight" });
  while (!store.releaseLoad) await new Promise(resolve => setTimeout(resolve, 0));
  const queued = engine.runAction("record_mutation", { marker: "queued" });

  engine.terminate();
  store.releaseLoad();

  await assert.rejects(inFlight, /Local game engine is closed/);
  await assert.rejects(queued, /Local game engine is closed/);
  assert.equal(store.loadCalls, 1, "Queued work must stop before touching the closed save store");
});


test("initialization does not reopen storage when the engine is terminated during database open", async () => {
  class BlockingOpenStore extends FakeSaveStore {
    openStarted = false;
    releaseOpen = null;
    loadCalls = 0;
    writeCalls = 0;
    async open() {
      this.openStarted = true;
      await new Promise(resolve => { this.releaseOpen = resolve; });
    }
    async load() {
      this.loadCalls += 1;
      return super.load();
    }
    async write(contents) {
      this.writeCalls += 1;
      return super.write(contents);
    }
  }

  const store = new BlockingOpenStore(null);
  globalThis.Worker = FakeWorker;
  const { LocalGameEngine } = await import("../app/static/local-engine.mjs");
  const engine = new LocalGameEngine({ saveStore: store });
  const initializing = engine.initialize();
  while (!store.releaseOpen) await new Promise(resolve => setTimeout(resolve, 0));

  engine.terminate();
  store.releaseOpen();

  await assert.rejects(initializing, /Local game engine is closed/);
  assert.equal(store.loadCalls, 0, "Terminated initialization must not reopen storage to load a save");
  assert.equal(store.writeCalls, 0, "Terminated initialization must not persist a new save");
});
