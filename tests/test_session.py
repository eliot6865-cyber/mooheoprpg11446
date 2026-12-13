import pytest

from app.domain.models import GameState, SaveRecord
from app.services.persistence import SQLiteSaveStore
from app.services.session import GameSession


def test_session_commits_valid_transition_and_returns_isolated_snapshots():
    session = GameSession(GameState())
    updated = session.apply(
        lambda state: GameState.model_validate({
            **state.model_dump(),
            "world_state": {"committed": True},
        }),
        expected_world_tick=0,
    )
    assert updated.world_tick_shijin == 0
    updated.world_state["mutated"] = True
    assert session.snapshot().world_state == {"committed": True}


def test_ordinary_session_transition_cannot_skip_world_time_and_npc_processing():
    session = GameSession(GameState())
    with pytest.raises(ValueError, match="use advance_time"):
        session.apply(
            lambda state: GameState.model_validate({
                **state.model_dump(),
                "world_tick_shijin": 3,
            }),
            expected_world_tick=0,
        )
    assert session.snapshot().world_tick_shijin == 0


def test_failed_transition_leaves_previous_state_unchanged():
    session = GameSession(GameState(world_state={"stable": True}))

    def fail(_state):
        raise RuntimeError("transition failed")

    with pytest.raises(RuntimeError, match="transition failed"):
        session.apply(fail, expected_world_tick=0)
    assert session.snapshot().world_state == {"stable": True}


def test_invalid_or_non_game_state_transition_is_not_committed():
    session = GameSession(GameState())
    with pytest.raises(TypeError, match="must return GameState"):
        session.apply(lambda _state: {"world_tick_shijin": 1})
    with pytest.raises(ValueError):
        session.apply(lambda _state: GameState.model_construct(world_tick_shijin=-1))
    assert session.snapshot().world_tick_shijin == 0


def test_session_rejects_stale_tick_and_any_ordinary_clock_change():
    session = GameSession(GameState(world_tick_shijin=2))
    with pytest.raises(ValueError, match="world clock changed"):
        session.apply(lambda state: state, expected_world_tick=1)
    with pytest.raises(ValueError, match="use advance_time"):
        session.apply(
            lambda state: GameState.model_validate({
                **state.model_dump(),
                "world_tick_shijin": 1,
            }),
            expected_world_tick=2,
        )
    assert session.snapshot().world_tick_shijin == 2


def test_session_advances_world_time_using_canonical_clock():
    session = GameSession(GameState())
    updated = session.advance_time(1, expected_world_tick=0)
    assert updated.world_tick_shijin == 1
    assert updated.world_state["last_known_datetime"] == "서기 900년 1월 2일 축시"


def test_session_restore_requires_verified_save_and_replaces_state_atomically(tmp_path):
    store = SQLiteSaveStore(tmp_path / "saves.sqlite3")
    unverified = SaveRecord(
        save_id="unverified",
        save_version=1,
        created_at="2026-12-11T00:00:00Z",
        in_game_datetime="서기 900년 1월 2일 미시",
        rule_version="1.1",
        world_version="2.0",
        validation_result="미검증",
        state=GameState(world_tick_shijin=7),
    )
    store.save("account-a", unverified)
    session = GameSession(GameState(world_tick_shijin=2))
    with pytest.raises(ValueError, match="only externally verified"):
        session.restore_verified_save(
            store, "account-a", "unverified",
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash="sha256:rules",
        )
    assert session.snapshot().world_tick_shijin == 2



def test_session_save_snapshot_requires_exact_active_state(tmp_path):
    from app.domain.models import SaveRecord
    from app.services.persistence import SQLiteSaveStore

    session = GameSession(GameState(world_tick_shijin=4))
    store = SQLiteSaveStore(tmp_path / "session-save.db")
    record = SaveRecord(
        save_id="session-save-1",
        save_version=1,
        created_at="2026-12-12T00:00:00+09:00",
        in_game_datetime="서기 900년 1월 2일 진시",
        rule_version="1.1",
        world_version="2.0",
        validation_result="미검증",
        state=session.snapshot(),
    )
    saved = session.save_snapshot(store, "account-a", record)
    assert saved.state == session.snapshot()
    assert store.load("account-a", "session-save-1").state == session.snapshot()

    changed = record.model_copy(update={
        "save_id": "session-save-2",
        "in_game_datetime": "서기 900년 1월 2일 사시",
        "state": GameState(world_tick_shijin=5),
    })
    with pytest.raises(ValueError, match="exactly match"):
        session.save_snapshot(store, "account-a", changed)
    assert [item.save_id for item in store.list_saves("account-a")] == ["session-save-1"]



