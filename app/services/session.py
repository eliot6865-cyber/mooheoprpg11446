"""Thread-safe in-memory game session with atomic validated state transitions."""

from app.services.runtime_lock import create_runtime_lock
from typing import Callable

from app.domain.models import GameState, SaveRecord
from app.services.persistence import (
    SQLiteSaveStore,
    restore_verified_game_state,
    restore_verified_save_record,
)
from app.services.world_clock import advance_world_time_on_canonical_calendar
from app.services.player_views import get_player_read_model


class GameSession:
    """Serialize actions for one active game and expose isolated state snapshots.

    Durability and account authentication remain the responsibility of the
    outer application layer. A failed transition never replaces the session state.
    """

    def __init__(
        self,
        initial_state: GameState | None = None,
        *,
        save_store: SQLiteSaveStore | None = None,
        account_id: str | None = None,
        save_record_factory: Callable[[GameState], SaveRecord] | None = None,
    ) -> None:
        self._lock = create_runtime_lock()
        self._state = GameState.model_validate(
            initial_state.model_dump() if initial_state is not None else {}
        )
        persistence_values = (save_store, account_id, save_record_factory)
        if any(value is not None for value in persistence_values) and not all(
            value is not None for value in persistence_values
        ):
            raise ValueError(
                "save_store, account_id, and save_record_factory must be configured together"
            )
        if save_store is not None and not isinstance(save_store, SQLiteSaveStore):
            raise TypeError("save_store must be a SQLiteSaveStore")
        if account_id is not None and (not isinstance(account_id, str) or not account_id.strip()):
            raise ValueError("account_id must be a non-empty authenticated account identity")
        if save_record_factory is not None and not callable(save_record_factory):
            raise TypeError("save_record_factory must be callable")
        self._save_store = save_store
        self._account_id = account_id.strip() if account_id is not None else None
        self._save_record_factory = save_record_factory

    def snapshot(self) -> GameState:
        with self._lock:
            return self._state.model_copy(deep=True)

    def read_player_view(self) -> dict:
        """Read a player-scoped projection from one locked, validated session state.

        The returned projection contains no mutable references to the live
        GameState. Authentication and account/session selection remain the
        responsibility of the outer application boundary.
        """
        with self._lock:
            return get_player_read_model(self._state.model_copy(deep=True))

    @staticmethod
    def _check_expected_tick(state: GameState, expected_world_tick: int | None) -> None:
        if expected_world_tick is None:
            return
        if (
            isinstance(expected_world_tick, bool)
            or not isinstance(expected_world_tick, int)
            or expected_world_tick < 0
        ):
            raise ValueError("expected_world_tick must be a non-negative integer")
        if state.world_tick_shijin != expected_world_tick:
            raise ValueError("session world clock changed; refresh the state before retrying")

    def _apply_transition(
        self,
        transition: Callable[[GameState], GameState],
        *,
        expected_world_tick: int | None,
        allow_clock_advance: bool,
    ) -> GameState:
        if not callable(transition):
            raise TypeError("transition must be callable")
        with self._lock:
            self._check_expected_tick(self._state, expected_world_tick)
            candidate = transition(self._state.model_copy(deep=True))
            if not isinstance(candidate, GameState):
                raise TypeError("game transition must return GameState")
            validated = GameState.model_validate(candidate.model_dump())
            if validated.world_tick_shijin != self._state.world_tick_shijin and not allow_clock_advance:
                raise ValueError("ordinary game actions cannot change world time; use advance_time")
            self._state = validated
            return self._state.model_copy(deep=True)

    def apply(
        self,
        transition: Callable[[GameState], GameState],
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Commit a validated action, persisting it when this session is account-bound."""
        if self._save_store is not None:
            return self.apply_and_save(
                transition,
                store=self._save_store,
                account_id=self._account_id,
                record_factory=self._save_record_factory,
                expected_world_tick=expected_world_tick,
            )
        return self._apply_transition(
            transition,
            expected_world_tick=expected_world_tick,
            allow_clock_advance=False,
        )

    def _apply_and_save_transition(
        self,
        transition: Callable[[GameState], GameState],
        *,
        store: SQLiteSaveStore,
        account_id: str,
        record_factory: Callable[[GameState], SaveRecord],
        expected_world_tick: int | None,
        allow_clock_advance: bool,
    ) -> GameState:
        """Persist a candidate snapshot before making it the active session state.

        The record factory receives an isolated, already validated candidate.
        Save metadata is caller-supplied; this method never claims external
        validation or promotes a save to a verified status.
        """
        if not callable(transition):
            raise TypeError("transition must be callable")
        if not isinstance(store, SQLiteSaveStore):
            raise TypeError("store must be a SQLiteSaveStore")
        if not callable(record_factory):
            raise TypeError("record_factory must be callable")
        with self._lock:
            self._check_expected_tick(self._state, expected_world_tick)
            candidate = transition(self._state.model_copy(deep=True))
            if not isinstance(candidate, GameState):
                raise TypeError("game transition must return GameState")
            validated = GameState.model_validate(candidate.model_dump())
            if (
                validated.world_tick_shijin != self._state.world_tick_shijin
                and not allow_clock_advance
            ):
                raise ValueError("ordinary game actions cannot change world time; use advance_time")
            proposed_record = record_factory(validated.model_copy(deep=True))
            if not isinstance(proposed_record, SaveRecord):
                raise TypeError("record_factory must return SaveRecord")
            persisted_record = SaveRecord.model_validate(proposed_record.model_dump())
            if persisted_record.state != validated:
                raise ValueError("save snapshot state must exactly match the candidate session state")
            if persisted_record.validation_result not in {"미검증", "미연결", "검증 대기"}:
                raise ValueError("session transition saves cannot claim an external validation result")
            # SQLite commits first. If validation or persistence fails, the live
            # in-memory session remains untouched.
            store.save(account_id, persisted_record)
            self._state = validated
            return self._state.model_copy(deep=True)

    def apply_and_save(
        self,
        transition: Callable[[GameState], GameState],
        *,
        store: SQLiteSaveStore,
        account_id: str,
        record_factory: Callable[[GameState], SaveRecord],
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Apply an ordinary action and append its exact resulting snapshot.

        This is a trusted server-side primitive. The caller must supply an
        account identity already authenticated by the application boundary.
        """
        return self._apply_and_save_transition(
            transition,
            store=store,
            account_id=account_id,
            record_factory=record_factory,
            expected_world_tick=expected_world_tick,
            allow_clock_advance=False,
        )

    def advance_time_and_save(
        self,
        elapsed_shijin: int,
        *,
        store: SQLiteSaveStore,
        account_id: str,
        record_factory: Callable[[GameState], SaveRecord],
        world_preconditions_by_tick: dict[int, dict[str, bool]] | None = None,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Advance canonical world/NPC time and persist it before activation."""
        return self._apply_and_save_transition(
            lambda state: advance_world_time_on_canonical_calendar(
                state,
                elapsed_shijin=elapsed_shijin,
                world_preconditions_by_tick=world_preconditions_by_tick or {},
            ),
            store=store,
            account_id=account_id,
            record_factory=record_factory,
            expected_world_tick=expected_world_tick,
            allow_clock_advance=True,
        )

    def advance_time(
        self,
        elapsed_shijin: int,
        *,
        world_preconditions_by_tick: dict[int, dict[str, bool]] | None = None,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Advance world/NPC systems and persist when this session is account-bound."""
        if self._save_store is not None:
            return self.advance_time_and_save(
                elapsed_shijin,
                store=self._save_store,
                account_id=self._account_id,
                record_factory=self._save_record_factory,
                world_preconditions_by_tick=world_preconditions_by_tick,
                expected_world_tick=expected_world_tick,
            )
        return self._apply_transition(
            lambda state: advance_world_time_on_canonical_calendar(
                state,
                elapsed_shijin=elapsed_shijin,
                world_preconditions_by_tick=world_preconditions_by_tick or {},
            ),
            expected_world_tick=expected_world_tick,
            allow_clock_advance=True,
        )

    def advance_time_with_action(
        self,
        elapsed_shijin: int,
        action: Callable[[GameState], GameState],
        *,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Advance canonical world time and apply one trusted player action atomically.

        The world/NPC clock and the follow-up action are validated and persisted
        as one transition. If either step fails, neither is committed.
        """
        if not callable(action):
            raise TypeError("action must be callable")

        def transition(state: GameState) -> GameState:
            advanced = advance_world_time_on_canonical_calendar(
                state,
                elapsed_shijin=elapsed_shijin,
                world_preconditions_by_tick={},
            )
            result = action(advanced)
            if not isinstance(result, GameState):
                raise TypeError("time action must return GameState")
            return result

        if self._save_store is not None:
            return self._apply_and_save_transition(
                transition,
                store=self._save_store,
                account_id=self._account_id,
                record_factory=self._save_record_factory,
                expected_world_tick=expected_world_tick,
                allow_clock_advance=True,
            )
        return self._apply_transition(
            transition,
            expected_world_tick=expected_world_tick,
            allow_clock_advance=True,
        )

    def save_snapshot(
        self,
        store: SQLiteSaveStore,
        account_id: str,
        record: SaveRecord,
    ) -> SaveRecord:
        """Persist a metadata-bearing snapshot only when it matches the locked live state."""
        if not isinstance(record, SaveRecord):
            raise TypeError("record must be a validated SaveRecord")
        with self._lock:
            validated = SaveRecord.model_validate(record.model_dump())
            if validated.state != self._state:
                raise ValueError("save snapshot state must exactly match the active session")
            store.save(account_id, validated)
            return validated.model_copy(deep=True)

    def rollback_to_verified_save(
        self,
        store: SQLiteSaveStore,
        account_id: str,
        target_record: SaveRecord,
        rollback_record: SaveRecord,
        *,
        expected_rule_version: str,
        expected_world_version: str,
        expected_rules_hash: str,
        expected_validator_version: str | None = None,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Persist a rollback ledger record before atomically activating its verified state."""
        if not isinstance(target_record, SaveRecord) or not isinstance(rollback_record, SaveRecord):
            raise TypeError("target and rollback records must be validated SaveRecord instances")
        with self._lock:
            self._check_expected_tick(self._state, expected_world_tick)
            stored_target = store.load(account_id, target_record.save_id)
            if stored_target != target_record:
                raise ValueError("rollback target must match the immutable account save")
            restored = restore_verified_save_record(
                stored_target,
                expected_rule_version=expected_rule_version,
                expected_world_version=expected_world_version,
                expected_rules_hash=expected_rules_hash,
                expected_validator_version=expected_validator_version,
            )
            rollback = SaveRecord.model_validate(rollback_record.model_dump())
            latest = store.latest_save(account_id)
            expected_parent = latest.save_id if latest is not None else None
            expected_version = latest.save_version + 1 if latest is not None else 1
            if rollback.validation_result != "롤백 완료":
                raise ValueError("rollback ledger record must use 롤백 완료 status")
            if rollback.rollback_save_id != stored_target.save_id:
                raise ValueError("rollback ledger must reference the verified target save")
            if rollback.parent_save_id != expected_parent or rollback.save_version != expected_version:
                raise ValueError("rollback ledger must extend the latest account save version")
            if rollback.state != restored:
                raise ValueError("rollback ledger state must exactly match the verified target")
            if (
                rollback.rule_version != stored_target.rule_version
                or rollback.world_version != stored_target.world_version
                or rollback.rules_hash != stored_target.rules_hash
                or rollback.validator_version != stored_target.validator_version
                or rollback.validation_execution_id != stored_target.validation_execution_id
                or rollback.last_validated_at != stored_target.last_validated_at
            ):
                raise ValueError("rollback ledger must preserve the target validation attestation")
            # The append is committed before the active state changes. A failed
            # write leaves the previous in-memory session untouched.
            store.save_if_latest(account_id, expected_parent, rollback)
            self._state = GameState.model_validate(restored.model_dump())
            return self._state.model_copy(deep=True)

    def restore_verified_save(
        self,
        store: SQLiteSaveStore,
        account_id: str,
        save_id: str,
        *,
        expected_rule_version: str,
        expected_world_version: str,
        expected_rules_hash: str,
        expected_validator_version: str | None = None,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Replace the active state only after the verified-save gate succeeds."""
        with self._lock:
            self._check_expected_tick(self._state, expected_world_tick)
            restored = restore_verified_game_state(
                store,
                account_id,
                save_id,
                expected_rule_version=expected_rule_version,
                expected_world_version=expected_world_version,
                expected_rules_hash=expected_rules_hash,
                expected_validator_version=expected_validator_version,
            )
            self._state = GameState.model_validate(restored.model_dump())
            return self._state.model_copy(deep=True)


    def restore_latest_verified_save(
        self,
        store: SQLiteSaveStore,
        account_id: str,
        *,
        expected_rule_version: str,
        expected_world_version: str,
        expected_rules_hash: str,
        expected_validator_version: str | None = None,
        expected_world_tick: int | None = None,
    ) -> GameState:
        """Activate the latest appended save only if that exact snapshot is verified.

        An unverified newest snapshot blocks automatic fallback to an older save;
        this avoids silently restoring stale progress.
        """
        with self._lock:
            self._check_expected_tick(self._state, expected_world_tick)
            latest = store.latest_save(account_id)
            if latest is None:
                raise KeyError("no save exists for this account")
            restored = restore_verified_save_record(
                latest,
                expected_rule_version=expected_rule_version,
                expected_world_version=expected_world_version,
                expected_rules_hash=expected_rules_hash,
                expected_validator_version=expected_validator_version,
            )
            self._state = GameState.model_validate(restored.model_dump())
            return self._state.model_copy(deep=True)


__all__ = ["GameSession"]
