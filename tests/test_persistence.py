from decimal import Decimal

import pytest

from app.domain.models import CharacterRecord, EventRecord, GameState, InformationRecord, ItemRecord, RelationshipRecord, SaveRecord
from app.services.persistence import SQLiteSaveStore, restore_verified_game_state


def save_record(save_id, *, parent=None, rollback=None, validation="미검증"):
    return SaveRecord(
        save_id=save_id,
        save_version=1,
        created_at="2026-12-11T00:00:00Z",
        in_game_datetime="서기 900년 1월 1일 자시",
        parent_save_id=parent,
        rule_version="1.1",
        world_version="2.0",
        validation_result=validation,
        rollback_save_id=rollback,
        state=GameState(),
    )


def test_sqlite_save_store_round_trips_complete_save_record(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    record = save_record("save-one")
    store.save("account-a", record)

    loaded = store.load("account-a", "save-one")
    assert loaded.model_dump() == record.model_dump()
    assert [item.save_id for item in store.list_saves("account-a")] == ["save-one"]


def test_sqlite_save_store_isolates_accounts_and_save_id_namespaces(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    account_a = save_record("same-save-id")
    account_b = save_record("same-save-id", validation="검증 대기")

    store.save("account-a", account_a)
    store.save("account-b", account_b)

    assert store.load("account-a", "same-save-id").validation_result == "미검증"
    assert store.load("account-b", "same-save-id").validation_result == "검증 대기"
    assert len(store.list_saves("account-a")) == 1
    assert len(store.list_saves("account-b")) == 1


def test_sqlite_save_store_is_append_only_and_rejects_duplicate_ids(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    store.save("account-a", save_record("save-one"))
    with pytest.raises(ValueError, match="save ID already exists"):
        store.save("account-a", save_record("save-one", validation="검증 대기"))
    assert len(store.list_saves("account-a")) == 1
    assert store.load("account-a", "save-one").validation_result == "미검증"


def test_sqlite_save_store_requires_parent_and_rollback_references_in_same_account(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    with pytest.raises(ValueError, match="parent/rollback save is missing"):
        store.save("account-a", save_record("orphan", parent="missing-parent"))
    with pytest.raises(ValueError, match="parent/rollback save is missing"):
        store.save("account-a", save_record("orphan-rollback", rollback="missing-rollback"))

    store.save("account-a", save_record("base"))
    store.save(
        "account-a",
        save_record("child", parent="base", rollback="base"),
    )
    assert store.load("account-a", "child").parent_save_id == "base"
    assert store.load("account-a", "child").rollback_save_id == "base"


def test_sqlite_save_store_does_not_expose_another_accounts_saves(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    store.save("account-a", save_record("private-save"))
    with pytest.raises(KeyError, match="save not found"):
        store.load("account-b", "private-save")
    assert store.list_saves("account-b") == []


def test_sqlite_save_store_rejects_blank_account_or_save_ids(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    with pytest.raises(ValueError, match="account_id"):
        store.save("   ", save_record("save-one"))
    store.save("account-a", save_record("save-one"))
    with pytest.raises(ValueError, match="save_id"):
        store.load("account-a", " ")



def test_sqlite_save_store_rejects_parent_reference_from_another_account(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    store.save("account-a", save_record("account-a-base"))
    with pytest.raises(ValueError, match="parent/rollback save is missing"):
        store.save(
            "account-b",
            save_record("account-b-child", parent="account-a-base"),
        )
    assert store.list_saves("account-b") == []



def test_sqlite_save_store_preserves_decimal_item_weight(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    record = save_record("save-decimal-weight")
    item = ItemRecord(
        item_id="item-decimal",
        category="잡화",
        name="정밀 무게 물품",
        quantity=1,
        weight=Decimal("1.25"),
    )
    state = record.state.model_copy(update={"items": [item]})
    record = record.model_copy(update={"state": state})
    store.save("account-a", record)

    loaded = store.load("account-a", "save-decimal-weight")
    assert isinstance(loaded.state.items[0].weight, Decimal)
    assert loaded.state.items[0].weight == Decimal("1.25")



def test_sqlite_save_store_rejects_ephemeral_memory_database_path():
    with pytest.raises(ValueError, match="persistent file"):
        SQLiteSaveStore(":memory:")


def verified_save_record(save_id):
    return save_record(save_id).model_copy(update={
        "validation_result": "검증 통과",
        "rules_hash": "sha256:canonical-rules",
        "validator_version": "validator-1",
        "validation_execution_id": "validation-run-1",
        "last_validated_at": "2026-12-11T00:00:00Z",
    })


def test_restore_verified_game_state_requires_validation_and_matching_versions(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    store.save("account-a", save_record("unverified"))
    with pytest.raises(ValueError, match="only externally verified"):
        restore_verified_game_state(
            store, "account-a", "unverified",
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash="sha256:canonical-rules",
        )

    record = verified_save_record("verified")
    store.save("account-a", record)
    restored = restore_verified_game_state(
        store, "account-a", "verified",
        expected_rule_version="1.1",
        expected_world_version="2.0",
        expected_rules_hash="sha256:canonical-rules",
        expected_validator_version="validator-1",
    )
    assert restored.model_dump() == record.state.model_dump()
    assert restored is not record.state


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"expected_rule_version": "2.0"}, "rule version"),
        ({"expected_world_version": "3.0"}, "world version"),
        ({"expected_rules_hash": "sha256:other"}, "rules hash"),
        ({"expected_validator_version": "validator-2"}, "validator version"),
    ],
)
def test_restore_verified_game_state_rejects_mismatched_validation_context(tmp_path, kwargs, message):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    store.save("account-a", verified_save_record("verified"))
    expected = {
        "expected_rule_version": "1.1",
        "expected_world_version": "2.0",
        "expected_rules_hash": "sha256:canonical-rules",
        "expected_validator_version": "validator-1",
    }
    expected.update(kwargs)
    with pytest.raises(ValueError, match=message):
        restore_verified_game_state(store, "account-a", "verified", **expected)


def test_sqlite_save_store_database_rejects_direct_update_and_delete(tmp_path):
    import sqlite3

    database_path = tmp_path / "immutable-saves.sqlite3"
    store = SQLiteSaveStore(database_path)
    store.save("account-a", save_record("immutable-save"))

    connection = sqlite3.connect(database_path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE saves SET validation_result = ? WHERE account_id = ? AND save_id = ?",
                ("검증 통과", "account-a", "immutable-save"),
            )
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM saves WHERE account_id = ? AND save_id = ?",
                ("account-a", "immutable-save"),
            )
        connection.rollback()
    finally:
        connection.close()

    persisted = store.load("account-a", "immutable-save")
    assert persisted.validation_result == "미검증"
    assert [item.save_id for item in store.list_saves("account-a")] == ["immutable-save"]


def test_sqlite_save_store_reinstalls_append_only_triggers_on_reopen(tmp_path):
    import sqlite3

    database_path = tmp_path / "reopened-saves.sqlite3"
    first_store = SQLiteSaveStore(database_path)
    first_store.save("account-a", save_record("survives-reopen"))

    # Reinitialization must preserve existing rows and ensure the immutability
    # guards exist for databases created by an earlier application process.
    reopened_store = SQLiteSaveStore(database_path)
    connection = sqlite3.connect(database_path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE saves SET payload_json = '{}' WHERE account_id = ? AND save_id = ?",
                ("account-a", "survives-reopen"),
            )
    finally:
        connection.close()

    assert reopened_store.load("account-a", "survives-reopen").save_id == "survives-reopen"


def test_sqlite_save_store_concurrent_distinct_appends_preserve_every_record(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    store = SQLiteSaveStore(tmp_path / "concurrent-distinct-saves.sqlite3")
    workers = 8
    start = Barrier(workers)

    def append_distinct(index):
        start.wait(timeout=10)
        store.save("account-a", save_record(f"save-{index}"))
        return f"save-{index}"

    with ThreadPoolExecutor(max_workers=workers) as executor:
        saved_ids = list(executor.map(append_distinct, range(workers)))

    persisted_ids = [record.save_id for record in store.list_saves("account-a")]
    assert set(persisted_ids) == set(saved_ids)
    assert len(persisted_ids) == workers


def test_sqlite_save_store_concurrent_duplicate_append_has_exactly_one_winner(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    store = SQLiteSaveStore(tmp_path / "concurrent-saves.sqlite3")
    workers = 8
    start = Barrier(workers)

    def append_same_id(index):
        start.wait(timeout=10)
        try:
            store.save(
                "account-a",
                save_record(f"shared-save-id").model_copy(
                    update={"change_summary": {"attempt": index}}
                ),
            )
            return "saved"
        except ValueError as exc:
            assert "save ID already exists" in str(exc)
            return "duplicate"

    with ThreadPoolExecutor(max_workers=workers) as executor:
        outcomes = list(executor.map(append_same_id, range(workers)))

    assert outcomes.count("saved") == 1
    assert outcomes.count("duplicate") == workers - 1
    persisted = store.list_saves("account-a")
    assert len(persisted) == 1
    assert persisted[0].save_id == "shared-save-id"


def test_create_unverified_save_record_uses_canonical_clock_and_detached_state():
    from app.domain.calendar import format_world_datetime
    from app.services.persistence import create_unverified_save_record

    state = GameState(
        world_tick_shijin=3,
        world_state={"marker": "source"},
    )
    record = create_unverified_save_record(
        save_id="caller-supplied-save-id",
        save_version=2,
        created_at="2026-12-12T09:00:00+09:00",
        rule_version="1.1",
        world_version="2.0",
        parent_save_id="prior-save",
        change_summary={"reason": "test"},
        state=state,
    )

    assert record.save_id == "caller-supplied-save-id"
    assert record.save_version == 2
    assert record.parent_save_id == "prior-save"
    assert record.in_game_datetime == format_world_datetime(3)
    assert record.validation_result == "미검증"
    assert record.rules_hash is None
    assert record.validator_version is None
    assert record.state == state
    assert record.state is not state

    record.state.world_state["mutated"] = True
    assert state.world_state == {"marker": "source"}


def test_create_unverified_save_record_rejects_unvalidated_state_input():
    from app.services.persistence import create_unverified_save_record

    with pytest.raises(TypeError, match="validated GameState"):
        create_unverified_save_record(
            save_id="invalid-state",
            save_version=1,
            created_at="2026-12-12T00:00:00Z",
            rule_version="1.1",
            world_version="2.0",
            state={"world_tick_shijin": 0},
        )


def test_latest_save_is_account_scoped_and_returns_last_appended_snapshot(tmp_path):
    store = SQLiteSaveStore(tmp_path / "latest-save.sqlite3")
    store.save("account-a", save_record("a-first"))
    store.save("account-b", save_record("b-only"))
    store.save("account-a", save_record("a-latest", validation="검증 대기"))

    assert store.latest_save("account-a").save_id == "a-latest"
    assert store.latest_save("account-a").validation_result == "검증 대기"
    assert store.latest_save("account-b").save_id == "b-only"
    assert store.latest_save("account-empty") is None


def test_create_unverified_save_record_revalidates_mutable_game_state():
    from app.services.persistence import create_unverified_save_record

    state = GameState(world_tick_shijin=1)
    # Pydantic models are mutable; a previously valid instance can be altered
    # after construction unless the persistence boundary validates it again.
    state.world_tick_shijin = -1

    with pytest.raises(ValueError):
        create_unverified_save_record(
            save_id="mutated-state",
            save_version=1,
            created_at="2026-12-12T00:00:00Z",
            rule_version="1.1",
            world_version="2.0",
            state=state,
        )


def test_verified_save_restore_preserves_quest_event_provenance(tmp_path):
    store = SQLiteSaveStore(tmp_path / "quest-provenance.sqlite3")
    base = verified_save_record("quest-evidence-save")
    event = EventRecord(
        event_id="quest-evidence-event",
        occurred_at="서기 900년 1월 1일 자시",
        cause="검증된 플레이어 행동",
        related_entities=["quest-1", "player-1", "opportunity-1"],
        event_type="기연 발견",
        result="발견",
        quest_id="quest-1",
        actor_id="player-1",
    )
    state = base.state.model_copy(update={"events": [event]})
    record = base.model_copy(update={"state": state})
    store.save("account-a", record)

    restored = restore_verified_game_state(
        store, "account-a", "quest-evidence-save",
        expected_rule_version="1.1",
        expected_world_version="2.0",
        expected_rules_hash="sha256:canonical-rules",
        expected_validator_version="validator-1",
    )
    restored_event = restored.events[0]
    assert restored_event.quest_id == "quest-1"
    assert restored_event.actor_id == "player-1"
    assert restored_event.related_entities == ["quest-1", "player-1", "opportunity-1"]
    assert restored.model_dump() == state.model_dump()



def test_private_information_warfare_state_survives_sqlite_restart_and_verified_restore(tmp_path):
    from app.services.information import transmit_information
    from app.services.npc_autonomy import generate_npc_faction_information_plans

    sender = CharacterRecord(
        character_id="persist-leak-sender", name="정보망 발신자",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    observer = CharacterRecord(
        character_id="persist-leak-observer", name="방첩 동료",
        faction={"faction_id": "blood_shadow_tower"}, location="place-a", hp=100,
    )
    recipient = CharacterRecord(
        character_id="persist-leak-recipient", name="외부 수신자",
        faction={"faction_id": "murim_alliance"}, location="place-a", hp=100,
    )
    source_event = EventRecord(
        event_id="persist-private-source", occurred_at="서기 900년 1월 1일 자시",
        related_entities=[sender.character_id, "private-subject"],
        event_type="비밀 정보", actor_id=sender.character_id,
        information_visibility="비공개",
    )
    info = InformationRecord(
        information_id="persist-private-info", subject_id="private-subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="비공개", summary="저장되어야 하는 내부 비밀",
        known_by=[sender.character_id, observer.character_id],
    )
    state = GameState(
        npcs=[sender, observer, recipient],
        events=[source_event],
        information=[info],
        world_tick_shijin=0,
    )
    state = transmit_information(
        state,
        transmission_id="persist-private-leak",
        source_information_id=info.information_id,
        sender_id=sender.character_id,
        recipient_id=recipient.character_id,
        mode="유출",
        event_id="persist-private-leak-event",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
        resulting_information_id="persist-private-leak-copy",
        transmitted_summary=info.summary,
        recipient_belief="보류",
    )
    state = generate_npc_faction_information_plans(
        state, current_shijin=0, occurred_at="서기 900년 1월 1일 자시",
    )

    record = verified_save_record("information-war-save").model_copy(update={"state": state})
    database_path = tmp_path / "information-war.sqlite3"
    first_store = SQLiteSaveStore(database_path)
    first_store.save("account-a", record)

    reopened_store = SQLiteSaveStore(database_path)
    restored = restore_verified_game_state(
        reopened_store,
        "account-a",
        "information-war-save",
        expected_rule_version="1.1",
        expected_world_version="2.0",
        expected_rules_hash="sha256:canonical-rules",
        expected_validator_version="validator-1",
    )
    restored_source = next(item for item in restored.information if item.information_id == info.information_id)
    restored_leak = next(item for item in restored.information_transmissions if item.transmission_id == "persist-private-leak")
    leak_event = next(event for event in restored.events if event.event_id == "persist-private-leak-event")
    detection = next(event for event in restored.events if event.event_type == "NPC 정보 유출 탐지")

    assert restored_source.visibility == "비공개"
    assert restored_source.summary == info.summary
    assert recipient.character_id not in restored_source.known_by
    assert restored_leak.mode == "유출"
    assert leak_event.information_visibility == "비공개"
    assert info.information_id not in leak_event.related_entities
    assert detection.information_visibility == "비공개"
    assert detection.actor_id == observer.character_id