def test_invalid_world_preconditions_do_not_partially_advance_session():
    session = GameSession(GameState(world_tick_shijin=3, world_state={"stable": True}))
    with pytest.raises(ValueError, match="must be booleans"):
        session.advance_time(
            2,
            world_preconditions_by_tick={4: {"npc_ready": "yes"}},
            expected_world_tick=3,
        )
    assert session.snapshot().world_tick_shijin == 3
    assert session.snapshot().world_state == {"stable": True}



def test_session_player_read_view_projects_one_locked_state_without_exposing_mutable_state():
    from app.domain.models import CharacterRecord

    initial = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        ),
        world_tick_shijin=1,
        world_state={"private_internal_marker": "not-in-player-view"},
    )
    session = GameSession(initial)
    view = session.read_player_view()

    assert view["dashboard"]["character"]["character_id"] == "player"
    assert view["dashboard"]["world_clock"]["tick"] == 1
    assert "private_internal_marker" not in str(view)

    view["dashboard"]["character"]["name"] = "변조된 이름"
    assert session.snapshot().player.name == "주인공"


def test_session_player_read_view_rejects_uncreated_player_without_changing_state():
    session = GameSession(GameState(world_tick_shijin=2))
    with pytest.raises(ValueError, match="player character has not been created"):
        session.read_player_view()
    assert session.snapshot().world_tick_shijin == 2



def test_two_game_sessions_are_independent_even_when_created_from_the_same_state():
    from app.domain.models import CharacterRecord

    initial = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        ),
        world_state={"origin": "shared-input"},
    )
    session_a = GameSession(initial)
    session_b = GameSession(initial)

    session_a.apply(
        lambda state: GameState.model_validate({
            **state.model_dump(),
            "world_state": {"origin": "session-a"},
        }),
        expected_world_tick=0,
    )

    assert session_a.snapshot().world_state == {"origin": "session-a"}
    assert session_b.snapshot().world_state == {"origin": "shared-input"}
    assert initial.world_state == {"origin": "shared-input"}

    view_a = session_a.read_player_view()
    view_b = session_b.read_player_view()
    view_a["dashboard"]["character"]["name"] = "변조"
    assert view_b["dashboard"]["character"]["name"] == "주인공"
    assert session_b.snapshot().player.name == "주인공"


def _verified_session_save(save_id, state):
    from app.domain.calendar import format_world_datetime

    return SaveRecord(
        save_id=save_id,
        save_version=1,
        created_at="2026-12-12T00:00:00Z",
        in_game_datetime=format_world_datetime(state.world_tick_shijin),
        rule_version="1.1",
        world_version="2.0",
        rules_hash="sha256:rules",
        validator_version="validator-1",
        validation_execution_id=f"validation-{save_id}",
        last_validated_at="2026-12-12T00:00:00Z",
        validation_result="검증 통과",
        state=state,
    )


def test_session_restore_activates_only_verified_matching_save_and_returns_copy(tmp_path):
    store = SQLiteSaveStore(tmp_path / "verified-restore.sqlite3")
    target = GameState(
        world_tick_shijin=7,
        world_state={"restored_marker": "verified-state"},
    )
    store.save("account-a", _verified_session_save("verified-1", target))
    session = GameSession(GameState(world_tick_shijin=2))

    restored = session.restore_verified_save(
        store,
        "account-a",
        "verified-1",
        expected_rule_version="1.1",
        expected_world_version="2.0",
        expected_rules_hash="sha256:rules",
        expected_validator_version="validator-1",
        expected_world_tick=2,
    )
    assert restored.world_tick_shijin == 7
    assert session.snapshot().world_state == {"restored_marker": "verified-state"}
    restored.world_state["tampered"] = True
    assert session.snapshot().world_state == {"restored_marker": "verified-state"}


