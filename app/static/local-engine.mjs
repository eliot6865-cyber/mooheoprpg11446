import { encodeLocalSave, decodeLocalSave } from "./local-save.mjs";

/** Request/response bridge for the dedicated local Python engine worker. */
export class LocalGameEngine {
  constructor({ workerUrl = "/static/engine-worker.js" } = {}) {
    this.worker = new Worker(workerUrl, { type: "module" });
    this.nextId = 1;
    this.pending = new Map();
    this.metadata = null;
    this.closed = false;
    this.worker.addEventListener("message", event => {
      const message = event.data;
      const pending = this.pending.get(message?.id);
      if (!pending) return;
      this.pending.delete(message.id);
      if (message.ok) pending.resolve(message.result);
      else pending.reject(new Error(message.error || "Local engine request failed"));
    });
    this.worker.addEventListener("error", event => {
      const error = new Error(event.message || "Local engine worker crashed");
      for (const pending of this.pending.values()) pending.reject(error);
      this.pending.clear();
    });
  }

  request(payload) {
    if (this.closed) return Promise.reject(new Error("Local game engine is closed"));
    const id = String(this.nextId++);
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      try {
        this.worker.postMessage({ id, payload });
      } catch (error) {
        this.pending.delete(id);
        reject(error);
      }
    });
  }

  async initialize() {
    const result = await this.request({ action: "initialize" });
    this.metadata = {
      rule_version: result.rule_version,
      world_version: result.world_version,
      rules_hash: result.rules_hash,
    };
    return result;
  }

  async exportSave() {
    if (!this.metadata) throw new Error("Initialize the local engine before exporting a save");
    const result = await this.request({ action: "export_save" });
    return encodeLocalSave(result.record, this.metadata);
  }

  async importSave(fileText) {
    if (!this.metadata) throw new Error("Initialize the local engine before importing a save");
    const record = await decodeLocalSave(fileText, this.metadata);
    return this.request({ action: "import_save", record });
  }

  snapshot() {
    return this.request({ action: "snapshot" });
  }

  createDraft(details) {
    return this.request({ action: "create_draft", ...details });
  }

  reroll(field, expectedWorldTick) {
    return this.request({
      action: "reroll",
      field,
      expected_world_tick: expectedWorldTick,
    });
  }

  confirm(expectedWorldTick) {
    return this.request({
      action: "confirm",
      expected_world_tick: expectedWorldTick,
    });
  }

  advanceTime(shijin, expectedWorldTick) {
    return this.request({
      action: "advance_time",
      shijin,
      expected_world_tick: expectedWorldTick,
    });
  }

  terminate() {
    if (this.closed) return;
    this.closed = true;
    this.worker.terminate();
    const error = new Error("Local game engine worker terminated");
    for (const pending of this.pending.values()) pending.reject(error);
    this.pending.clear();
  }
}
