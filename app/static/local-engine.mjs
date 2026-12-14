import { LocalSaveStore } from "./local-save-store.mjs";
import { encodeLocalSave, decodeLocalSave } from "./local-save.mjs";

/** Request/response bridge for the dedicated local Python engine worker. */
export class LocalGameEngine {
  constructor({
    workerUrl = "/static/engine-worker.js",
    saveStore = new LocalSaveStore(),
  } = {}) {
    this.worker = new Worker(workerUrl, { type: "module" });
    this.nextId = 1;
    this.pending = new Map();
    this.metadata = null;
    this.closed = false;
    this.saveStore = saveStore;
    this.mutationQueue = Promise.resolve();
    this.worker.addEventListener("message", event => {
      const message = event.data;
      const pending = this.pending.get(message?.id);
      if (!pending) return;
      this.pending.delete(message.id);
      if (message.ok) pending.resolve(message.result);
      else pending.reject(new Error(message.error || "Local engine request failed"));
    });
    this.worker.addEventListener("error", event => {
      this.failWorker(new Error(event.message || "Local game engine worker crashed"));
    });
    this.worker.addEventListener("messageerror", () => {
      this.failWorker(new Error("Local game engine worker returned an unreadable message"));
    });
  }

  failWorker(error) {
    if (this.closed) return;
    this.closed = true;
    this.worker.terminate();
    this.saveStore.close();
    for (const pending of this.pending.values()) pending.reject(error);
    this.pending.clear();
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

  async initialize({ resumeExisting = true } = {}) {
    const result = await this.request({ action: "initialize" });
    this.metadata = {
      rule_version: result.rule_version,
      world_version: result.world_version,
      rules_hash: result.rules_hash,
    };
    await this.saveStore.open();
    if (this.closed) throw new Error("Local game engine is closed");
    const storedSave = resumeExisting ? await this.saveStore.load() : null;
    if (this.closed) throw new Error("Local game engine is closed");
    if (storedSave) {
      try {
        const record = await decodeLocalSave(storedSave, this.metadata);
        const snapshot = await this.request({ action: "import_save", record });
        return { ...result, snapshot, resumed: true };
      } catch (error) {
        if (!/different canonical rules or world data/.test(error.message)) throw error;
        // Keep the incompatible save intact in the archive before replacing the active slot.
        const archivedKey = await this.saveStore.archive(storedSave);
        await this.persistCurrentState();
        return {
          ...result,
          resumed: false,
          saveRecovery: {
            archived: true,
            archivedKey,
            reason: "canonical-version-mismatch",
          },
        };
      }
    }
    await this.persistCurrentState();
    return { ...result, resumed: false };
  }

  enqueueMutation(operation) {
    const run = () => {
      if (this.closed) throw new Error("Local game engine is closed");
      return operation();
    };
    const queued = this.mutationQueue.then(run, run);
    this.mutationQueue = queued.catch(() => {});
    return queued;
  }

  exportSave() {
    return this.enqueueMutation(async () => {
      if (!this.metadata) throw new Error("Initialize the local engine before exporting a save");
      const previous = await this.saveStore.load();
      const result = await this.request({ action: "export_save" });
      try {
        const contents = await encodeLocalSave(result.record, this.metadata);
        await this.saveStore.write(contents);
        return contents;
      } catch (error) {
        if (previous) {
          const previousRecord = await decodeLocalSave(previous, this.metadata);
          await this.request({ action: "import_save", record: previousRecord });
        }
        throw new Error(`Save export was not persisted locally: ${error.message}`);
      }
    });
  }

  importSave(fileText) {
    return this.enqueueMutation(async () => {
      if (!this.metadata) throw new Error("Initialize the local engine before importing a save");
    let record;
    try {
      record = await decodeLocalSave(fileText, this.metadata);
    } catch (error) {
      if (error?.message !== "Save file was created for different canonical rules or world data") throw error;
      let archiveKey;
      try {
        archiveKey = await this.saveStore.archive(fileText);
      } catch (archiveError) {
        throw new Error(`${error.message} (원본 보관 실패: ${archiveError.message})`, { cause: error });
      }
      const archivedError = new Error(
        `${error.message}. 기존 캠페인은 변경하지 않았으며, 가져온 원본은 이 기기의 보관 영역에 저장했습니다.`
      );
      archivedError.name = "CanonicalSaveMismatchError";
      archivedError.archiveKey = archiveKey;
      throw archivedError;
    }
    const previous = await this.saveStore.load();
    const snapshot = await this.request({ action: "import_save", record });
    try {
      await this.saveStore.write(fileText);
    } catch (error) {
      if (previous) {
        const previousRecord = await decodeLocalSave(previous, this.metadata);
        await this.request({ action: "import_save", record: previousRecord });
      }
      throw new Error(`Save import was not persisted locally: ${error.message}`);
    }
      return snapshot;
    });
  }

  async persistCurrentState() {
    if (!this.metadata) throw new Error("Initialize the local engine before saving");
    const result = await this.request({ action: "export_save" });
    const contents = await encodeLocalSave(result.record, this.metadata);
    await this.saveStore.write(contents);
    return contents;
  }

  applyMutation(payload) {
    return this.enqueueMutation(async () => {
      const previous = await this.saveStore.load();
      const result = await this.request(payload);
      try {
        await this.persistCurrentState();
        return result;
      } catch (error) {
        if (previous) {
          const previousRecord = await decodeLocalSave(previous, this.metadata);
          await this.request({ action: "import_save", record: previousRecord });
        }
        throw new Error(`Action was not auto-saved locally: ${error.message}`);
      }
    });
  }

  snapshot() {
    return this.enqueueMutation(() => this.request({ action: "snapshot" }));
  }

  readPlayerView() {
    return this.enqueueMutation(() => this.request({ action: "read_player_view" }));
  }

  readCharacterCreationDraft() {
    return this.enqueueMutation(() => this.request({ action: "read_character_creation_draft" }));
  }

  previewCharacterCreationDraft() {
    return this.enqueueMutation(() => this.request({ action: "preview_character_creation_draft" }));
  }

  previewCharacterRolls(payload) {
    return this.request({ action: "preview_character_rolls", payload });
  }

  randomCharacterRollPreview(weaponTypeOrBackgroundId = null, backgroundId = undefined) {
    // Keep the earlier (weaponType, backgroundId) call shape while rolling every weapon family.
    const selectedBackgroundId = backgroundId === undefined ? weaponTypeOrBackgroundId : backgroundId;
    return this.request({ action: "random_character_roll_preview", background_id: selectedBackgroundId });
  }

  createDraft(details) {
    return this.applyMutation({ action: "create_draft", ...details });
  }

  reroll(field, expectedWorldTick) {
    return this.applyMutation({
      action: "reroll",
      field,
      expected_world_tick: expectedWorldTick,
    });
  }

  confirm(expectedWorldTick) {
    return this.applyMutation({
      action: "confirm",
      expected_world_tick: expectedWorldTick,
    });
  }

  advanceTime(shijin, expectedWorldTick) {
    return this.applyMutation({
      action: "advance_time",
      shijin,
      expected_world_tick: expectedWorldTick,
    });
  }

  runAction(action, payload = {}) {
    return this.applyMutation({ action, ...payload });
  }

  marketQuote(payload) { return this.request({ action: "market_quote", payload }); }

  barterCompare(payload) { return this.request({ action: "barter_compare", payload }); }

  terminate() {
    if (this.closed) return;
    this.closed = true;
    this.worker.terminate();
    this.saveStore.close();
    const error = new Error("Local game engine worker terminated");
    for (const pending of this.pending.values()) pending.reject(error);
    this.pending.clear();
  }
}
