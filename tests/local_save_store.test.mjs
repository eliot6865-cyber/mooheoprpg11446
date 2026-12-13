import assert from "node:assert/strict";
import test from "node:test";
import { pathToFileURL } from "node:url";

const fakeIndexedDbPath = process.env.FAKE_INDEXEDDB_MODULE;
if (!fakeIndexedDbPath) throw new Error("FAKE_INDEXEDDB_MODULE must point to fake-indexeddb");
const { indexedDB } = await import(pathToFileURL(fakeIndexedDbPath).href);
globalThis.indexedDB = indexedDB;

const { LocalSaveStore } = await import("../app/static/local-save-store.mjs");

test("IndexedDB local save survives store close and reopen", async () => {
  const databaseName = `wuxia-save-test-${process.pid}`;
  const first = new LocalSaveStore({ databaseName });
  await first.open();
  assert.equal(await first.load(), null);
  await first.write('{"save":"one"}');
  assert.equal(await first.load(), '{"save":"one"}');
  first.close();

  const second = new LocalSaveStore({ databaseName });
  assert.equal(await second.load(), '{"save":"one"}');
  await second.write('{"save":"two"}');
  assert.equal(await second.load(), '{"save":"two"}');
  second.close();
});

test("archived local saves can be listed and read without changing the active save", async () => {
  const databaseName = `wuxia-save-archive-test-${process.pid}`;
  const store = new LocalSaveStore({ databaseName });
  const activeSave = '{"save":"active"}';
  const archivedSave = '{"save":"older-canonical-version"}';
  await store.write(activeSave);
  const archiveKey = await store.archive(archivedSave);
  const archives = await store.listArchives();
  assert.equal(archives.length, 1);
  assert.equal(archives[0].key, archiveKey);
  assert.equal(archives[0].size, archivedSave.length);
  assert.equal(await store.readArchive(archiveKey), archivedSave);
  assert.equal(await store.load(), activeSave);
  store.close();
});