def test_session_restore_rejects_wrong_account_without_replacing_active_state(tmp_path):
    store = SQLiteSaveStore(tmp_path / "account-restore.sqlite3")
    store.save(
        "account-a",
        _verified_session_save("private-save", GameState(world_tick_shijin=8)),
    )
    session = GameSession(GameState(world_tick_shijin=3, world_state={"active": True}))

    with pytest.raises(KeyError, match="save not found"):
        session.restore_verified_save(
            store,
            "account-b",
            "private-save",
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash="sha256:rules",
            expected_validator_version="validator-1",
        )
    assert session.snapshot().world_tick_shijin == 3
    assert session.snapshot().world_state == {"active": True}


def test_session_restore_rejects_stale_expected_tick_before_activation(tmp_path):
    store = SQLiteSaveStore(tmp_path / "stale-restore.sqlite3")
    store.save(
        "account-a",
        _verified_session_save("verified-2", GameState(world_tick_shijin=9)),
    )
    session = GameSession(GameState(world_tick_shijin=3, world_state={"active": True}))

    with pytest.raises(ValueError, match="world clock changed"):
        session.restore_verified_save(
            store,
            "account-a",
            "verified-2",
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash="sha256:rules",
            expected_validator_version="validator-1",
            expected_world_tick=2,
        )
    assert session.snapshot().world_tick_shijin == 3
    assert session.snapshot().world_state == {"active": True}



def test_failed_world_and_npc_advance_keeps_entire_session_unchanged(monkeypatch):
    import app.services.session as session_module

    session = GameSession(GameState(
        world_tick_shijin=3,
        world_state={"stable": True},
    ))
    before = session.snapshot()

    def fail_during_world_processing(*_args, **_kwargs):
        raise RuntimeError("npc world processing failed")

    monkeypatch.setattr(
        session_module,
        "advance_world_time_on_canonical_calendar",
        fail_during_world_processing,
    )
    with pytest.raises(RuntimeError, match="npc world processing failed"):
        session.advance_time(2, expected_world_tick=3)

    assert session.snapshot() == before


def test_stale_world_tick_is_rejected_before_world_or_npc_processing(monkeypatch):
    import app.services.session as session_module

    session = GameSession(GameState(world_tick_shijin=5))

    def should_not_run(*_args, **_kwargs):
        raise AssertionError("world processing must not run for a stale request")

    monkeypatch.setattr(
        session_module,
        "advance_world_time_on_canonical_calendar",
        should_not_run,
    )
    with pytest.raises(ValueError, match="world clock changed"):
        session.advance_time(1, expected_world_tick=4)

    assert session.snapshot().world_tick_shijin == 5


def _pending_save_record(save_id, state):
    from app.domain.calendar import format_world_datetime

    return SaveRecord(
        save_id=save_id,
        save_version=1,
        created_at="2026-12-12T00:00:00Z",
        in_game_datetime=format_world_datetime(state.world_tick_shijin),
        rule_version="1.1",
        world_version="2.0",
        validation_result="미검증",
        state=state,
    )


def test_apply_and_save_persists_candidate_before_activating_it(tmp_path):
    store = SQLiteSaveStore(tmp_path / "apply-and-save.sqlite3")
    session = GameSession(GameState(world_state={"before": True}))

    updated = session.apply_and_save(
        lambda state: GameState.model_validate({
            **state.model_dump(),
            "world_state": {"after": True},
        }),
        store=store,
        account_id="account-a",
        record_factory=lambda state: _pending_save_record("save-after-action", state),
        expected_world_tick=0,
    )

    assert updated.world_state == {"after": True}
    assert session.snapshot() == updated
    saved = store.load("account-a", "save-after-action")
    assert saved.state == updated
    assert saved.validation_result == "미검증"


