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
