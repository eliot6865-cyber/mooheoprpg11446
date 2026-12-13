"""Authenticated API boundaries for player injury treatment actions."""

from fastapi.testclient import TestClient

from app.domain.models import CharacterRecord, GameState
from app.main import app
from app.services.session import GameSession


client = TestClient(app)


def treatment_session():
    player = CharacterRecord(
        character_id="player", name="주인공", hp=80, max_hp=100,
        location="clinic",
        injuries=[{
            "injury_id": "injury-1",
            "name": "왼다리 중상 부상",
            "severity": "중상",
            "body_part": "왼다리",
            "effects": {"complication": "출혈", "hp_per_shijin": -1},
            "treatment_conditions": ["의원의 진찰", "지혈 처치"],
            "status": "진행중",
        }],
    )
    doctor = CharacterRecord(
        character_id="doctor", name="의원", hp=100, max_hp=100,
        location="clinic", occupation="의원",
    )
    session = GameSession(GameState(player=player, npcs=[doctor], world_tick_shijin=0))
    session.read_player_view = lambda: {}
    return session


def test_injury_treatment_api_records_conditions_then_starts_treatment(monkeypatch):
    session = treatment_session()
    monkeypatch.setattr("app.main.get_authenticated_game_session", lambda request: session)

    recorded = client.post(
        "/api/v1/player/actions/injuries/record-treatment-condition",
        json={
            "injury_id": "injury-1",
            "condition": "의원의 진찰",
            "expected_world_tick": 0,
        },
    )
    assert recorded.status_code == 200
    assert recorded.json()["recorded"] is True

    missing = client.post(
        "/api/v1/player/actions/injuries/begin-treatment",
        json={"injury_id": "injury-1", "expected_world_tick": 0},
    )
    assert missing.status_code == 422
    assert "lack linked event evidence" in missing.json()["detail"]

    second = client.post(
        "/api/v1/player/actions/injuries/record-treatment-condition",
        json={
            "injury_id": "injury-1",
            "condition": "지혈 처치",
            "expected_world_tick": 0,
        },
    )
    assert second.status_code == 200

    started = client.post(
        "/api/v1/player/actions/injuries/begin-treatment",
        json={"injury_id": "injury-1", "expected_world_tick": 0},
    )
    assert started.status_code == 200
    assert started.json()["treatment_started"] is True
    assert session.snapshot().player.injuries[0]["status"] == "치료중"

    too_early = client.post(
        "/api/v1/player/actions/injuries/complete-treatment",
        json={"injury_id": "injury-1", "expected_world_tick": 0},
    )
    assert too_early.status_code == 422
    assert "minimum treatment duration" in too_early.json()["detail"]

    session.apply(
        lambda state: GameState.model_validate({
            **state.model_dump(),
            "world_tick_shijin": 6,
        }),
        expected_world_tick=0,
    )
    completed = client.post(
        "/api/v1/player/actions/injuries/complete-treatment",
        json={"injury_id": "injury-1", "expected_world_tick": 6},
    )
    assert completed.status_code == 200
    assert completed.json()["treatment_completed"] is True
    assert session.snapshot().player.injuries[0]["status"] == "회복"


def test_injury_treatment_api_rejects_extra_fields_and_blank_values():
    extra = client.post(
        "/api/v1/player/actions/injuries/record-treatment-condition",
        json={
            "injury_id": "injury-1",
            "condition": "의원의 진찰",
            "expected_world_tick": 0,
            "satisfied_treatment_conditions": ["의원의 진찰", "지혈 처치"],
        },
    )
    blank = client.post(
        "/api/v1/player/actions/injuries/begin-treatment",
        json={"injury_id": " ", "expected_world_tick": 0},
    )
    assert extra.status_code == 422
    assert blank.status_code == 422
