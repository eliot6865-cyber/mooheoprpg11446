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
from app.rules.combat import WEAPON_AFFINITY_TYPES, WEAPON_AFFINITY_ROLL_FIELDS
from app.services.session import GameSession
from app.services.player_character_creation_actions import PlayerCharacterCreationActions
from app.rules.economy import calculate_market_price_wen, calculate_barter_value_delta_wen
from uuid import uuid4
from app.domain.calendar import format_world_datetime
from app.domain.models import EventRecord
from app.services.player_quest_actions import PlayerQuestActions
from app.services.player_progression_actions import PlayerProgressionActions
from app.services.player_travel_actions import PlayerTravelActions
from app.services.player_training_actions import PlayerTrainingActions
from app.services.player_opportunity_actions import PlayerOpportunityActions
from app.services.player_injury_actions import PlayerInjuryActions
from app.services.player_combat_actions import PlayerCombatActions
from app.services.player_inventory_actions import PlayerInventoryActions
from app.services.player_currency_actions import PlayerCurrencyActions
from app.services.player_family_actions import PlayerFamilyActions
from app.services.player_information_actions import PlayerInformationActions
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
    if action == "market_quote":
        payload = request["payload"]
        quote = calculate_market_price_wen(base_price_wen=payload["base_price_wen"], supply_index=payload["supply_index"], demand_index=payload["demand_index"], regional_price_index_percent=payload.get("regional_price_index_percent", 100))
        return {"quote_wen": quote, **payload, "regional_price_index_percent": payload.get("regional_price_index_percent", 100), "reference_only": True}
    if action == "barter_compare":
        payload = request["payload"]
        delta = calculate_barter_value_delta_wen(offered_values_wen=payload["offered_values_wen"], requested_values_wen=payload["requested_values_wen"])
        return {"offered_total_wen": sum(payload["offered_values_wen"]), "requested_total_wen": sum(payload["requested_values_wen"]), "offered_minus_requested_wen": delta, "reference_only": True}
    if action == "preview_character_rolls":
        return preview_character_rolls(SimpleNamespace(**request["payload"]))
    if action == "random_character_roll_preview":
        background_id = request.get("background_id")
        background = STARTING_BACKGROUNDS.get(background_id) if background_id else None
        if background_id and background is None:
            raise ValueError("unknown starting background")
        weapon_type = background.weapon_type if background is not None else "검"
        weapon_affinity_rolls = {
            kind: secrets.randbelow(100) + 1 for kind in WEAPON_AFFINITY_TYPES
        }
        rolls = {
            "talent_roll": secrets.randbelow(100) + 1,
            **{field: secrets.randbelow(100) + 1 for field in ("STR", "AGI", "STA", "DUR", "SENSE")},
            "weapon_affinity_roll": weapon_affinity_rolls[weapon_type],
            **{WEAPON_AFFINITY_ROLL_FIELDS[kind]: roll for kind, roll in weapon_affinity_rolls.items()},
            "constitution_roll": secrets.randbelow(1000) + 1,
            "yin_yang_roll": secrets.randbelow(100) + 1,
        }
        payload = SimpleNamespace(
            talent_roll=rolls["talent_roll"],
            core_stat_rolls={field: rolls[field] for field in ("STR", "AGI", "STA", "DUR", "SENSE")},
            weapon_type=weapon_type, background_id=background_id,
            weapon_affinity_roll=rolls["weapon_affinity_roll"],
            weapon_affinity_rolls=weapon_affinity_rolls,
            constitution_roll=rolls["constitution_roll"], yin_yang_roll=rolls["yin_yang_roll"],
        )
        result = preview_character_rolls(payload)
        result["roll_source"] = "browser_local_secure_random"
        return result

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
            weapon_affinity_rolls={
                kind: rolls[field] for kind, field in WEAPON_AFFINITY_ROLL_FIELDS.items()
            } if all(field in rolls for field in WEAPON_AFFINITY_ROLL_FIELDS.values()) else {background.weapon_type: rolls["weapon_affinity_roll"]},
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

    if action == "recover":
        PlayerProgressionActions(_local_session).recover(request["activity"], request["elapsed_shijin"], meditation_method_id=request.get("meditation_method_id"), expected_world_tick=expected_tick)
        return {"recovered": True, "activity": request["activity"], "elapsed_shijin": request["elapsed_shijin"], "player": _local_session.read_player_view()}
    if action == "accept_quest":
        PlayerQuestActions(_local_session).accept(request["quest_id"], expected_world_tick=expected_tick)
        return {"accepted": True, "quest_id": request["quest_id"], "player": _local_session.read_player_view()}
    if action == "abandon_quest":
        PlayerQuestActions(_local_session).update_participation(request["quest_id"], "포기", expected_world_tick=expected_tick)
        return {"abandoned": True, "quest_id": request["quest_id"], "player": _local_session.read_player_view()}
    if action == "complete_quest":
        state = PlayerQuestActions(_local_session).complete_from_evidence(request["quest_id"], expected_world_tick=expected_tick)
        quest = next(item for item in state.quests if item.quest_id == request["quest_id"])
        participant = next(item for item in state.quest_participations if item.quest_id == request["quest_id"] and item.character_id == state.player.character_id)
        return {"completed": True, "participant_status": participant.status, "quest_status": quest.status, "player": _local_session.read_player_view()}
    if action == "claim_quest_item_reward":
        state = PlayerQuestActions(_local_session).claim_canonical_item_reward(request["quest_id"], expected_world_tick=expected_tick)
        player_id = state.player.character_id
        quest = next(item for item in state.quests if item.quest_id == request["quest_id"])
        reward_ids = set(quest.rewards.get("item_reward_definition_ids", [])) if isinstance(quest.rewards, dict) else set()
        claims = [item.model_dump() for item in state.quest_item_reward_claims if item.quest_id == request["quest_id"] and item.character_id == player_id and item.reward_definition_id in reward_ids]
        claimed_ids = {item["item_id"] for item in claims if item["item_id"] is not None}
        items = [item.model_dump() for item in state.items if item.item_id in claimed_ids]
        return {"claimed": True, "quest_id": request["quest_id"], "claims": claims, "items": items, "claim": claims[0] if len(claims) == 1 else None, "item": items[0] if len(items) == 1 else None, "player": _local_session.read_player_view()}
    if action == "train":
        PlayerTrainingActions(_local_session).train(request["training_type"], request["target_id"], elapsed_shijin=request["elapsed_shijin"], technique_id=request.get("technique_id"), expected_world_tick=expected_tick)
        return {"trained": True, "elapsed_shijin": request["elapsed_shijin"], "training_type": request["training_type"], "target_id": request["target_id"], "player": _local_session.read_player_view()}
    if action == "travel_start":
        PlayerTravelActions(_local_session).start_travel(request["destination_location_id"], quest_id=request.get("quest_id"), expected_world_tick=expected_tick)
        return {"travel_started": True, "player": _local_session.read_player_view()}
    if action == "travel_stop":
        PlayerTravelActions(_local_session).stop_travel(expected_world_tick=expected_tick)
        return {"travel_stopped": True, "player": _local_session.read_player_view()}
    if action == "opportunity_discover":
        PlayerOpportunityActions(_local_session).discover(request["opportunity_id"], quest_id=request.get("quest_id"), expected_world_tick=expected_tick)
        return {"discovered": True, "opportunity_id": request["opportunity_id"], "player": _local_session.read_player_view()}
    if action == "opportunity_acquire":
        PlayerOpportunityActions(_local_session).acquire(request["opportunity_id"], quest_id=request.get("quest_id"), expected_world_tick=expected_tick)
        return {"acquired": True, "opportunity_id": request["opportunity_id"], "player": _local_session.read_player_view()}
    if action == "injury_record_condition":
        PlayerInjuryActions(_local_session).record_medical_treatment_condition(request["injury_id"], request["condition"], expected_world_tick=expected_tick)
        return {"recorded": True, "injury_id": request["injury_id"], "condition": request["condition"], "player": _local_session.read_player_view()}
    if action == "injury_use_item":
        PlayerInjuryActions(_local_session).use_treatment_item(request["injury_id"], request["condition"], request["item_id"], expected_world_tick=expected_tick)
        return {"item_consumed": True, "injury_id": request["injury_id"], "condition": request["condition"], "item_id": request["item_id"], "player": _local_session.read_player_view()}
    if action == "injury_begin_treatment":
        PlayerInjuryActions(_local_session).begin_treatment(request["injury_id"], expected_world_tick=expected_tick)
        return {"treatment_started": True, "injury_id": request["injury_id"], "player": _local_session.read_player_view()}
    if action == "injury_complete_treatment":
        PlayerInjuryActions(_local_session).complete_treatment(request["injury_id"], expected_world_tick=expected_tick)
        return {"treatment_completed": True, "injury_id": request["injury_id"], "player": _local_session.read_player_view()}
    if action == "share_information":
        state = _local_session.snapshot()
        token = str(uuid4())
        transmission_id = "player-transmission:" + token
        event_id = "player-transmission-event:" + token
        PlayerInformationActions(_local_session).transmit(request["recipient_id"], transmission_id=transmission_id, source_information_id=request["source_information_id"], mode="정확전달", event_id=event_id, occurred_at=format_world_datetime(state.world_tick_shijin), expected_world_tick=expected_tick)
        return {"transmitted": True, "transmission_id": transmission_id, "mode": "정확전달", "recipient_belief": "보류", "player": _local_session.read_player_view()}
    if action == "gift_currency":
        state = _local_session.snapshot()
        token = str(uuid4())
        transaction_id = "player-gift:" + token
        event = EventRecord(event_id="player-gift-event:" + token, occurred_at=format_world_datetime(state.world_tick_shijin), location=state.player.location, cause="플레이어의 자발적 증여", related_entities=[state.player.character_id, request["recipient_id"]], event_type="화폐 이동", result=str(request["amount_wen"]) + "문 지급")
        PlayerCurrencyActions(_local_session).transfer(request["recipient_id"], transaction_id=transaction_id, amount_wen=request["amount_wen"], transaction_type="증여", event=event, expected_world_tick=expected_tick)
        return {"transferred": True, "transaction_id": transaction_id, "amount_wen": request["amount_wen"], "transaction_type": "증여", "player": _local_session.read_player_view()}
    if action == "transfer_item":
        state = _local_session.snapshot()
        player_id = state.player.character_id
        recipient_id = request["recipient_id"]
        if recipient_id == player_id: raise ValueError("cannot give an item to the player themself")
        item = next((entry for entry in state.items if entry.item_id == request["item_id"]), None)
        recipient = next((entry for entry in state.npcs if entry.character_id == recipient_id), None)
        if item is None: raise ValueError("item not found")
        if recipient is None: raise ValueError("recipient NPC not found")
        if item.owner_id != player_id or item.holder_id != player_id: raise ValueError("player must both own and hold the item to give it")
        def _location_id(value):
            if isinstance(value, str): return value
            if isinstance(value, dict) and isinstance(value.get("location_id"), str): return value["location_id"]
            return None
        player_location = _location_id(state.player.location)
        if not player_location or player_location != _location_id(recipient.location) or player_location != _location_id(item.current_location):
            raise ValueError("player, recipient, and item must be at the same known location")
        token = str(uuid4())
        event = EventRecord(event_id="player-item-gift-event:" + token, occurred_at=format_world_datetime(state.world_tick_shijin), location=item.current_location, cause="플레이어의 자발적 물품 증여", related_entities=[player_id, recipient_id, request["item_id"]], event_type="물품 소유·보유 상태 변경", result="증여로 소유권 및 보유권 이전")
        updated = PlayerInventoryActions(_local_session).transfer(request["item_id"], event=event, transfer_kind="증여", new_owner_id=recipient_id, new_holder_id=recipient_id, new_location=item.current_location, expected_world_tick=expected_tick)
        transferred_item = next(entry for entry in updated.items if entry.item_id == request["item_id"])
        return {"transferred": True, "item_id": request["item_id"], "recipient_id": recipient_id, "transfer_kind": "증여", "item": transferred_item.model_dump(), "player": _local_session.read_player_view()}
    if action == "create_family":
        state = _local_session.snapshot()
        token = str(uuid4())
        family_id = "player-family:" + token
        event = EventRecord(event_id="player-family-event:" + token, occurred_at=format_world_datetime(state.world_tick_shijin), location=state.player.location, cause="플레이어의 가문 창설", related_entities=[state.player.character_id], event_type="가문 창설", result=request["name"] + " 가문 창설")
        PlayerFamilyActions(_local_session).create_family(family_id=family_id, name=request["name"], event=event, expected_world_tick=expected_tick)
        return {"created": True, "family_id": family_id, "name": request["name"], "player": _local_session.read_player_view()}
    if action == "combat_start":
        state = _local_session.snapshot()
        opponent_ids = [request["target_id"], *(request.get("opponent_ids") or [])]
        targets = {npc.character_id: npc for npc in state.npcs if npc.character_id in set(opponent_ids)}
        if set(targets) != set(opponent_ids): raise ValueError("one or more opponent NPCs were not found")
        location = state.player.location
        location_id = location if isinstance(location, str) else (location.get("location_id") if isinstance(location, dict) else None)
        if not isinstance(location_id, str) or not location_id: raise ValueError("player location is not resolved")
        PlayerCombatActions(_local_session).start_encounter(encounter_id="player-combat:" + str(uuid4()), participant_ids=[state.player.character_id, *opponent_ids], location_id=location_id, occurred_at=format_world_datetime(state.world_tick_shijin), quest_id=request.get("quest_id"), expected_world_tick=expected_tick)
        return {"started": True, "participant_count": len(opponent_ids) + 1, "player": _local_session.read_player_view()}
    if action == "combat_attack":
        PlayerCombatActions(_local_session).attack(encounter_id=request["encounter_id"], target_id=request["target_id"], martial_art_id=request["martial_art_id"], technique_id=request["technique_id"], quest_id=request.get("quest_id"), expected_world_tick=expected_tick)
        return {"resolved": True, "player": _local_session.read_player_view()}
    if action == "combat_activate_defense":
        PlayerCombatActions(_local_session).activate_defense(encounter_id=request["encounter_id"], martial_art_id=request["martial_art_id"], technique_id=request["technique_id"], expected_world_tick=expected_tick)
        return {"activated": True, "player": _local_session.read_player_view()}
    if action == "combat_activate_passive_defense":
        PlayerCombatActions(_local_session).activate_passive_defense(encounter_id=request["encounter_id"], martial_art_id=request["martial_art_id"], technique_id=request["technique_id"], expected_world_tick=expected_tick)
        return {"activated": True, "player": _local_session.read_player_view()}
    if action == "combat_npc_turn":
        PlayerCombatActions(_local_session).take_npc_turn(encounter_id=request["encounter_id"], expected_world_tick=expected_tick)
        return {"advanced": True, "player": _local_session.read_player_view()}
    if action == "combat_retreat":
        PlayerCombatActions(_local_session).retreat(encounter_id=request["encounter_id"], destination_location_id=request["destination_location_id"], expected_world_tick=expected_tick)
        return {"resolved": True, "player": _local_session.read_player_view()}
    if action == "combat_respond":
        PlayerCombatActions(_local_session).respond_to_npc_attack(encounter_id=request["encounter_id"], response=request["response"], martial_art_id=request.get("martial_art_id"), technique_id=request.get("technique_id"), counter_martial_art_id=request.get("counter_martial_art_id"), counter_technique_id=request.get("counter_technique_id"), expected_world_tick=expected_tick)
        return {"resolved": True, "player": _local_session.read_player_view()}
    if action == "combat_recover_status":
        PlayerCombatActions(_local_session).recover_status_condition(encounter_id=request["encounter_id"], condition_id=request["condition_id"], expected_world_tick=expected_tick)
        return {"resolved": True, "player": _local_session.read_player_view()}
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
  try {
    // JSON serialization preserves Python None as JSON null. Pyodide's generic
    // object conversion can otherwise turn optional values into undefined,
    // which would silently drop required nullable fields from local saves.
    const resultJson = await pyodide.runPythonAsync(
      "json.dumps(_local_dispatch(_local_request_json), ensure_ascii=False, default=str)"
    );
    self.postMessage({ id: message.id, ok: true, result: JSON.parse(String(resultJson)) });
  } finally {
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
