"""Local, offline save records validated against the active canonical rules.

These records are deliberately marked 미검증: a local checksum detects accidental
corruption but is not an external signature or anti-cheat attestation.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from uuid import uuid4

from app.domain.calendar import format_world_datetime
from app.domain.models import GameState, SaveRecord


def create_local_save_record(
    state: GameState,
    *,
    rule_version: str,
    world_version: str,
    rules_hash: str,
    save_id: str | None = None,
    save_version: int = 1,
    created_at: str | None = None,
    parent_save_id: str | None = None,
) -> SaveRecord:
    """Create a detached local snapshot without claiming external validation."""
    if not isinstance(state, GameState):
        raise TypeError("state must be a validated GameState")
    for name, value in (
        ("rule_version", rule_version),
        ("world_version", world_version),
        ("rules_hash", rules_hash),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a non-empty string")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", rules_hash):
        raise ValueError("rules_hash must be a lowercase SHA-256 digest")
    if isinstance(save_version, bool) or not isinstance(save_version, int) or save_version < 1:
        raise ValueError("save_version must be a positive integer")
    identifier = save_id or str(uuid4())
    timestamp = created_at or datetime.now(timezone.utc).isoformat()
    validated_state = GameState.model_validate(state.model_dump())
    return SaveRecord(
        save_id=identifier,
        save_version=save_version,
        created_at=timestamp,
        in_game_datetime=format_world_datetime(validated_state.world_tick_shijin),
        parent_save_id=parent_save_id,
        rule_version=rule_version,
        world_version=world_version,
        rules_hash=rules_hash,
        validation_result="미검증",
        state=validated_state,
    )


def restore_local_save_record(
    value: SaveRecord | dict,
    *,
    expected_rule_version: str,
    expected_world_version: str,
    expected_rules_hash: str,
) -> GameState:
    """Validate a local save fully before returning a detached GameState.

    External validator statuses are never trusted or required in this offline
    model. Only records explicitly marked 미검증 with no validator attestation
    may be restored through this path.
    """
    record = SaveRecord.model_validate(
        value.model_dump() if isinstance(value, SaveRecord) else value
    )
    for name, expected in (
        ("expected_rule_version", expected_rule_version),
        ("expected_world_version", expected_world_version),
        ("expected_rules_hash", expected_rules_hash),
    ):
        if not isinstance(expected, str) or not expected.strip():
            raise ValueError(f"{name} must be a non-empty string")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", expected_rules_hash):
        raise ValueError("expected_rules_hash must be a lowercase SHA-256 digest")
    if record.save_version < 1:
        raise ValueError("local save version must be positive")
    if record.rule_version != expected_rule_version:
        raise ValueError("local save rule version does not match the active rules")
    if record.world_version != expected_world_version:
        raise ValueError("local save world version does not match the active world")
    if record.rules_hash != expected_rules_hash:
        raise ValueError("local save rules hash does not match the active canonical rules")
    if record.validation_result != "미검증":
        raise ValueError("local save must not claim external validation")
    if any((
        record.validator_version,
        record.validation_execution_id,
        record.last_validated_at,
    )):
        raise ValueError("local save cannot contain external validator attestation")
    return GameState.model_validate(record.state.model_dump()).model_copy(deep=True)


__all__ = ["create_local_save_record", "restore_local_save_record"]
