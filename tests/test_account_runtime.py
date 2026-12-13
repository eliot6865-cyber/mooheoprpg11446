import pytest

from app.services.account_runtime import AccountSessionRegistry, UnverifiedSaveOnRestart


def test_account_session_registry_autosaves_every_committed_transition(tmp_path):
    database = tmp_path / "account-saves.sqlite3"
    registry = AccountSessionRegistry(database)
    session = registry.get_or_create("kakao:12345")

    first = session.apply(
        lambda state: state.model_copy(update={"world_state": {"marker": "first"}})
    )
    second = session.apply(
        lambda state: state.model_copy(update={"world_state": {"marker": "second"}})
    )

    assert second.world_state["marker"] == "second"
    assert registry.save_count("kakao:12345") == 2
    assert registry.pending_validation_count() == 1

    from app.services.persistence import SQLiteSaveStore

    store = SQLiteSaveStore(database)
    records = store.list_saves("kakao:12345")
    assert [record.save_version for record in records] == [1, 2]
    assert records[0].validation_result == "미검증"
    assert records[1].validation_result == "미검증"
    assert records[1].parent_save_id == records[0].save_id
    assert records[0].state.world_state == first.world_state
    assert records[1].state.world_state == second.world_state


def test_account_session_registry_never_activates_unverified_save_after_restart(tmp_path):
    database = tmp_path / "restart-gate.sqlite3"
    first_process = AccountSessionRegistry(database)
    session = first_process.get_or_create("kakao:23456")
    session.apply(
        lambda state: state.model_copy(update={"world_state": {"saved": True}})
    )

    restarted_process = AccountSessionRegistry(database)
    with pytest.raises(UnverifiedSaveOnRestart, match="not externally verified"):
        restarted_process.get_or_create("kakao:23456")


def test_account_session_registry_isolates_accounts_and_validates_identity(tmp_path):
    registry = AccountSessionRegistry(tmp_path / "isolation.sqlite3")
    a = registry.get_or_create("kakao:34567")
    b = registry.get_or_create("kakao:45678")
    a.apply(lambda state: state.model_copy(update={"world_state": {"owner": "a"}}))

    assert a.snapshot().world_state == {"owner": "a"}
    assert b.snapshot().world_state == {}
    assert registry.save_count("kakao:34567") == 1
    assert registry.save_count("kakao:45678") == 0
    assert registry.pending_validation_count() == 1
    with pytest.raises(ValueError, match="authenticated Kakao"):
        registry.get_or_create("not-an-authenticated-account")


def test_account_session_registry_rejects_ephemeral_or_blank_database_paths():
    with pytest.raises(ValueError, match="persistent SQLite file"):
        AccountSessionRegistry(":memory:")
    with pytest.raises(ValueError, match="persistent SQLite file"):
        AccountSessionRegistry("   ")

def test_save_summaries_expose_metadata_but_never_snapshot_state(tmp_path):
    registry = AccountSessionRegistry(tmp_path / "save-summaries.sqlite3")
    session = registry.get_or_create("kakao:56789")
    session.apply(lambda state: state.model_copy(update={"world_state": {"private_marker": "do-not-expose"}}))

    summaries = registry.list_save_summaries("kakao:56789")
    assert len(summaries) == 1
    assert summaries[0]["save_version"] == 1
    assert summaries[0]["validation_result"] == "미검증"
    assert "state" not in summaries[0]
    assert "private_marker" not in str(summaries[0])
    assert registry.list_save_summaries("kakao:67890") == []



def _verified_save_record(save_id, save_version, state, *, parent_save_id=None):
    from app.domain.models import SaveRecord
    from app.domain.calendar import format_world_datetime

    return SaveRecord(
        save_id=save_id,
        save_version=save_version,
        created_at="2026-12-12T00:00:00Z",
        in_game_datetime=format_world_datetime(state.world_tick_shijin),
        parent_save_id=parent_save_id,
        rule_version="1.1",
        world_version="2.0",
        rules_hash="sha256:active-canonical-rules",
        validator_version="validator-1",
        validation_execution_id=f"validation:{save_id}",
        last_validated_at="2026-12-12T00:00:00Z",
        validation_result="검증 통과",
        state=state,
    )


def test_account_session_registry_activates_latest_verified_save_after_restart(tmp_path):
    from app.domain.models import GameState
    from app.services.persistence import SQLiteSaveStore

    database = tmp_path / "verified-restart.sqlite3"
    account = "kakao:77881"
    first_process = AccountSessionRegistry(database)
    first_process.get_or_create(account)

    state = GameState(world_state={"restored": "verified-state"})
    store = SQLiteSaveStore(database)
    store.save(account, _verified_save_record("verified-save", 1, state))

    restarted = AccountSessionRegistry(
        database,
        expected_rules_hash="sha256:active-canonical-rules",
        expected_validator_version="validator-1",
    )
    session = restarted.get_or_create(account)

    assert session.snapshot().world_state == {"restored": "verified-state"}
    assert restarted.save_count(account) == 1
    assert restarted.pending_validation_count() == 0


def test_account_session_registry_rolls_back_atomically_and_records_target(tmp_path):
    from app.domain.models import GameState
    from app.services.persistence import SQLiteSaveStore

    database = tmp_path / "verified-rollback.sqlite3"
    account = "kakao:88991"
    registry = AccountSessionRegistry(
        database,
        expected_rules_hash="sha256:active-canonical-rules",
        expected_validator_version="validator-1",
    )
    session = registry.get_or_create(account)
    store = SQLiteSaveStore(database)

    target_state = GameState(world_state={"checkpoint": "before"})
    target = _verified_save_record("verified-checkpoint", 1, target_state)
    store.save(account, target)
    session.apply(
        lambda state: state.model_copy(update={"world_state": {"checkpoint": "after"}})
    )
    before_rollback = store.latest_save(account)
    assert before_rollback is not None
    assert before_rollback.validation_result == "미검증"
    assert session.snapshot().world_state == {"checkpoint": "after"}

    rolled_back = registry.rollback_to_configured_verified_save(
        account,
        target.save_id,
    )

    assert rolled_back.snapshot().world_state == {"checkpoint": "before"}
    latest = store.latest_save(account)
    assert latest is not None
    assert latest.validation_result == "롤백 완료"
    assert latest.rollback_save_id == target.save_id
    assert latest.parent_save_id == before_rollback.save_id
    assert latest.state.world_state == {"checkpoint": "before"}

    restarted = AccountSessionRegistry(
        database,
        expected_rules_hash="sha256:active-canonical-rules",
        expected_validator_version="validator-1",
    )
    restored_after_restart = restarted.get_or_create(account)
    assert restored_after_restart.snapshot().world_state == {"checkpoint": "before"}


def test_account_session_registry_rejects_rollback_to_unverified_save_without_mutation(tmp_path):
    from app.services.persistence import SQLiteSaveStore

    database = tmp_path / "reject-unverified-rollback.sqlite3"
    account = "kakao:99001"
    registry = AccountSessionRegistry(
        database,
        expected_rules_hash="sha256:active-canonical-rules",
        expected_validator_version="validator-1",
    )
    session = registry.get_or_create(account)
    session.apply(lambda state: state.model_copy(update={"world_state": {"stable": True}}))
    latest = SQLiteSaveStore(database).latest_save(account)

    with pytest.raises(ValueError, match="only externally verified"):
        registry.rollback_to_configured_verified_save(account, latest.save_id)

    assert session.snapshot().world_state == {"stable": True}
    assert registry.save_count(account) == 1
