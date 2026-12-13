/** Request/response bridge for the dedicated local Python engine worker. */
export class LocalGameEngine {
  constructor({ workerUrl = "/static/engine-worker.js" } = {}) {
    this.worker = new Worker(workerUrl, { type: "module" });
    this.nextId = 1;
    this.pending = new Map();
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
    const id = String(this.nextId++);
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.worker.postMessage({ id, payload });
    });
  }

  initialize() {
    return this.request({ action: "initialize" });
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
    this.worker.terminate();
    const error = new Error("Local game engine worker terminated");
    for (const pending of this.pending.values()) pending.reject(error);
    this.pending.clear();
  }
}
