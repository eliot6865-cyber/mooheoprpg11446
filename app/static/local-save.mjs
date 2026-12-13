const SAVE_FORMAT = "wuxia-rpg-local-save";
const SAVE_FORMAT_VERSION = 1;

function canonicalJson(value) {
  if (value === null || typeof value !== "object") {
    if (typeof value === "number" && !Number.isFinite(value)) {
      throw new TypeError("Save data contains a non-finite number");
    }
    if (value === undefined) return "null";
    const encoded = JSON.stringify(value);
    if (encoded === undefined) throw new TypeError("Save data contains an unsupported value");
    return encoded;
  }
  if (Array.isArray(value)) {
    return `[${value.map(item => item === undefined ? "null" : canonicalJson(item)).join(",")}]`;
  }
  // Match JSON.stringify semantics: undefined object properties are omitted.
  const entries = Object.keys(value).filter(key => value[key] !== undefined).sort().map(key =>
    `${JSON.stringify(key)}:${canonicalJson(value[key])}`
  );
  return `{${entries.join(",")}}`;
}

async function sha256Hex(value) {
  if (!globalThis.crypto?.subtle) {
    throw new Error("Secure SHA-256 is unavailable; open the game in a secure browser context");
  }
  const bytes = new TextEncoder().encode(value);
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)]
    .map(byte => byte.toString(16).padStart(2, "0"))
    .join("");
}

function validateMetadata(metadata) {
  if (!metadata || metadata.rule_version !== "1.1"
      || metadata.world_version !== "2.0"
      || !/^sha256:[0-9a-f]{64}$/.test(metadata.rules_hash || "")) {
    throw new Error("Active canonical rule metadata is invalid");
  }
}

function validateRecordShape(record) {
  if (!record || typeof record !== "object" || Array.isArray(record)) {
    throw new Error("Save record must be an object");
  }
  if (typeof record.save_id !== "string" || !record.save_id
      || !Number.isInteger(record.save_version) || record.save_version < 1
      || typeof record.created_at !== "string"
      || typeof record.in_game_datetime !== "string"
      || typeof record.rule_version !== "string"
      || typeof record.world_version !== "string"
      || typeof record.rules_hash !== "string"
      || record.validation_result !== "미검증"
      || record.validator_version != null
      || record.validation_execution_id != null
      || record.last_validated_at != null
      || !record.state || typeof record.state !== "object"
      || Array.isArray(record.state)) {
    throw new Error("Save record fields are invalid or claim unsupported validation");
  }
}

export async function encodeLocalSave(record, metadata) {
  validateMetadata(metadata);
  validateRecordShape(record);
  if (record.rule_version !== metadata.rule_version
      || record.world_version !== metadata.world_version
      || record.rules_hash !== metadata.rules_hash) {
    throw new Error("Save record does not match the active canonical rules");
  }
  const unsignedEnvelope = {
    format: SAVE_FORMAT,
    format_version: SAVE_FORMAT_VERSION,
    rule_version: metadata.rule_version,
    world_version: metadata.world_version,
    rules_hash: metadata.rules_hash,
    record,
  };
  const checksum = await sha256Hex(canonicalJson(unsignedEnvelope));
  return JSON.stringify({ ...unsignedEnvelope, checksum }, null, 2);
}

export async function decodeLocalSave(text, expectedMetadata) {
  validateMetadata(expectedMetadata);
  if (typeof text !== "string" || !text.trim()) {
    throw new Error("Save file is empty");
  }
  let envelope;
  try {
    envelope = JSON.parse(text);
  } catch {
    throw new Error("Save file is not valid JSON");
  }
  if (!envelope || envelope.format !== SAVE_FORMAT
      || envelope.format_version !== SAVE_FORMAT_VERSION
      || typeof envelope.checksum !== "string"
      || !/^[0-9a-f]{64}$/.test(envelope.checksum)) {
    throw new Error("Unsupported or malformed local save file");
  }
  const { checksum, ...unsignedEnvelope } = envelope;
  const actualChecksum = await sha256Hex(canonicalJson(unsignedEnvelope));
  if (actualChecksum !== checksum) {
    throw new Error("Save file checksum mismatch");
  }
  if (envelope.rule_version !== expectedMetadata.rule_version
      || envelope.world_version !== expectedMetadata.world_version
      || envelope.rules_hash !== expectedMetadata.rules_hash) {
    throw new Error("Save file was created for different canonical rules or world data");
  }
  validateRecordShape(envelope.record);
  if (envelope.record.rule_version !== envelope.rule_version
      || envelope.record.world_version !== envelope.world_version
      || envelope.record.rules_hash !== envelope.rules_hash) {
    throw new Error("Save envelope and record metadata do not match");
  }
  return envelope.record;
}

export const LOCAL_SAVE_FORMAT = Object.freeze({
  name: SAVE_FORMAT,
  version: SAVE_FORMAT_VERSION,
});
