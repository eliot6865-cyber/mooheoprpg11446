"""Regression guards for authenticated player API boundaries."""

from app.main import app


def test_player_view_is_exposed_only_as_an_authenticated_read_route():
    """Only the player projection route is public, and it requires a session."""
    public_paths = {
        route.path
        for route in app.routes
        if hasattr(route, "path")
    }

    assert "/api/v1/player/view" in public_paths
    assert not any(
        path.startswith("/api/v1/session")
        for path in public_paths
    )


def test_campaign_blueprint_and_readiness_do_not_claim_playable_beta():
    """A connected API scaffold is not a playable campaign/session."""
    from fastapi.testclient import TestClient

    client = TestClient(app)
    blueprint = client.get("/api/v1/campaign/blueprint")
    readiness = client.get("/api/v1/runtime/readiness")

    assert blueprint.status_code == 200
    assert blueprint.json()["player_character"] == "not_created"
    assert blueprint.json()["initial_world_state"] == "seeded_on_first_campaign_creation"
    assert readiness.status_code == 200
    assert readiness.json()["gameplay_session"] == "not_ready"
    assert readiness.json()["playable_beta"] is False
    assert "authenticated_account_identity" not in readiness.json()["blockers"]
    assert "player_read_api_session_binding" not in readiness.json()["blockers"]
    assert "unverified_save_restart_gate" not in readiness.json()["blockers"]