def test_apply_and_save_keeps_live_state_unchanged_when_sqlite_rejects_duplicate_id(tmp_path):
    store = SQLiteSaveStore(tmp_path / "apply-and-save-duplicate.sqlite3")
    initial = GameState(world_state={"stable": True})
    store.save("account-a", _pending_save_record("duplicate-save", initial))
    session = GameSession(initial)

    with pytest.raises(ValueError, match="save ID already exists"):
        session.apply_and_save(
            lambda state: GameState.model_validate({
                **state.model_dump(),
                "world_state": {"must-not-commit": True},
            }),
            store=store,
            account_id="account-a",
            record_factory=lambda state: _pending_save_record("duplicate-save", state),
            expected_world_tick=0,
        )

    assert session.snapshot() == initial
    assert len(store.list_saves("account-a")) == 1


def test_apply_and_save_rejects_record_for_a_different_candidate_state(tmp_path):
    store = SQLiteSaveStore(tmp_path / "apply-and-save-mismatch.sqlite3")
    session = GameSession(GameState(world_state={"stable": True}))

    with pytest.raises(ValueError, match="exactly match the candidate"):
        session.apply_and_save(
            lambda state: GameState.model_validate({
                **state.model_dump(),
                "world_state": {"candidate": True},
            }),
            store=store,
            account_id="account-a",
            record_factory=lambda _state: _pending_save_record(
                "wrong-state-save", GameState(world_state={"different": True})
            ),
            expected_world_tick=0,
        )

    assert session.snapshot().world_state == {"stable": True}
    assert store.list_saves("account-a") == []


def test_advance_time_and_save_persists_canonical_world_clock_atomically(tmp_path):
    store = SQLiteSaveStore(tmp_path / "advance-and-save.sqlite3")
    session = GameSession(GameState())

    updated = session.advance_time_and_save(
        1,
        store=store,
        account_id="account-a",
        record_factory=lambda state: _pending_save_record("clock-save", state),
        expected_world_tick=0,
    )

    assert updated.world_tick_shijin == 1
    assert updated.world_state["last_known_datetime"] == "서기 900년 1월 2일 축시"
    assert store.load("account-a", "clock-save").state == updated
    assert store.load("account-a", "clock-save").validation_result == "미검증"


def test_apply_and_save_cannot_claim_external_validation_without_validator(tmp_path):
    from app.domain.calendar import format_world_datetime

    store = SQLiteSaveStore(tmp_path / "apply-and-save-validation.sqlite3")
    session = GameSession(GameState(world_state={"stable": True}))

    def falsely_verified(state):
        return SaveRecord(
            save_id="unverified-claim",
            save_version=1,
            created_at="2026-12-12T00:00:00Z",
            in_game_datetime=format_world_datetime(state.world_tick_shijin),
            rule_version="1.1",
            world_version="2.0",
            rules_hash="sha256:invented",
            validator_version="validator-unknown",
            validation_execution_id="not-run",
            last_validated_at="2026-12-12T00:00:00Z",
            validation_result="검증 통과",
            state=state,
        )

    with pytest.raises(ValueError, match="cannot claim an external validation result"):
        session.apply_and_save(
            lambda state: GameState.model_validate({
                **state.model_dump(),
                "world_state": {"changed": True},
            }),
            store=store,
            account_id="account-a",
            record_factory=falsely_verified,
            expected_world_tick=0,
        )

    assert session.snapshot().world_state == {"stable": True}
    assert store.list_saves("account-a") == []


def test_restore_latest_verified_save_activates_the_latest_appended_snapshot(tmp_path):
    store = SQLiteSaveStore(tmp_path / "restore-latest.sqlite3")
    older = GameState(world_tick_shijin=1, world_state={"version": "older"})
    latest = GameState(world_tick_shijin=5, world_state={"version": "latest"})
    store.save("account-a", _verified_session_save("verified-older", older))
    store.save("account-a", _verified_session_save("verified-latest", latest))
    session = GameSession(GameState(world_tick_shijin=0))

    restored = session.restore_latest_verified_save(
        store,
        "account-a",
        expected_rule_version="1.1",
        expected_world_version="2.0",
        expected_rules_hash="sha256:rules",
        expected_validator_version="validator-1",
        expected_world_tick=0,
    )

    assert restored.world_tick_shijin == 5
    assert restored.world_state == {"version": "latest"}
    assert session.snapshot() == latest


