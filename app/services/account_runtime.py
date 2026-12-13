"""Authenticated account-to-runtime-session binding with append-only SQLite autosaves.

Unverified snapshots are durable but are never activated after a process restart.
"""
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.domain.models import GameState, SaveRecord
from app.services.persistence import SQLiteSaveStore, create_unverified_save_record, restore_verified_save_record
from app.services.session import GameSession


class UnverifiedSaveOnRestart(RuntimeError):
    """A durable account save exists but cannot safely be activated."""


class AccountSessionRegistry:
    """Provide one in-process GameSession per authenticated account."""

    def __init__(
        self,
        database_path: str | Path | None = None,
        *,
        expected_rule_version: str = "1.1",
        expected_world_version: str = "2.0",
        expected_rules_hash: str | None = None,
        expected_validator_version: str | None = None,
    ) -> None:
        for name, value in (
            ("expected_rule_version", expected_rule_version),
            ("expected_world_version", expected_world_version),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if expected_rules_hash is not None and (not isinstance(expected_rules_hash, str) or not expected_rules_hash.strip()):
            raise ValueError("expected_rules_hash must be a non-empty string when configured")
        if expected_validator_version is not None and (not isinstance(expected_validator_version, str) or not expected_validator_version.strip()):
            raise ValueError("expected_validator_version must be a non-empty string when configured")
        self._expected_rule_version = expected_rule_version
        self._expected_world_version = expected_world_version
        self._expected_rules_hash = expected_rules_hash
        self._expected_validator_version = expected_validator_version
        self._temporary_directory = None
        if database_path is None:
            self._temporary_directory = TemporaryDirectory(prefix="wuxia-test-saves-")
            path = Path(self._temporary_directory.name) / "saves.sqlite3"
        else:
            if str(database_path).strip() in {"", ":memory:"}:
                raise ValueError("database_path must be a persistent SQLite file")
            path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._store = SQLiteSaveStore(path)
        self._lock = RLock()
        self._sessions: dict[str, GameSession] = {}

    @staticmethod
    def _validate_account_id(account_id: str) -> str:
        if (
            not isinstance(account_id, str)
            or not account_id.startswith("kakao:")
            or not account_id[6:].isdigit()
        ):
            raise ValueError("account_id must be an authenticated Kakao account identity")
        return account_id

    def _record_factory(self, account_id: str):
        def build_record(state: GameState):
            latest = self._store.latest_save(account_id)
            return create_unverified_save_record(
                save_id=str(uuid4()),
                save_version=(latest.save_version + 1) if latest else 1,
                created_at=datetime.now(timezone.utc).isoformat(),
                rule_version=self._expected_rule_version,
                world_version=self._expected_world_version,
                parent_save_id=latest.save_id if latest else None,
                change_summary={"kind": "automatic_session_snapshot"},
                state=state,
            )
        return build_record

    def get_or_create(self, account_id: str) -> GameSession:
        account = self._validate_account_id(account_id)
        with self._lock:
            session = self._sessions.get(account)
            if session is not None:
                return session
            latest = self._store.latest_save(account)
            if latest is not None:
                if self._expected_rules_hash is None or self._expected_validator_version is None:
                    raise UnverifiedSaveOnRestart(
                        "A durable save exists but is not externally verified or the active rules hash/validator version is not configured; activation is blocked"
                    )
                try:
                    restored = restore_verified_save_record(
                        latest,
                        expected_rule_version=self._expected_rule_version,
                        expected_world_version=self._expected_world_version,
                        expected_rules_hash=self._expected_rules_hash,
                        expected_validator_version=self._expected_validator_version,
                    )
                except (TypeError, ValueError) as exc:
                    raise UnverifiedSaveOnRestart(
                        "A durable save is not verified against the active rules; activation is blocked"
                    ) from exc
                session = GameSession(
                    restored,
                    save_store=self._store,
                    account_id=account,
                    save_record_factory=self._record_factory(account),
                )
                self._sessions[account] = session
                return session
            session = GameSession(
                GameState(),
                save_store=self._store,
                account_id=account,
                save_record_factory=self._record_factory(account),
            )
            self._sessions[account] = session
            return session

    def activate_verified_save(
        self,
        account_id: str,
        save_id: str,
        *,
        expected_rule_version: str,
        expected_world_version: str,
        expected_rules_hash: str,
        expected_validator_version: str | None = None,
        expected_world_tick: int | None = None,
    ) -> GameSession:
        """Explicitly activate one exact verified save for this authenticated account."""
        account = self._validate_account_id(account_id)
        with self._lock:
            record = self._store.load(account, save_id)
            restored = restore_verified_save_record(
                record,
                expected_rule_version=expected_rule_version,
                expected_world_version=expected_world_version,
                expected_rules_hash=expected_rules_hash,
                expected_validator_version=expected_validator_version,
            )
            session = self._sessions.get(account)
            if session is None:
                session = GameSession(
                    restored,
                    save_store=self._store,
                    account_id=account,
                    save_record_factory=self._record_factory(account),
                )
                self._sessions[account] = session
            else:
                session.restore_verified_save(
                    self._store,
                    account,
                    save_id,
                    expected_rule_version=expected_rule_version,
                    expected_world_version=expected_world_version,
                    expected_rules_hash=expected_rules_hash,
                    expected_validator_version=expected_validator_version,
                    expected_world_tick=expected_world_tick,
                )
            return session

    def activate_configured_verified_save(
        self,
        account_id: str,
        save_id: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameSession:
        if self._expected_rules_hash is None or self._expected_validator_version is None:
            raise UnverifiedSaveOnRestart("active rules hash and validator version must be configured; verified activation is blocked")
        return self.activate_verified_save(
            account_id,
            save_id,
            expected_rule_version=self._expected_rule_version,
            expected_world_version=self._expected_world_version,
            expected_rules_hash=self._expected_rules_hash,
            expected_validator_version=self._expected_validator_version,
            expected_world_tick=expected_world_tick,
        )

    def rollback_to_verified_save(
        self,
        account_id: str,
        save_id: str,
        *,
        expected_rule_version: str,
        expected_world_version: str,
        expected_rules_hash: str,
        expected_validator_version: str | None = None,
        expected_world_tick: int | None = None,
    ) -> GameSession:
        """Restore one verified historical snapshot and append an immutable rollback ledger."""
        account = self._validate_account_id(account_id)
        with self._lock:
            target = self._store.load(account, save_id)
            restored = restore_verified_save_record(
                target,
                expected_rule_version=expected_rule_version,
                expected_world_version=expected_world_version,
                expected_rules_hash=expected_rules_hash,
                expected_validator_version=expected_validator_version,
            )
            latest = self._store.latest_save(account)
            rollback_record = SaveRecord(
                save_id=str(uuid4()),
                save_version=(latest.save_version + 1) if latest else 1,
                created_at=datetime.now(timezone.utc).isoformat(),
                in_game_datetime=target.in_game_datetime,
                parent_save_id=latest.save_id if latest else None,
                rule_version=target.rule_version,
                world_version=target.world_version,
                rules_hash=target.rules_hash,
                validator_version=target.validator_version,
                validation_execution_id=target.validation_execution_id,
                last_validated_at=target.last_validated_at,
                validation_result="롤백 완료",
                rollback_save_id=target.save_id,
                change_summary={"kind": "verified_rollback", "target_save_id": target.save_id},
                state=restored,
            )
            session = self._sessions.get(account)
            if session is None:
                session = GameSession(
                    GameState(),
                    save_store=self._store,
                    account_id=account,
                    save_record_factory=self._record_factory(account),
                )
            session.rollback_to_verified_save(
                self._store,
                account,
                target,
                rollback_record,
                expected_rule_version=expected_rule_version,
                expected_world_version=expected_world_version,
                expected_rules_hash=expected_rules_hash,
                expected_validator_version=expected_validator_version,
                expected_world_tick=expected_world_tick,
            )
            self._sessions[account] = session
            return session

    def rollback_to_configured_verified_save(
        self,
        account_id: str,
        save_id: str,
        *,
        expected_world_tick: int | None = None,
    ) -> GameSession:
        if self._expected_rules_hash is None or self._expected_validator_version is None:
            raise UnverifiedSaveOnRestart("active rules hash and validator version must be configured; verified rollback is blocked")
        return self.rollback_to_verified_save(
            account_id,
            save_id,
            expected_rule_version=self._expected_rule_version,
            expected_world_version=self._expected_world_version,
            expected_rules_hash=self._expected_rules_hash,
            expected_validator_version=self._expected_validator_version,
            expected_world_tick=expected_world_tick,
        )

    @property
    def verified_restore_configured(self) -> bool:
        return self._expected_rules_hash is not None and self._expected_validator_version is not None

    def account_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def pending_validation_count(self) -> int:
        """Count accounts whose latest durable snapshot still awaits sidecar attestation."""
        with self._lock:
            pending = 0
            for account_id in self._store.list_account_ids():
                latest = self._store.latest_save(account_id)
                if latest is not None and latest.validation_result in {"미검증", "미연결", "검증 대기"}:
                    pending += 1
            return pending

    def save_count(self, account_id: str) -> int:
        account = self._validate_account_id(account_id)
        return len(self._store.list_saves(account))

    def list_save_summaries(self, account_id: str) -> list[dict[str, object]]:
        """Return account-scoped save metadata without exposing snapshot state."""
        account = self._validate_account_id(account_id)
        return [
            {
                "save_id": record.save_id,
                "save_version": record.save_version,
                "created_at": record.created_at,
                "in_game_datetime": record.in_game_datetime,
                "parent_save_id": record.parent_save_id,
                "rule_version": record.rule_version,
                "world_version": record.world_version,
                "rules_hash": record.rules_hash,
                "validator_version": record.validator_version,
                "validation_execution_id": record.validation_execution_id,
                "last_validated_at": record.last_validated_at,
                "validation_result": record.validation_result,
                "rollback_save_id": record.rollback_save_id,
                "player_deceased": bool(
                    record.state.player is not None
                    and (
                        record.state.player.life_status == "사망"
                        or (
                            isinstance(record.state.player.life_status, dict)
                            and record.state.player.life_status.get("status") == "사망"
                        )
                    )
                ),
            }
            for record in self._store.list_saves(account)
        ]


__all__ = ["AccountSessionRegistry", "UnverifiedSaveOnRestart"]
