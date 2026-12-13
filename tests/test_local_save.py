import pytest

from app.domain.models import GameState, SaveRecord
from app.services.local_save import create_local_save_record, restore_local_save_record


RULES_HASH = "sha256:" + "a" * 64


def test_local_save_round_trip_keeps_state_and_marks_unverified():
    state = GameState(world_tick_shijin=12, world_state={"local_note": "preserve"})
    record = create_local_save_record(
        state,
        rule_version="1.1",
        world_version="2.0",
        rules_hash=RULES_HASH,
        save_id="local-save-1",
    )

    restored = restore_local_save_record(
        record,
        expected_rule_version="1.1",
        expected_world_version="2.0",
        expected_rules_hash=RULES_HASH,
    )

    assert record.validation_result == "미검증"
    assert record.rules_hash == RULES_HASH
    assert restored == state
    assert restored is not state


@pytest.mark.parametrize(
    ("field", "expected", "message"),
    [
        ("rule_version", "9.9", "rule version"),
        ("world_version", "9.9", "world version"),
        ("rules_hash", "sha256:" + "b" * 64, "rules hash"),
    ],
)
def test_local_save_rejects_incompatible_canonical_metadata(field, expected, message):
    record = create_local_save_record(
        GameState(),
        rule_version="1.1",
        world_version="2.0",
        rules_hash=RULES_HASH,
    )
    values = {
        "expected_rule_version": "1.1",
        "expected_world_version": "2.0",
        "expected_rules_hash": RULES_HASH,
    }
    values[{
        "rule_version": "expected_rule_version",
        "world_version": "expected_world_version",
        "rules_hash": "expected_rules_hash",
    }[field]] = expected

    with pytest.raises(ValueError, match=message):
        restore_local_save_record(record, **values)


def test_local_save_rejects_external_validator_claims():
    record = create_local_save_record(
        GameState(),
        rule_version="1.1",
        world_version="2.0",
        rules_hash=RULES_HASH,
    )
    forged = record.model_copy(update={
        "validation_result": "검증 통과",
        "validator_version": "external-validator",
        "validation_execution_id": "execution-1",
        "last_validated_at": "2026-12-13T00:00:00+00:00",
    })

    with pytest.raises(ValueError, match="must not claim external validation"):
        restore_local_save_record(
            forged,
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash=RULES_HASH,
        )


def test_local_save_rejects_attestation_metadata_even_when_unverified():
    record = create_local_save_record(
        GameState(),
        rule_version="1.1",
        world_version="2.0",
        rules_hash=RULES_HASH,
    )
    forged = record.model_copy(update={"validator_version": "external-validator"})

    with pytest.raises(ValueError, match="cannot contain external validator"):
        restore_local_save_record(
            forged,
            expected_rule_version="1.1",
            expected_world_version="2.0",
            expected_rules_hash=RULES_HASH,
        )
