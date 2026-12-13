"""Persistent server-authoritative character creation draft tests."""
import pytest

from app.services.player_character_creation_actions import PlayerCharacterCreationActions
from app.services.session import GameSession


def test_character_draft_generates_all_rolls_and_commits_confirmed_player():
    session = GameSession()
    actions = PlayerCharacterCreationActions(session)
    draft_state = actions.create_draft(
        background_id="wudang_outer_disciple", name="검객", age=20, gender="남성",
        expected_world_tick=0,
    )
    draft = draft_state.character_creation_draft
    assert draft is not None
    assert len(draft.rolls) == 21
    assert len([key for key in draft.rolls if key.startswith("weapon_affinity_roll__")]) == 12
    assert draft.rerolled_fields == []
    assert draft_state.player is None

    committed = actions.confirm(expected_world_tick=0)
    assert committed.player is not None
    assert committed.player.name == "검객"
    assert len(committed.player.weapon_affinities) == 12
    assert {item.weapon_type for item in committed.player.weapon_affinities} == {
        "검", "도", "창", "극·월아", "봉", "쌍검", "비수·단도",
        "암기", "활·궁", "편·연병기", "부채·철선", "선장·석장",
    }
    assert committed.character_creation_draft is None
    assert len(committed.npcs) == 10
    assert len(committed.factions) == 21


def test_character_draft_reroll_limit_is_two_distinct_fields_and_server_generated(monkeypatch):
    import app.services.player_character_creation_actions as module

    session = GameSession()
    actions = PlayerCharacterCreationActions(session)
    actions.create_draft(
        background_id="shaolin_outer_disciple", name="무인", age=19, gender="남성",
        expected_world_tick=0,
    )
    rolls = iter([99, 99])
    monkeypatch.setattr(module.secrets, "randbelow", lambda upper: next(rolls))
    changed = actions.reroll("talent_roll", expected_world_tick=0)
    assert changed.character_creation_draft.rolls["talent_roll"] == 100
    assert changed.character_creation_draft.rerolled_fields == ["talent_roll"]
    with pytest.raises(ValueError, match="only once"):
        actions.reroll("talent_roll", expected_world_tick=0)
    changed = actions.reroll("constitution_roll", expected_world_tick=0)
    assert changed.character_creation_draft.rolls["constitution_roll"] == 100
    assert changed.character_creation_draft.rerolled_fields == ["constitution_roll", "talent_roll"]
    with pytest.raises(ValueError, match="allowance has been exhausted"):
        actions.reroll("STR", expected_world_tick=0)


def test_character_draft_rejects_client_rolls_invalid_background_and_stale_tick_atomically():
    session = GameSession()
    actions = PlayerCharacterCreationActions(session)
    before = session.snapshot()
    with pytest.raises(ValueError, match="unknown starting background"):
        actions.create_draft(
            background_id="invented", name="무인", age=19, gender="남성",
            expected_world_tick=0,
        )
    with pytest.raises(TypeError):
        actions.create_draft(
            background_id="shaolin_outer_disciple", name="무인", age=19, gender="남성",
            talent_roll=100, expected_world_tick=0,
        )
    assert session.snapshot() == before
    actions.create_draft(
        background_id="shaolin_outer_disciple", name="무인", age=19, gender="남성",
        expected_world_tick=0,
    )
    before = session.snapshot()
    with pytest.raises(ValueError, match="world clock changed"):
        actions.reroll("STR", expected_world_tick=1)
    assert session.snapshot() == before
