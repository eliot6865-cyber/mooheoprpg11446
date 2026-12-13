import assert from "node:assert/strict";
import test from "node:test";
import { webcrypto } from "node:crypto";
import { decodeLocalSave, encodeLocalSave } from "../app/static/local-save.mjs";

globalThis.crypto ??= webcrypto;

const metadata = {
  rule_version: "1.1",
  world_version: "2.0",
  rules_hash: "sha256:" + "a".repeat(64),
};
const record = {
  save_id: "save-1",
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

test("local save envelope round-trips with SHA-256 integrity", async () => {
  const encoded = await encodeLocalSave(record, metadata);
  const decoded = await decodeLocalSave(encoded, metadata);
  assert.deepEqual(decoded, record);
});

test("local save import rejects a modified payload", async () => {
  const encoded = await encodeLocalSave(record, metadata);
  const tampered = encoded.replace('"world_tick_shijin": 0', '"world_tick_shijin": 1');
  await assert.rejects(() => decodeLocalSave(tampered, metadata), /checksum mismatch/);
});

test("local save import rejects a different canonical rules hash", async () => {
  const encoded = await encodeLocalSave(record, metadata);
  await assert.rejects(
    () => decodeLocalSave(encoded, { ...metadata, rules_hash: "sha256:" + "b".repeat(64) }),
    /different canonical rules/
  );
});

test("local save export refuses external validation claims", async () => {
  await assert.rejects(
    () => encodeLocalSave({ ...record, validation_result: "검증 통과" }, metadata),
    /unsupported validation/
  );
});

test("local save checksum canonicalization matches JSON omission of undefined object fields", async () => {
  const withOptionalUndefined = { ...record, optional_runtime_field: undefined };
  const encoded = await encodeLocalSave(withOptionalUndefined, metadata);
  const decoded = await decodeLocalSave(encoded, metadata);
  assert.equal(Object.hasOwn(decoded, "optional_runtime_field"), false);
  assert.deepEqual(decoded, record);
});