def test_player_view_requires_a_valid_kakao_session(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    client = TestClient(app)
    response = client.get("/api/v1/player/view")
    assert response.status_code == 401


def test_player_view_does_not_expose_uncreated_or_other_account_state(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, GameState
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    config = kakao_auth.load_config()
    client = TestClient(app)

    empty_cookie = kakao_auth.issue_session_cookie("kakao:1001", config)
    client.cookies.set(kakao_auth.SESSION_COOKIE_NAME, empty_cookie, path="/")
    empty = client.get("/api/v1/player/view")
    assert empty.status_code == 409

    player_state = GameState(player=CharacterRecord(
        character_id="player-a", name="계정 A", core_stats={
            "STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10
        }
    ))
    registry.get_or_create("kakao:1001")._state = player_state
    view = client.get("/api/v1/player/view")
    assert view.status_code == 200
    assert view.json()["dashboard"]["character"]["name"] == "계정 A"

    other_cookie = kakao_auth.issue_session_cookie("kakao:2002", config)
    client.cookies.set(kakao_auth.SESSION_COOKIE_NAME, other_cookie, path="/")
    other = client.get("/api/v1/player/view")
    assert other.status_code == 409


def test_accept_quest_action_requires_authenticated_session_and_uses_session_player(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, GameState, QuestRecord
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    client = TestClient(app)

    unauthenticated = client.post(
        "/api/v1/player/actions/accept-quest",
        json={"quest_id": "quest-1", "expected_world_tick": 0},
    )
    assert unauthenticated.status_code == 401

    state = GameState(
        player=CharacterRecord(
            character_id="player-a",
            name="계정 A",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        ),
        npcs=[CharacterRecord(character_id="npc-a", name="NPC")],
        quests=[QuestRecord(
            quest_id="quest-1",
            acceptance_mode="협력",
            status="모집중",
            objective="산길을 조사한다",
        )],
    )
    registry.get_or_create("kakao:1001")._state = state
    config = kakao_auth.load_config()
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    accepted = client.post(
        "/api/v1/player/actions/accept-quest",
        json={"quest_id": "quest-1", "expected_world_tick": 0},
    )
    assert accepted.status_code == 200
    payload = accepted.json()
    assert payload["accepted"] is True
    assert payload["quest_id"] == "quest-1"
    assert payload["player"]["quest_journal"][0]["participation"]["character_id"] == "player-a"
    assert payload["player"]["quest_journal"][0]["participation"]["status"] == "수락"


def test_accept_quest_action_rejects_stale_clock_and_client_supplied_identity(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, GameState, QuestRecord
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    state = GameState(
        player=CharacterRecord(
            character_id="player-a",
            name="계정 A",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        ),
        quests=[QuestRecord(
            quest_id="quest-1",
            acceptance_mode="협력",
            status="모집중",
            objective="산길을 조사한다",
        )],
    )
    registry.get_or_create("kakao:1001")._state = state
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    stale = client.post(
        "/api/v1/player/actions/accept-quest",
        json={"quest_id": "quest-1", "expected_world_tick": 1},
    )
    assert stale.status_code == 409
    assert registry.get_or_create("kakao:1001").snapshot().quest_participations == []

    forged_identity = client.post(
        "/api/v1/player/actions/accept-quest",
        json={"quest_id": "quest-1", "expected_world_tick": 0, "character_id": "npc-a"},
    )
    assert forged_identity.status_code == 422
    assert registry.get_or_create("kakao:1001").snapshot().quest_participations == []



def test_quest_panel_exposes_only_the_authenticated_quest_acceptance_control():
    from pathlib import Path

    static_dir = Path(__file__).parents[1] / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    javascript = (static_dir / "app.js").read_text(encoding="utf-8")

    assert 'id="quest-accept-controls"' in html
    assert 'id="quest-accept-form"' in html
    assert 'id="quest-accept-id"' in html
    assert '"/api/v1/player/actions/accept-quest"' in javascript
    assert "playerReadModel.dashboard.world_clock.tick" in javascript
    assert "index !== 13" in javascript



def test_player_can_voluntarily_abandon_only_their_own_active_quest(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, GameState, QuestRecord
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth
    from app.services.player_quest_actions import PlayerQuestActions
    from app.services.session import GameSession

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    state = GameState(
        player=CharacterRecord(
            character_id="player-a",
            name="계정 A",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        ),
        quests=[QuestRecord(
            quest_id="quest-1",
            acceptance_mode="협력",
            status="모집중",
            objective="산길을 조사한다",
        )],
    )
    session = registry.get_or_create("kakao:1001")
    session._state = PlayerQuestActions(GameSession(state)).accept(
        "quest-1", expected_world_tick=0,
    )
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    abandoned = client.post(
        "/api/v1/player/actions/abandon-quest",
        json={"quest_id": "quest-1", "expected_world_tick": 0},
    )
    assert abandoned.status_code == 200
    payload = abandoned.json()
    assert payload["abandoned"] is True
    assert payload["player"]["quest_journal"][0]["participation"]["status"] == "포기"
    assert session.snapshot().quest_participations[0].status == "포기"

    duplicate = client.post(
        "/api/v1/player/actions/abandon-quest",
        json={"quest_id": "quest-1", "expected_world_tick": 0},
    )
    assert duplicate.status_code == 422



def test_quest_panel_exposes_authenticated_accept_and_voluntary_abandon_controls():
    from pathlib import Path

    static_dir = Path(__file__).parents[1] / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    javascript = (static_dir / "app.js").read_text(encoding="utf-8")

    assert 'id="quest-abandon-controls" class="preview-card" hidden' in html
    assert 'id="quest-abandon-form"' in html
    assert '"/api/v1/player/actions/abandon-quest"' in javascript
    assert 'document.getElementById("quest-abandon-controls").hidden = index !== 13' in javascript



def test_player_can_share_only_already_known_information_accurately(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, EventRecord, GameState, InformationRecord
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    state = GameState(
        player=CharacterRecord(
            character_id="player-a", name="주인공", location="장안",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        ),
        npcs=[CharacterRecord(character_id="npc-a", name="동행인", location="장안")],
        events=[EventRecord(
            event_id="source-event",
            occurred_at="서기 900년 1월 1일 자시",
            location="장안",
            related_entities=["player-a"],
            event_type="정보 원천",
            result="주인공이 사실을 알게 됨",
        )],
        information=[InformationRecord(
            information_id="known-fact",
            subject_id="secret-subject",
            source_event_id="source-event",
            confidence="확인",
            visibility="비공개",
            summary="주인공이 알고 있는 비밀",
            known_by=["player-a"],
        )],
    )
    session = registry.get_or_create("kakao:1001")
    session._state = state
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    response = client.post(
        "/api/v1/player/actions/share-information",
        json={
            "recipient_id": "npc-a",
            "source_information_id": "known-fact",
            "expected_world_tick": 0,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["transmitted"] is True
    assert payload["mode"] == "정확전달"
    assert payload["recipient_belief"] == "보류"
    assert session.snapshot().information[0].known_by == ["player-a", "npc-a"]
    assert session.snapshot().information_transmissions[0].sender_id == "player-a"
    assert session.snapshot().information_transmissions[0].recipient_id == "npc-a"


def test_information_sharing_rejects_forged_mode_and_stale_clock(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, EventRecord, GameState, InformationRecord
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    session = registry.get_or_create("kakao:1001")
    session._state = GameState(
        player=CharacterRecord(
            character_id="player-a", name="주인공", location="장안",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        ),
        npcs=[CharacterRecord(character_id="npc-a", name="동행인", location="장안")],
        events=[EventRecord(
            event_id="source-event", occurred_at="서기 900년 1월 1일 자시",
            location="장안", related_entities=["player-a"],
            event_type="정보 원천", result="주인공이 사실을 알게 됨",
        )],
        information=[InformationRecord(
            information_id="known-fact", subject_id="secret-subject",
            source_event_id="source-event", confidence="확인", visibility="비공개",
            summary="주인공이 알고 있는 비밀", known_by=["player-a"],
        )],
    )
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    forged = client.post(
        "/api/v1/player/actions/share-information",
        json={
            "recipient_id": "npc-a", "source_information_id": "known-fact",
            "expected_world_tick": 0, "mode": "왜곡",
        },
    )
    assert forged.status_code == 422
    stale = client.post(
        "/api/v1/player/actions/share-information",
        json={
            "recipient_id": "npc-a", "source_information_id": "known-fact",
            "expected_world_tick": 1,
        },
    )
    assert stale.status_code == 409
    assert session.snapshot().information[0].known_by == ["player-a"]


def test_information_panel_has_authenticated_exact_sharing_controls():
    from pathlib import Path

    static_dir = Path(__file__).parents[1] / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    javascript = (static_dir / "app.js").read_text(encoding="utf-8")

    assert 'id="information-share-controls" class="preview-card" hidden' in html
    assert 'id="information-share-form"' in html
    assert '"/api/v1/player/actions/share-information"' in javascript
    assert "playerReadModel?.known_information" in javascript



def test_player_can_gift_only_their_own_currency_through_the_authenticated_session(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, GameState
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    session = registry.get_or_create("kakao:1001")
    session._state = GameState(
        player=CharacterRecord(
            character_id="player-a", name="주인공", currency_wen=1000,
            location="장안",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        ),
        npcs=[CharacterRecord(character_id="npc-a", name="동행인", currency_wen=50)],
    )
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    response = client.post(
        "/api/v1/player/actions/gift-currency",
        json={"recipient_id": "npc-a", "amount_wen": 300, "expected_world_tick": 0},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["transferred"] is True
    assert payload["amount_wen"] == 300
    assert payload["transaction_type"] == "증여"
    assert session.snapshot().player.currency_wen == 700
    assert session.snapshot().npcs[0].currency_wen == 350
    assert session.snapshot().currency_transactions[0].transaction_type == "증여"


def test_currency_gift_rejects_forged_transaction_fields_stale_clock_and_overspending(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, GameState
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    session = registry.get_or_create("kakao:1001")
    session._state = GameState(
        player=CharacterRecord(
            character_id="player-a", name="주인공", currency_wen=100,
            location="장안",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        ),
        npcs=[CharacterRecord(character_id="npc-a", name="동행인", currency_wen=0)],
    )
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    forged = client.post(
        "/api/v1/player/actions/gift-currency",
        json={
            "recipient_id": "npc-a", "amount_wen": 10, "expected_world_tick": 0,
            "transaction_type": "대여",
        },
    )
    assert forged.status_code == 422
    stale = client.post(
        "/api/v1/player/actions/gift-currency",
        json={"recipient_id": "npc-a", "amount_wen": 10, "expected_world_tick": 1},
    )
    assert stale.status_code == 409
    overspend = client.post(
        "/api/v1/player/actions/gift-currency",
        json={"recipient_id": "npc-a", "amount_wen": 101, "expected_world_tick": 0},
    )
    assert overspend.status_code == 422
    assert session.snapshot().player.currency_wen == 100
    assert session.snapshot().currency_transactions == []


def test_economy_panel_has_authenticated_currency_gift_control():
    from pathlib import Path

    static_dir = Path(__file__).parents[1] / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    javascript = (static_dir / "app.js").read_text(encoding="utf-8")

    assert 'id="currency-gift-controls" class="preview-card" hidden' in html
    assert 'id="currency-gift-form"' in html
    assert '"/api/v1/player/actions/gift-currency"' in javascript
    assert "playerReadModel.economy.balance_wen" in javascript



def test_player_can_create_a_family_with_the_authenticated_player_as_founder(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, GameState
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    session = registry.get_or_create("kakao:1001")
    session._state = GameState(
        player=CharacterRecord(
            character_id="player-a", name="주인공", location="장안",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        )
    )
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    response = client.post(
        "/api/v1/player/actions/create-family",
        json={"name": "청운가", "expected_world_tick": 0},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["created"] is True
    assert payload["name"] == "청운가"
    family = session.snapshot().families[0]
    assert family.founder_id == "player-a"
    assert family.head_id == "player-a"
    assert family.member_ids == ["player-a"]
    assert payload["player"]["family_history"][0]["family_id"] == family.family_id


def test_family_creation_rejects_client_supplied_founder_and_stale_clock(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, GameState
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    session = registry.get_or_create("kakao:1001")
    session._state = GameState(
        player=CharacterRecord(
            character_id="player-a", name="주인공", location="장안",
            core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
        )
    )
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    forged = client.post(
        "/api/v1/player/actions/create-family",
        json={"name": "청운가", "expected_world_tick": 0, "founder_id": "npc-a"},
    )
    assert forged.status_code == 422
    stale = client.post(
        "/api/v1/player/actions/create-family",
        json={"name": "청운가", "expected_world_tick": 1},
    )
    assert stale.status_code == 409
    assert session.snapshot().families == []


def test_family_panel_has_authenticated_family_creation_control():
    from pathlib import Path

    static_dir = Path(__file__).parents[1] / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    javascript = (static_dir / "app.js").read_text(encoding="utf-8")

    assert 'id="family-create-controls" class="preview-card" hidden' in html
    assert 'id="family-create-form"' in html
    assert '"/api/v1/player/actions/create-family"' in javascript
    assert "playerReadModel.dashboard.world_clock.tick" in javascript

def test_authenticated_save_metadata_is_available_after_restart_without_activating_snapshot(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    database = tmp_path / "save-ui.sqlite3"
    first_process = AccountSessionRegistry(database)
    first_process.get_or_create("kakao:1001").apply(
        lambda state: state.model_copy(update={"world_state": {"private_marker": "hidden"}})
    )
    restarted = AccountSessionRegistry(database)
    monkeypatch.setattr(main_module, "_account_sessions", restarted)
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )

    saves = client.get("/api/v1/player/saves")
    assert saves.status_code == 200
    payload = saves.json()
    assert len(payload["saves"]) == 1
    assert payload["saves"][0]["validation_result"] == "미검증"
    assert payload["activation_available"] is False
    assert "private_marker" not in saves.text
    assert client.get("/api/v1/player/view").status_code == 503

    unauthenticated = TestClient(app).get("/api/v1/player/saves")
    assert unauthenticated.status_code == 401


def test_authenticated_item_gift_requires_player_ownership_and_same_location(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, EventRecord, GameState, ItemRecord
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    state = GameState(
        player=CharacterRecord(
            character_id="player-a",
            name="주인공",
            location="장안",
        ),
        npcs=[CharacterRecord(
            character_id="npc-a",
            name="동행인",
            location="장안",
        )],
        items=[ItemRecord(
            item_id="gift-item",
            category="도구",
            name="횃불",
            quantity=2,
            weight=1,
            owner_id="player-a",
            holder_id="player-a",
            current_location="장안",
            acquisition_event_id="gift-item:acquired",
        )],
        events=[EventRecord(
            event_id="gift-item:acquired",
            occurred_at="서기 900년 1월 1일 자시",
            location="장안",
            cause="획득",
            related_entities=["gift-item", "player-a"],
            event_type="물품 획득",
            result="횃불 획득",
        )],
    )
    registry.get_or_create("kakao:1001")._state = state
    client = TestClient(app)
    payload = {
        "item_id": "gift-item",
        "recipient_id": "npc-a",
        "expected_world_tick": 0,
    }

    unauthenticated = TestClient(app).post(
        "/api/v1/player/actions/transfer-item",
        json=payload,
    )
    assert unauthenticated.status_code == 401

    config = kakao_auth.load_config()
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )
    forged = client.post(
        "/api/v1/player/actions/transfer-item",
        json={**payload, "new_owner_id": "attacker"},
    )
    assert forged.status_code == 422
    assert registry.get_or_create("kakao:1001").snapshot().items[0].owner_id == "player-a"

    transferred = client.post(
        "/api/v1/player/actions/transfer-item",
        json=payload,
    )
    assert transferred.status_code == 200
    body = transferred.json()
    assert body["transferred"] is True
    assert body["transfer_kind"] == "증여"
    assert (body["item"]["owner_id"], body["item"]["holder_id"]) == ("npc-a", "npc-a")
    assert body["item"]["quantity"] == 2
    assert body["player"]["inventory"]["held"] == []
    assert body["player"]["inventory"]["transfer_history"][-1]["item_id"] == "gift-item"


def test_item_gift_rejects_non_colocated_recipient_and_nonowned_item(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_module
    from app.domain.models import CharacterRecord, EventRecord, GameState, ItemRecord
    from app.services.account_runtime import AccountSessionRegistry
    from app.services import kakao_auth

    monkeypatch.setenv("KAKAO_REST_API_KEY", "test-rest-key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback")
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-secret-with-enough-entropy")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    registry = AccountSessionRegistry()
    monkeypatch.setattr(main_module, "_account_sessions", registry)
    state = GameState(
        player=CharacterRecord(character_id="player-a", name="주인공", location="장안"),
        npcs=[CharacterRecord(character_id="npc-a", name="상대", location="낙양")],
        items=[ItemRecord(
            item_id="gift-item",
            category="도구",
            name="횃불",
            quantity=1,
            weight=1,
            owner_id="player-a",
            holder_id="player-a",
            current_location="장안",
            acquisition_event_id="gift-item:acquired",
        )],
        events=[EventRecord(
            event_id="gift-item:acquired",
            occurred_at="900-01-01T23:00",
            location="장안",
            cause="획득",
            related_entities=["gift-item", "player-a"],
            event_type="물품 획득",
            result="횃불 획득",
        )],
    )
    registry.get_or_create("kakao:1001")._state = state
    config = kakao_auth.load_config()
    client = TestClient(app)
    client.cookies.set(
        kakao_auth.SESSION_COOKIE_NAME,
        kakao_auth.issue_session_cookie("kakao:1001", config),
        path="/",
    )
    payload = {
        "item_id": "gift-item",
        "recipient_id": "npc-a",
        "expected_world_tick": 0,
    }
    non_colocated = client.post("/api/v1/player/actions/transfer-item", json=payload)
    assert non_colocated.status_code == 422
    assert registry.get_or_create("kakao:1001").snapshot().items[0].owner_id == "player-a"

    state = registry.get_or_create("kakao:1001").snapshot()
    registry.get_or_create("kakao:1001")._state = state.model_copy(update={
        "npcs": [state.npcs[0].model_copy(update={"location": "장안"})],
        "items": [state.items[0].model_copy(update={"owner_id": "npc-a"})],
    })
    not_owned = client.post("/api/v1/player/actions/transfer-item", json=payload)
    assert not_owned.status_code == 422
    assert registry.get_or_create("kakao:1001").snapshot().items[0].owner_id == "npc-a"