def test_restore_latest_verified_save_does_not_fall_back_past_unverified_latest(tmp_path):
    store = SQLiteSaveStore(tmp_path / "restore-latest-unverified.sqlite3")
    verified = GameState(world_tick_shijin=1, world_state={"version": "verified"})
    unverified = GameState(world_tick_shijin=2, world_state={"version": "newer-unverified"})
    store.save("account-a", _verified_session_save("verified-old", verified))
    store.save("account-a", _pending_save_record("newer-unverified", unverified))
    session = GameSession(GameState(world_tick_shijin=0, world_state={"active": True}))

    with pytest.raises(ValueError, match="only externally verified"):
        session.restore_latest_verified_save(
            store,
            "account-a",
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash="sha256:rules",
            expected_validator_version="validator-1",
            expected_world_tick=0,
        )

    assert session.snapshot().world_tick_shijin == 0
    assert session.snapshot().world_state == {"active": True}


def test_restore_latest_verified_save_rejects_empty_account_without_mutation(tmp_path):
    store = SQLiteSaveStore(tmp_path / "restore-latest-empty.sqlite3")
    session = GameSession(GameState(world_tick_shijin=2, world_state={"active": True}))

    with pytest.raises(KeyError, match="no save exists"):
        session.restore_latest_verified_save(
            store,
            "account-empty",
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash="sha256:rules",
            expected_world_tick=2,
        )

    assert session.snapshot().world_tick_shijin == 2
    assert session.snapshot().world_state == {"active": True}


def test_account_bound_session_persists_every_action_and_canonical_clock_advance(tmp_path):
    store = SQLiteSaveStore(tmp_path / "account-bound-session.sqlite3")
    save_ids = iter(["action-save", "clock-save"])
    session = GameSession(
        GameState(world_state={"phase": "start"}),
        save_store=store,
        account_id="authenticated-account",
        save_record_factory=lambda state: _pending_save_record(next(save_ids), state),
    )

    after_action = session.apply(
        lambda state: GameState.model_validate({
            **state.model_dump(),
            "world_state": {"phase": "action"},
        }),
        expected_world_tick=0,
    )
    after_clock = session.advance_time(1, expected_world_tick=0)

    saves = store.list_saves("authenticated-account")
    assert [record.save_id for record in saves] == ["action-save", "clock-save"]
    assert saves[0].state == after_action
    assert saves[1].state == after_clock
    assert session.snapshot() == after_clock
    assert after_clock.world_tick_shijin == 1


def test_account_bound_session_requires_complete_persistence_context(tmp_path):
    store = SQLiteSaveStore(tmp_path / "partial-session-config.sqlite3")

    with pytest.raises(ValueError, match="must be configured together"):
        GameSession(GameState(), save_store=store)

    with pytest.raises(ValueError, match="must be configured together"):
        GameSession(GameState(), account_id="account-a")

    with pytest.raises(ValueError, match="authenticated account identity"):
        GameSession(
            GameState(),
            save_store=store,
            account_id=" ",
            save_record_factory=lambda state: _pending_save_record("unused", state),
        )


def test_account_bound_session_keeps_live_state_when_automatic_save_fails(tmp_path):
    store = SQLiteSaveStore(tmp_path / "account-bound-save-failure.sqlite3")
    initial = GameState(world_state={"stable": True})
    store.save("account-a", _pending_save_record("duplicate-id", initial))
    session = GameSession(
        initial,
        save_store=store,
        account_id="account-a",
        save_record_factory=lambda state: _pending_save_record("duplicate-id", state),
    )

    with pytest.raises(ValueError, match="save ID already exists"):
        session.apply(
            lambda state: GameState.model_validate({
                **state.model_dump(),
                "world_state": {"must-not-commit": True},
            }),
            expected_world_tick=0,
        )

    assert session.snapshot() == initial


