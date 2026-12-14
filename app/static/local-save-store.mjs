const DATABASE_NAME = "wuxia-rpg-local";
const DATABASE_VERSION = 1;
const OBJECT_STORE = "save_records";
const ACTIVE_KEY = "active";

export class LocalSaveStore {
  constructor({ databaseName = DATABASE_NAME } = {}) {
    this.databaseName = databaseName;
    this.databasePromise = null;
  }

  open() {
    if (this.databasePromise) return this.databasePromise;
    if (!globalThis.indexedDB) {
      return Promise.reject(new Error("IndexedDB is unavailable in this browser"));
    }
    const opening = new Promise((resolve, reject) => {
      const request = indexedDB.open(this.databaseName, DATABASE_VERSION);
      let settled = false;
      request.onupgradeneeded = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains(OBJECT_STORE)) {
          database.createObjectStore(OBJECT_STORE, { keyPath: "key" });
        }
      };
      request.onsuccess = () => {
        const database = request.result;
        if (settled) {
          database.close();
          return;
        }
        settled = true;
        database.onversionchange = () => {
          database.close();
          if (this.databasePromise === sharedOpening) this.databasePromise = null;
        };
        resolve(database);
      };
      request.onerror = () => {
        if (settled) return;
        settled = true;
        reject(request.error || new Error("Could not open local save database"));
      };
      request.onblocked = () => {
        if (settled) return;
        settled = true;
        reject(new Error("Local save database upgrade is blocked by another tab"));
      };
    });
    const sharedOpening = opening.catch(error => {
      if (this.databasePromise === sharedOpening) this.databasePromise = null;
      throw error;
    });
    this.databasePromise = sharedOpening;
    return this.databasePromise;
  }

  async load() {
    const database = await this.open();
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(OBJECT_STORE, "readonly");
      const request = transaction.objectStore(OBJECT_STORE).get(ACTIVE_KEY);
      request.onsuccess = () => resolve(request.result?.contents ?? null);
      request.onerror = () => reject(request.error || new Error("Could not read local save"));
      transaction.onabort = () => reject(transaction.error || new Error("Local save read was aborted"));
    });
  }

  async archive(contents) {
    if (typeof contents !== "string" || !contents.trim()) throw new TypeError("Archived save contents must be a non-empty string");
    const database = await this.open();
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(OBJECT_STORE, "readwrite");
      const key = "archive:" + new Date().toISOString() + ":" + Math.random().toString(36).slice(2, 8);
      transaction.objectStore(OBJECT_STORE).put({ key, contents, archived_at: new Date().toISOString() });
      transaction.oncomplete = () => resolve(key);
      transaction.onerror = () => reject(transaction.error || new Error("Could not archive local save"));
      transaction.onabort = () => reject(transaction.error || new Error("Local save archive was aborted"));
    });
  }

  async listArchives() {
    const database = await this.open();
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(OBJECT_STORE, "readonly");
      const request = transaction.objectStore(OBJECT_STORE).getAll();
      request.onsuccess = () => {
        const archives = (request.result || [])
          .filter(record => typeof record.key === "string" && record.key.startsWith("archive:"))
          .map(record => ({
            key: record.key,
            archived_at: record.archived_at || null,
            size: typeof record.contents === "string" ? record.contents.length : 0,
          }))
          .sort((left, right) => String(right.archived_at || "").localeCompare(String(left.archived_at || "")));
        resolve(archives);
      };
      request.onerror = () => reject(request.error || new Error("Could not list archived saves"));
      transaction.onabort = () => reject(transaction.error || new Error("Archived save listing was aborted"));
    });
  }

  async readArchive(key) {
    if (typeof key !== "string" || !key.startsWith("archive:")) {
      throw new TypeError("A valid archived save key is required");
    }
    const database = await this.open();
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(OBJECT_STORE, "readonly");
      const request = transaction.objectStore(OBJECT_STORE).get(key);
      request.onsuccess = () => resolve(request.result?.contents ?? null);
      request.onerror = () => reject(request.error || new Error("Could not read archived save"));
      transaction.onabort = () => reject(transaction.error || new Error("Archived save read was aborted"));
    });
  }

  async write(contents) {
    if (typeof contents !== "string" || !contents.trim()) {
      throw new TypeError("Local save contents must be a non-empty string");
    }
    const database = await this.open();
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(OBJECT_STORE, "readwrite");
      transaction.objectStore(OBJECT_STORE).put({
        key: ACTIVE_KEY,
        contents,
        updated_at: new Date().toISOString(),
      });
      transaction.oncomplete = () => resolve();
      transaction.onerror = () => reject(transaction.error || new Error("Could not write local save"));
      transaction.onabort = () => reject(transaction.error || new Error("Local save write was aborted"));
    });
  }

  close() {
    if (!this.databasePromise) return;
    this.databasePromise.then(database => database.close()).catch(() => {});
    this.databasePromise = null;
  }
}
