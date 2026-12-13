/* Browser-local game engine worker. All messages are processed sequentially. */
const PYODIDE_VERSION = "314.0.8";
const PYODIDE_BASE = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;
let runtimePromise;
let engineMetadata;
let requestQueue = Promise.resolve();

async function initializeRuntime() {
  if (runtimePromise) return runtimePromise;
  runtimePromise = (async () => {
    const { loadPyodide } = await import(`${PYODIDE_BASE}pyodide.mjs`);
    const pyodide = await loadPyodide({ indexURL: PYODIDE_BASE });
    await pyodide.loadPackage("pydantic");

    const response = await fetch("/static/engine/python-files.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`Python engine manifest unavailable (${response.status})`);
    const manifest = await response.json();
    if (manifest.schema_version !== 1 || !Array.isArray(manifest.files)
        || manifest.rule_version !== "1.1"
        || manifest.world_version !== "2.0"
        || !/^sha256:[0-9a-f]{64}$/.test(manifest.rules_hash)) {
      throw new Error("Unsupported Python engine manifest");
    }
    engineMetadata = {
      rule_version: manifest.rule_version,
      world_version: manifest.world_version,
      rules_hash: manifest.rules_hash,
    }

    for (const relativePath of manifest.files) {
      if (typeof relativePath !== "string"
          || !relativePath.startsWith("app/")
          || !relativePath.endsWith(".py")
          || relativePath.split("/").some(part => part === "..")) {
        throw new Error("Invalid Python engine manifest entry");
      }
      const sourceResponse = await fetch(
        `/static/engine/python/${relativePath}`,
        { cache: "no-cache" }
      );
      if (!sourceResponse.ok) {
        throw new Error(`Python engine source unavailable: ${relativePath}`);
      }
      const target = `/home/pyodide/${relativePath}`;
      const parent = target.slice(0, target.lastIndexOf("/"));
      pyodide.FS.mkdirTree(parent);
      pyodide.FS.writeFile(target, await sourceResponse.text());
    }

    pyodide.globals.set("_local_rule_version", engineMetadata.rule_version);
    pyodide.globals.set("_local_world_version", engineMetadata.world_version);
    pyodide.globals.set("_local_rules_hash", engineMetadata.rules_hash);
    pyodide.runPython('import sys; sys.path.insert(0, "/home/pyodide")');
    pyodide.runPython(`
import json
import secrets
from app.domain.models import GameState, SaveRecord
from app.services.session import GameSession
from app.services.player_character_creation_actions import PlayerCharacterCreationActions
from app.services.character_creation import STARTING_BACKGROUNDS, available_starting_backgrounds
from app.services.character_creation_preview import preview_character_rolls
from types import SimpleNamespace
from app.services.local_save import create_local_save_record, restore_local_save_record

_local_session = None
_local_save_version = 0
_local_last_save_id = None

def _local_snapshot():
    state = _local_session.snapshot()
    return {
        "state": state.model_dump(mode="json"),
        "player": _local_session.read_player_view() if state.player is not None else None,
    }

def _local_dispatch(raw_request):
    global _local_session, _local_save_version, _local_last_save_id
    request = json.loads(raw_request)
    action = request.get("action")

    if action == "initialize":
        if _local_session is None:
            _local_session = GameSession(GameState())
        state = _local_session.snapshot()
        return {
            "rule_version": _local_rule_version,
            "world_version": _local_world_version,
            "rules_hash": _local_rules_hash,
            "start": {
                "gregorian": "0900-01-01T23:00:00",
                "shijin": "자시",
                "dynasty": "당",
                "emperor": "당 소종 이엽",
                "reign": "광화 3년",
                "capital": "장안",
                "secondary_capital": "낙양",
            },
            "starting_backgrounds": available_starting_backgrounds(),
            "snapshot": {
                "state": state.model_dump(mode="json"),
                "player": _local_session.read_player_view() if state.player is not None else None,
            },
        }

    if _local_session is None:
        raise ValueError("local game engine has not been initialized")

    actions = PlayerCharacterCreationActions(_local_session)
    expected_tick = request.get("expected_world_tick")
    if action == "snapshot":
        return _local_snapshot()
    if action == "read_player_view":
        return _local_session.read_player_view()
    if action == "preview_character_rolls":
        return preview_character_rolls(SimpleNamespace(**request["payload"]))
    if action == "random_character_roll_preview":
        background_id = request.get("background_id")
        background = STARTING_BACKGROUNDS.get(background_id) if background_id else None
        if background_id and background is None:
            raise ValueError("unknown starting background")
        weapon_type = request.get("weapon_type")
        if not isinstance(weapon_type, str) or not weapon_type.strip():
            raise ValueError("weapon_type cannot be blank")
        if background is not None and weapon_type != background.weapon_type:
            raise ValueError("weapon_type does not match the selected background")
        rolls = {
            "talent_roll": secrets.randbelow(100) + 1,
            **{field: secrets.randbelow(100) + 1 for field in ("STR", "AGI", "STA", "DUR", "SENSE")},
            "weapon_affinity_roll": secrets.randbelow(100) + 1,
            "constitution_roll": secrets.randbelow(1000) + 1,
            "yin_yang_roll": secrets.randbelow(100) + 1,
        }
        payload = SimpleNamespace(
            talent_roll=rolls["talent_roll"],
            core_stat_rolls={field: rolls[field] for field in ("STR", "AGI", "STA", "DUR", "SENSE")},
            weapon_type=weapon_type, background_id=background_id,
            weapon_affinity_roll=rolls["weapon_affinity_roll"],
            constitution_roll=rolls["constitution_roll"], yin_yang_roll=rolls["yin_yang_roll"],
        )
        return preview_character_rolls(payload)

    if action == "preview_character_creation_draft":
        state = _local_session.snapshot()
        draft = state.character_creation_draft
        if draft is None:
            return None
        background = STARTING_BACKGROUNDS[draft.background_id]
        rolls = draft.rolls
        preview_payload = SimpleNamespace(
            talent_roll=rolls["talent_roll"],
            core_stat_rolls={field: rolls[field] for field in ("STR", "AGI", "STA", "DUR", "SENSE")},
            weapon_type=background.weapon_type,
            background_id=draft.background_id,
            weapon_affinity_roll=rolls["weapon_affinity_roll"],
            constitution_roll=rolls["constitution_roll"],
            yin_yang_roll=rolls["yin_yang_roll"],
        )
        return {
            "draft": draft.model_dump(mode="json"),
            "preview": preview_character_rolls(preview_payload),
        }
    if action == "read_character_creation_draft":
        state = _local_session.snapshot()
        draft = state.character_creation_draft
        return draft.model_dump(mode="json") if draft is not None else None
    if action == "create_draft":
        actions.create_draft(
            background_id=request["background_id"],
            name=request["name"],
            age=request["age"],
            gender=request["gender"],
            expected_world_tick=expected_tick,
        )
        return _local_snapshot()
    if action == "reroll":
        actions.reroll(request["field"], expected_world_tick=expected_tick)
        return _local_snapshot()
    if action == "confirm":
        actions.confirm(expected_world_tick=expected_tick)
        return _local_snapshot()
    if action == "export_save":
        record = create_local_save_record(
            _local_session.snapshot(),
            rule_version=_local_rule_version,
            world_version=_local_world_version,
            rules_hash=_local_rules_hash,
            save_version=_local_save_version + 1,
            parent_save_id=_local_last_save_id,
        )
        _local_save_version = record.save_version
        _local_last_save_id = record.save_id
        return {"record": record.model_dump(mode="json"), "metadata": {
            "rule_version": _local_rule_version,
            "world_version": _local_world_version,
            "rules_hash": _local_rules_hash,
        }}

    if action == "import_save":
        record_data = request.get("record")
        restored = restore_local_save_record(
            record_data,
            expected_rule_version=_local_rule_version,
            expected_world_version=_local_world_version,
            expected_rules_hash=_local_rules_hash,
        )
        record = SaveRecord.model_validate(record_data)
        candidate_session = GameSession(restored)
        _local_session = candidate_session
        _local_save_version = record.save_version
        _local_last_save_id = record.save_id
        return _local_snapshot()

    if action == "advance_time":
        amount = request.get("shijin", 1)
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 1:
            raise ValueError("shijin must be a positive integer")
        _local_session.advance_time(amount, expected_world_tick=expected_tick)
        return _local_snapshot()
    raise ValueError("unsupported local engine action: " + str(action))
`);
    return pyodide;
  })();
  return runtimePromise;
}

async function handleRequest(message) {
  if (!message || typeof message !== "object" || typeof message.id !== "string") {
    throw new Error("Worker request must include a string id");
  }
  if (!message.payload || typeof message.payload !== "object") {
    throw new Error("Worker request payload is required");
  }
  const pyodide = await initializeRuntime();
  pyodide.globals.set("_local_request_json", JSON.stringify(message.payload));
  const result = await pyodide.runPythonAsync(
    "_local_dispatch(_local_request_json)"
  );
  try {
    self.postMessage({ id: message.id, ok: true, result: result.toJs({ dict_converter: Object.fromEntries }) });
  } finally {
    result.destroy();
    pyodide.globals.delete("_local_request_json");
  }
}

self.addEventListener("message", event => {
  const message = event.data;
  requestQueue = requestQueue
    .then(() => handleRequest(message))
    .catch(error => {
      self.postMessage({
        id: message && typeof message.id === "string" ? message.id : null,
        ok: false,
        error: error && error.message ? error.message : String(error),
      });
    });
});