def test_session_rollback_appends_verified_ledger_before_activating_target(tmp_path):
    store = SQLiteSaveStore(tmp_path / "verified-rollback.sqlite3")
    target_state = GameState(
        world_tick_shijin=4,
        world_state={"checkpoint": "verified-target"},
    )
    target = _verified_session_save("verified-target", target_state)
    latest_state = GameState(
        world_tick_shijin=9,
        world_state={"checkpoint": "newer-unverified"},
    )
    latest = _pending_save_record("latest-unverified", latest_state).model_copy(
        update={"save_version": 2, "parent_save_id": target.save_id}
    )
    store.save("account-a", target)
    store.save("account-a", latest)

    active = GameState(world_tick_shijin=10, world_state={"active": "before-rollback"})
    session = GameSession(active)
    rollback = target.model_copy(update={
        "save_id": "rollback-to-verified-target",
        "save_version": 3,
        "parent_save_id": latest.save_id,
        "rollback_save_id": target.save_id,
        "created_at": "2026-12-12T01:00:00Z",
        "validation_result": "롤백 완료",
    })

    restored = session.rollback_to_verified_save(
        store,
        "account-a",
        target,
        rollback,
        expected_rule_version="1.1",
        expected_world_version="2.0",
        expected_rules_hash="sha256:rules",
        expected_validator_version="validator-1",
        expected_world_tick=10,
    )

    assert restored == target_state
    assert session.snapshot() == target_state
    assert store.load("account-a", target.save_id) == target
    assert store.load("account-a", latest.save_id) == latest
    ledger = store.latest_save("account-a")
    assert ledger is not None
    assert ledger.save_id == rollback.save_id
    assert ledger.validation_result == "롤백 완료"
    assert ledger.parent_save_id == latest.save_id
    assert ledger.rollback_save_id == target.save_id
    assert ledger.state == target_state
    assert ledger.rules_hash == target.rules_hash
    assert ledger.validator_version == target.validator_version


def test_session_rollback_rejects_unverified_target_without_mutation(tmp_path):
    store = SQLiteSaveStore(tmp_path / "reject-unverified-rollback.sqlite3")
    unverified_state = GameState(world_tick_shijin=2, world_state={"unverified": True})
    unverified = _pending_save_record("unverified-target", unverified_state)
    store.save("account-a", unverified)
    session = GameSession(GameState(world_tick_shijin=7, world_state={"active": True}))
    before = session.snapshot()
    rollback = unverified.model_copy(update={
        "save_id": "invalid-rollback",
        "save_version": 2,
        "parent_save_id": unverified.save_id,
        "rollback_save_id": unverified.save_id,
        "validation_result": "롤백 완료",
    })

    with pytest.raises(ValueError, match="only externally verified"):
        session.rollback_to_verified_save(
            store,
            "account-a",
            unverified,
            rollback,
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash="sha256:rules",
            expected_world_tick=7,
        )

    assert session.snapshot() == before
    assert store.latest_save("account-a") == unverified


def test_session_rollback_rejects_mismatched_ledger_state_without_mutation(tmp_path):
    store = SQLiteSaveStore(tmp_path / "reject-mismatched-rollback.sqlite3")
    target_state = GameState(world_tick_shijin=3, world_state={"checkpoint": "target"})
    target = _verified_session_save("verified-target", target_state)
    store.save("account-a", target)
    session = GameSession(GameState(world_tick_shijin=8, world_state={"active": True}))
    before = session.snapshot()
    wrong_state = GameState(world_tick_shijin=3, world_state={"checkpoint": "forged"})
    rollback = target.model_copy(update={
        "save_id": "mismatched-rollback",
        "save_version": 2,
        "parent_save_id": target.save_id,
        "rollback_save_id": target.save_id,
        "validation_result": "롤백 완료",
        "state": wrong_state,
    })

    with pytest.raises(ValueError, match="exactly match the verified target"):
        session.rollback_to_verified_save(
            store,
            "account-a",
            target,
            rollback,
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash="sha256:rules",
            expected_validator_version="validator-1",
            expected_world_tick=8,
        )

    assert session.snapshot() == before
    assert store.latest_save("account-a") == target


def test_browser_runtime_uses_single_thread_context_lock():
    from app.services.runtime_lock import create_runtime_lock

    lock = create_runtime_lock("emscripten")
    with lock:
        with lock:
            assert True


def test_server_runtime_keeps_reentrant_lock():
    from app.services.runtime_lock import create_runtime_lock

    lock = create_runtime_lock("linux")
    with lock:
        with lock:
            assert True
