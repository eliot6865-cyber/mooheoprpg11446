"""FastAPI entry point for the canonical wuxia RPG beta."""

from pathlib import Path
import os
import secrets
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse

from app.services.account_runtime import AccountSessionRegistry, UnverifiedSaveOnRestart
from app.services.canonical_rules_hash import compute_canonical_rules_hash
from app.services.character_creation import STARTING_BACKGROUNDS, available_starting_backgrounds, create_initial_campaign
from app.services.initial_world import initialize_canonical_world
from uuid import uuid4

from app.domain.calendar import format_world_datetime
from app.domain.models import EventRecord
from app.services.player_quest_actions import PlayerQuestActions
from app.services.player_information_actions import PlayerInformationActions
from app.services.player_currency_actions import PlayerCurrencyActions
from app.services.player_inventory_actions import PlayerInventoryActions
from app.services.player_family_actions import PlayerFamilyActions
from app.services.player_progression_actions import PlayerProgressionActions
from app.services.player_combat_actions import PlayerCombatActions
from app.services.player_training_actions import PlayerTrainingActions
from app.services.player_travel_actions import PlayerTravelActions
from app.services.player_opportunity_actions import PlayerOpportunityActions
from app.services.player_character_creation_actions import PlayerCharacterCreationActions
from app.services.player_injury_actions import PlayerInjuryActions
from app.services.kakao_auth import (
    KakaoAuthError,
    OAUTH_STATE_COOKIE_NAME,
    OAUTH_STATE_MAX_AGE_SECONDS,
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE_SECONDS,
    build_authorization_url,
    create_oauth_state,
    exchange_authorization_code,
    fetch_kakao_account_id,
    issue_session_cookie,
    load_config,
    read_session_cookie,
    verify_oauth_state,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from app.rules.economy import calculate_barter_value_delta_wen, calculate_market_price_wen
from app.rules.character import (
    classify_talent_roll,
    classify_constitution_rarity_roll,
    classify_constitution_subtype_roll,
    constitution_attribute_for_subtype,
    classify_yin_yang_roll,
    YIN_YANG_RARITY,
    simultaneous_meditation_method_limit,
    resolve_initial_core_stats,
)
from app.rules.combat import classify_weapon_affinity_roll, weapon_affinity_numeric_modifier
from app.rules.calculations import calculate_max_hp, calculate_max_mp

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="무협 RPG 베타",
    version="0.1.0",
    description="승인된 원본 설정을 기준으로 구축하는 무협 RPG 베타",
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# This registry is deliberately process-local until verified-save restoration
# is connected. It never loads or activates an unverified persisted snapshot.
_active_rules_hash = compute_canonical_rules_hash()
_configured_rules_hash = os.getenv("WUXIA_RULES_HASH")
if _configured_rules_hash and _configured_rules_hash != _active_rules_hash:
    raise RuntimeError("WUXIA_RULES_HASH does not match the preserved canonical documents")

_account_sessions = AccountSessionRegistry(
    expected_rule_version=os.getenv("WUXIA_RULE_VERSION", "1.1"),
    expected_world_version=os.getenv("WUXIA_WORLD_VERSION", "2.0"),
    expected_rules_hash=_active_rules_hash,
    expected_validator_version=os.getenv("WUXIA_VALIDATOR_VERSION") or "local-sidecar-1",
)


def get_authenticated_account_id(request: Request) -> str:
    """Resolve the account identity only from the server-verified Kakao cookie."""
    try:
        config = load_config()
    except KakaoAuthError as exc:
        raise HTTPException(status_code=503, detail="Authentication is not configured") from exc
    account_id = read_session_cookie(request.cookies.get(SESSION_COOKIE_NAME), config)
    if account_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return account_id


def get_authenticated_game_session(request: Request):
    """Resolve a GameSession only from the server-verified Kakao session cookie."""
    account_id = get_authenticated_account_id(request)
    try:
        return _account_sessions.get_or_create(account_id)
    except UnverifiedSaveOnRestart as exc:
        raise HTTPException(
            status_code=503,
            detail="A saved game exists but awaits external validation before safe restoration",
        ) from exc



class MarketQuoteRequest(BaseModel):
    """A non-binding market quote from caller-supplied reference indices."""

    model_config = ConfigDict(extra="forbid")

    base_price_wen: Annotated[StrictInt, Field(gt=0)]
    supply_index: Annotated[StrictInt, Field(ge=0, le=100)]
    demand_index: Annotated[StrictInt, Field(ge=0, le=100)]
    regional_price_index_percent: Annotated[StrictInt, Field(ge=50, le=150)] = 100


class BarterCompareRequest(BaseModel):
    """Explicit valuations for a non-binding barter comparison."""

    model_config = ConfigDict(extra="forbid")

    offered_values_wen: list[Annotated[StrictInt, Field(gt=0)]] = Field(min_length=1)
    requested_values_wen: list[Annotated[StrictInt, Field(gt=0)]] = Field(min_length=1)


class RandomCharacterRollPreviewRequest(BaseModel):
    """Requests secure server-generated raw rolls for supported fields only."""

    model_config = ConfigDict(extra="forbid")

    weapon_type: str = Field(min_length=1, max_length=40)
    background_id: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_weapon_type(self):
        if not self.weapon_type.strip():
            raise ValueError("weapon_type cannot be blank")
        if self.background_id is not None:
            background = STARTING_BACKGROUNDS.get(self.background_id)
            if background is None:
                raise ValueError("unknown starting background")
            if self.weapon_type != background.weapon_type:
                raise ValueError("weapon_type does not match the selected background")
        return self


class CharacterCreationDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    background_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    age: Annotated[StrictInt, Field(ge=0)]
    gender: str = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def validate_fields(self):
        if not self.background_id.strip() or not self.name.strip() or not self.gender.strip():
            raise ValueError("background_id, name and gender cannot be blank")
        return self


class CharacterCreationRerollRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str = Field(min_length=1, max_length=32)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class CharacterCreationConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class CampaignCreationRequest(BaseModel):
    """Authenticated first-campaign creation from an approved background."""

    model_config = ConfigDict(extra="forbid")

    background_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    age: Annotated[StrictInt, Field(ge=0)]
    gender: str = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def validate_text_fields(self):
        if not self.background_id.strip():
            raise ValueError("background_id cannot be blank")
        if not self.name.strip():
            raise ValueError("name cannot be blank")
        if not self.gender.strip():
            raise ValueError("gender cannot be blank")
        return self


class AcceptQuestRequest(BaseModel):
    """Accept or voluntarily abandon a quest as the authenticated session player."""

    model_config = ConfigDict(extra="forbid")

    quest_id: str = Field(min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_quest_id(self):
        if not self.quest_id.strip():
            raise ValueError("quest_id cannot be blank")
        return self


class ClaimQuestItemRewardRequest(BaseModel):
    """Claim the sole canonical shared item reward from a completed quest."""

    model_config = ConfigDict(extra="forbid")

    quest_id: str = Field(min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_quest_id(self):
        if not self.quest_id.strip():
            raise ValueError("quest_id cannot be blank")
        return self


class ShareInformationRequest(BaseModel):
    """Share one already-known fact accurately with a co-located character."""

    model_config = ConfigDict(extra="forbid")

    recipient_id: str = Field(min_length=1, max_length=128)
    source_information_id: str = Field(min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_ids(self):
        if not self.recipient_id.strip() or not self.source_information_id.strip():
            raise ValueError("recipient_id and source_information_id cannot be blank")
        return self


class TransferItemRequest(BaseModel):
    """Give one fully player-owned and player-held item stack to a co-located character."""

    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=128)
    recipient_id: str = Field(min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_ids(self):
        if not self.item_id.strip() or not self.recipient_id.strip():
            raise ValueError("item_id and recipient_id cannot be blank")
        return self


class GiftCurrencyRequest(BaseModel):
    """Send a voluntary gift from the authenticated player's own balance."""

    model_config = ConfigDict(extra="forbid")

    recipient_id: str = Field(min_length=1, max_length=128)
    amount_wen: Annotated[StrictInt, Field(gt=0)]
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_recipient_id(self):
        if not self.recipient_id.strip():
            raise ValueError("recipient_id cannot be blank")
        return self


class RecordMedicalTreatmentConditionRequest(BaseModel):
    """Record one treatment prerequisite performed by an available local medical NPC."""

    model_config = ConfigDict(extra="forbid")

    injury_id: str = Field(min_length=1, max_length=128)
    condition: str = Field(min_length=1, max_length=80)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_values(self):
        if not self.injury_id.strip() or not self.condition.strip():
            raise ValueError("injury_id and condition cannot be blank")
        return self


class UseInjuryTreatmentItemRequest(BaseModel):
    """Consume one player-held item with an explicit treatment-condition effect."""

    model_config = ConfigDict(extra="forbid")

    injury_id: str = Field(min_length=1, max_length=128)
    condition: str = Field(min_length=1, max_length=80)
    item_id: str = Field(min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_values(self):
        if not self.injury_id.strip() or not self.condition.strip() or not self.item_id.strip():
            raise ValueError("injury_id, condition and item_id cannot be blank")
        return self


class BeginInjuryTreatmentRequest(BaseModel):
    """Begin treatment after the server verifies every prerequisite event."""

    model_config = ConfigDict(extra="forbid")

    injury_id: str = Field(min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_injury_id(self):
        if not self.injury_id.strip():
            raise ValueError("injury_id cannot be blank")
        return self


class CompleteInjuryTreatmentRequest(BaseModel):
    """Complete treatment after the server verifies elapsed recovery time and physician availability."""

    model_config = ConfigDict(extra="forbid")

    injury_id: str = Field(min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_injury_id(self):
        if not self.injury_id.strip():
            raise ValueError("injury_id cannot be blank")
        return self


class CreateFamilyRequest(BaseModel):
    """Create a family whose founder is the authenticated player."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_name(self):
        if not self.name.strip():
            raise ValueError("family name cannot be blank")
        return self


class SaveRestoreRequest(BaseModel):
    """Select only the expected active world tick; validation data stays server-side."""

    model_config = ConfigDict(extra="forbid")

    expected_world_tick: Annotated[StrictInt, Field(ge=0)] | None = None


class AdvanceTimeRequest(BaseModel):
    """Advance the canonical world clock from the authenticated player session."""

    model_config = ConfigDict(extra="forbid")

    elapsed_shijin: Annotated[StrictInt, Field(gt=0)]
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class PlayerRecoveryRequest(BaseModel):
    """A player-selected canonical recovery activity and elapsed world time."""

    model_config = ConfigDict(extra="forbid")

    activity: Literal["rest", "sleep", "meditation"]
    elapsed_shijin: Annotated[StrictInt, Field(gt=0)]
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class CharacterRollPreviewRequest(BaseModel):
    """Accepts explicit raw roll results; it never rolls for clients."""

    model_config = ConfigDict(extra="forbid")

    talent_roll: Annotated[StrictInt, Field(ge=1, le=100)]
    core_stat_rolls: dict[str, StrictInt]
    weapon_type: str | None = None
    background_id: str | None = Field(default=None, min_length=1, max_length=64)
    weapon_affinity_roll: Annotated[StrictInt, Field(ge=1, le=100)] | None = None
    constitution_roll: Annotated[StrictInt, Field(ge=1, le=1000)] | None = None
    yin_yang_roll: Annotated[StrictInt, Field(ge=1, le=100)] | None = None

    @model_validator(mode="after")
    def validate_weapon_affinity_input(self):
        if (self.weapon_type is None) != (self.weapon_affinity_roll is None):
            raise ValueError("weapon_type and weapon_affinity_roll must be supplied together")
        if self.weapon_type is not None and not self.weapon_type.strip():
            raise ValueError("weapon_type cannot be blank")
        if self.background_id is not None:
            background = STARTING_BACKGROUNDS.get(self.background_id)
            if background is None:
                raise ValueError("unknown starting background")
            if self.weapon_type is not None and self.weapon_type != background.weapon_type:
                raise ValueError("weapon_type does not match the selected background")
        return self


class CombatStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_id: str = Field(min_length=1, max_length=128)
    opponent_ids: list[str] = Field(default_factory=list, min_length=0, max_length=20)
    quest_id: str | None = Field(default=None, min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_opponents(self):
        if self.target_id in self.opponent_ids or len(self.opponent_ids) != len(set(self.opponent_ids)):
            raise ValueError("opponent IDs must be unique and must not repeat target_id")
        return self


class CombatActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    encounter_id: str = Field(min_length=1, max_length=128)
    target_id: str | None = Field(default=None, min_length=1, max_length=128)
    martial_art_id: str | None = Field(default=None, min_length=1, max_length=128)
    technique_id: str | None = Field(default=None, min_length=1, max_length=128)
    quest_id: str | None = Field(default=None, min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class CombatResponseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    encounter_id: str = Field(min_length=1, max_length=128)
    response: Literal["evade", "stand", "block", "parry"]
    martial_art_id: str | None = Field(default=None, min_length=1, max_length=128)
    technique_id: str | None = Field(default=None, min_length=1, max_length=128)
    counter_martial_art_id: str | None = Field(default=None, min_length=1, max_length=128)
    counter_technique_id: str | None = Field(default=None, min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class CombatStatusRecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    encounter_id: str = Field(min_length=1, max_length=128)
    condition_id: str = Field(min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class AcquireOpportunityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opportunity_id: str = Field(min_length=1, max_length=128)
    quest_id: str | None = Field(default=None, min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class DiscoverOpportunityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opportunity_id: str = Field(min_length=1, max_length=128)
    quest_id: str | None = Field(default=None, min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class PlayerTravelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destination_location_id: str = Field(min_length=1, max_length=128)
    quest_id: str | None = Field(default=None, min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class PlayerTravelStopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


class TrainingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    training_type: Literal["core_stat", "martial_art", "technique", "insight", "meridian", "dantian"]
    target_id: str = Field(min_length=1, max_length=128)
    elapsed_shijin: Annotated[StrictInt, Field(ge=1, le=12)]
    technique_id: str | None = Field(default=None, min_length=1, max_length=128)
    expected_world_tick: Annotated[StrictInt, Field(ge=0)]


@app.get("/ui", tags=["ui"])
def read_game_ui() -> FileResponse:
    """Serve the canonical 29-panel navigation shell."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/v1/campaign/blueprint", tags=["campaign"])
def campaign_blueprint() -> dict:
    """Expose only fixed campaign-start facts from the canonical save template."""
    return {
        "rule_version": "1.1",
        "world_version": "2.0",
        "start": {
            "gregorian": "0900-01-01T23:00:00",
            "shijin": "자시",
            "dynasty": "당",
            "emperor": "당 소종 이엽",
            "reign": "광화 3년",
            "capital": "장안",
            "secondary_capital": "낙양",
        },
        "player_character": "not_created",
        "starting_backgrounds": available_starting_backgrounds(),
        "starting_location": "selected_by_character_background",
        "initial_world_state": "seeded_on_first_campaign_creation",
        "external_validator": "not_connected",
    }


def _character_creation_draft_view(session) -> dict:
    state = session.snapshot()
    draft = state.character_creation_draft
    if draft is None:
        return {"draft": None, "preview": None}
    from app.services.character_creation import STARTING_BACKGROUNDS
    background = STARTING_BACKGROUNDS[draft.background_id]
    rolls = draft.rolls
    preview = preview_character_rolls(CharacterRollPreviewRequest(
        talent_roll=rolls["talent_roll"],
        core_stat_rolls={field: rolls[field] for field in ("STR", "AGI", "STA", "DUR", "SENSE")},
        weapon_type=background.weapon_type,
        weapon_affinity_roll=rolls["weapon_affinity_roll"],
        constitution_roll=rolls["constitution_roll"],
        yin_yang_roll=rolls["yin_yang_roll"],
        background_id=draft.background_id,
    ))
    preview["roll_source"] = "server_secure_random"
    preview["committed"] = False
    preview["preview_only"] = True
    return {"draft": draft.model_dump(), "preview": preview}


@app.get("/api/v1/character-creation/draft", tags=["character"])
def read_character_creation_draft(request: Request) -> dict:
    session = get_authenticated_game_session(request)
    if session.snapshot().player is not None:
        raise HTTPException(status_code=409, detail="Campaign already initialized")
    return _character_creation_draft_view(session)


@app.post("/api/v1/character-creation/draft", tags=["character"])
def create_character_creation_draft(payload: CharacterCreationDraftRequest, request: Request) -> dict:
    session = get_authenticated_game_session(request)
    try:
        PlayerCharacterCreationActions(session).create_draft(
            background_id=payload.background_id,
            name=payload.name,
            age=payload.age,
            gender=payload.gender,
            expected_world_tick=session.snapshot().world_tick_shijin,
        )
    except ValueError as exc:
        status_code = 409 if "already exists" in str(exc) or "already initialized" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return _character_creation_draft_view(session)


@app.post("/api/v1/character-creation/draft/reroll", tags=["character"])
def reroll_character_creation_draft(payload: CharacterCreationRerollRequest, request: Request) -> dict:
    session = get_authenticated_game_session(request)
    try:
        PlayerCharacterCreationActions(session).reroll(
            payload.field,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "draft exists" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return _character_creation_draft_view(session)


@app.post("/api/v1/character-creation/confirm", tags=["character"])
def confirm_character_creation_draft(payload: CharacterCreationConfirmRequest, request: Request) -> dict:
    session = get_authenticated_game_session(request)
    try:
        PlayerCharacterCreationActions(session).confirm(
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "already initialized" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    state = session.snapshot()
    return {
        "created": True,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "world_seed": state.world_state.get("initial_world_seed", {}),
        "player": session.read_player_view(),
    }


@app.post("/api/v1/campaign/initialize", tags=["campaign"])
def initialize_campaign(payload: CampaignCreationRequest, request: Request) -> dict:
    """Create the authenticated account's first player character exactly once.

    Dice are generated by the server. The authenticated account session
    persists each committed state transition to SQLite.
    """
    session = get_authenticated_game_session(request)
    background_ids = {item["background_id"] for item in available_starting_backgrounds()}
    if payload.background_id not in background_ids:
        raise HTTPException(status_code=422, detail="Unknown approved starting background")

    try:
        created_state = create_initial_campaign(
            background_id=payload.background_id,
            name=payload.name,
            age=payload.age,
            gender=payload.gender,
            talent_roll=secrets.randbelow(100) + 1,
            core_stat_rolls={
                stat: secrets.randbelow(100) + 1
                for stat in ("STR", "AGI", "STA", "DUR", "SENSE")
            },
            weapon_affinity_roll=secrets.randbelow(100) + 1,
            constitution_roll=secrets.randbelow(1000) + 1,
            yin_yang_roll=secrets.randbelow(100) + 1,
        )
        created_state = initialize_canonical_world(created_state)

        def transition(current_state):
            if current_state.player is not None:
                raise ValueError("campaign already initialized for this account")
            if current_state.character_creation_draft is not None:
                raise ValueError("character creation draft exists; confirm it before legacy initialization")
            if current_state.npcs or current_state.items or current_state.events:
                raise ValueError("account session is not empty")
            return created_state

        session.apply(transition, expected_world_tick=0)
    except ValueError as exc:
        message = str(exc)
        status_code = 409 if "already initialized" in message or "not empty" in message or "draft exists" in message else 422
        raise HTTPException(status_code=status_code, detail=message) from exc

    seeded_state = session.snapshot()
    return {
        "created": True,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "world_seed": seeded_state.world_state.get("initial_world_seed", {}),
        "player": session.read_player_view(),
    }


@app.get("/api/v1/player/view", tags=["player"])
def authenticated_player_view(request: Request) -> dict:
    """Expose only the authenticated account's player projection."""
    session = get_authenticated_game_session(request)
    try:
        return session.read_player_view()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Player character has not been created") from exc


@app.get("/api/v1/player/saves", tags=["player"])
def authenticated_player_saves(request: Request) -> dict:
    """List only the authenticated account's save metadata."""
    account_id = get_authenticated_account_id(request)
    configured = _account_sessions.verified_restore_configured
    return {
        "saves": _account_sessions.list_save_summaries(account_id),
        "activation_available": configured,
        "activation_status": "검증 규칙 연결" if configured else "검증 규칙 미설정",
        "activation_blocker": None if configured else "WUXIA_RULES_HASH가 설정되어야 검증 저장본을 활성화할 수 있습니다.",
    }


@app.post("/api/v1/player/saves/{save_id}/restore", tags=["player"])
def restore_authenticated_player_save(
    save_id: str,
    payload: SaveRestoreRequest,
    request: Request,
) -> dict:
    """Activate one exact externally verified save for the authenticated account."""
    account_id = get_authenticated_account_id(request)
    try:
        session = _account_sessions.activate_configured_verified_save(
            account_id,
            save_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Save not found for this account") from exc
    except UnverifiedSaveOnRestart as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "restored": True,
        "save_id": save_id,
        "world_tick_shijin": session.snapshot().world_tick_shijin,
    }


@app.post("/api/v1/player/saves/{save_id}/rollback", tags=["player"])
def rollback_authenticated_player_save(
    save_id: str,
    payload: SaveRestoreRequest,
    request: Request,
) -> dict:
    """Roll the account session back to an exact verified save and append a rollback ledger."""
    account_id = get_authenticated_account_id(request)
    try:
        session = _account_sessions.rollback_to_configured_verified_save(
            account_id,
            save_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Save not found for this account") from exc
    except UnverifiedSaveOnRestart as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "rolled_back": True,
        "target_save_id": save_id,
        "world_tick_shijin": session.snapshot().world_tick_shijin,
        "rollback_ledger_appended": True,
    }


@app.post("/api/v1/player/actions/advance-time", tags=["player-actions"])
def advance_player_time(payload: AdvanceTimeRequest, request: Request) -> dict:
    """Advance canonical world time and run existing NPC/world schedules."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        session.advance_time(
            payload.elapsed_shijin,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "advanced": True,
        "elapsed_shijin": payload.elapsed_shijin,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/recover", tags=["player-actions"])
def recover_player(payload: PlayerRecoveryRequest, request: Request) -> dict:
    """Advance canonical time and apply the player's chosen recovery activity atomically."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        PlayerProgressionActions(session).recover(
            payload.activity,
            payload.elapsed_shijin,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "recovered": True,
        "activity": payload.activity,
        "elapsed_shijin": payload.elapsed_shijin,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/accept-quest", tags=["player-actions"])
def accept_player_quest(payload: AcceptQuestRequest, request: Request) -> dict:
    """Accept an existing quest as the authenticated player, using server session identity."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        PlayerQuestActions(session).accept(
            payload.quest_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "accepted": True,
        "quest_id": payload.quest_id,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/abandon-quest", tags=["player-actions"])
def abandon_player_quest(payload: AcceptQuestRequest, request: Request) -> dict:
    """Record the authenticated player's voluntary quest abandonment."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        PlayerQuestActions(session).update_participation(
            payload.quest_id,
            "포기",
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "abandoned": True,
        "quest_id": payload.quest_id,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/complete-quest", tags=["player-actions"])
def complete_player_quest(payload: AcceptQuestRequest, request: Request) -> dict:
    """Complete the authenticated player's quest participation from actor-scoped evidence."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        state = PlayerQuestActions(session).complete_from_evidence(
            payload.quest_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    quest = next(item for item in state.quests if item.quest_id == payload.quest_id)
    participant = next(
        item for item in state.quest_participations
        if item.quest_id == payload.quest_id and item.character_id == state.player.character_id
    )
    return {
        "completed": True,
        "participant_status": participant.status,
        "quest_status": quest.status,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/claim-quest-item-reward", tags=["player-actions"])
def claim_player_quest_item_reward(payload: ClaimQuestItemRewardRequest, request: Request) -> dict:
    """Claim the server-defined item pool for a completed quest as the authenticated player."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        state = PlayerQuestActions(session).claim_canonical_item_reward(
            payload.quest_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    player_id = state.player.character_id
    quest = next(item for item in state.quests if item.quest_id == payload.quest_id)
    reward_ids = set(quest.rewards.get("item_reward_definition_ids", [])) if isinstance(quest.rewards, dict) else set()
    claims = [
        item.model_dump()
        for item in state.quest_item_reward_claims
        if item.quest_id == payload.quest_id
        and item.character_id == player_id
        and item.reward_definition_id in reward_ids
    ]
    claimed_item_ids = {item["item_id"] for item in claims if item["item_id"] is not None}
    items = [
        item.model_dump()
        for item in state.items
        if item.item_id in claimed_item_ids
    ]
    # Keep the singular fields for clients that still consume the original one-pool response.
    claim = claims[0] if len(claims) == 1 else None
    item = items[0] if len(items) == 1 else None
    return {
        "claimed": True,
        "quest_id": payload.quest_id,
        "claims": claims,
        "items": items,
        "claim": claim,
        "item": item,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/share-information", tags=["player-actions"])
def share_player_information(payload: ShareInformationRequest, request: Request) -> dict:
    """Share an already-known fact accurately; recipient belief remains unresolved."""
    session = get_authenticated_game_session(request)
    state = session.snapshot()
    if state.player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    transmission_token = str(uuid4())
    transmission_id = f"player-transmission:{transmission_token}"
    event_id = f"player-transmission-event:{transmission_token}"
    try:
        PlayerInformationActions(session).transmit(
            payload.recipient_id,
            transmission_id=transmission_id,
            source_information_id=payload.source_information_id,
            mode="정확전달",
            event_id=event_id,
            occurred_at=format_world_datetime(state.world_tick_shijin),
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "transmitted": True,
        "transmission_id": transmission_id,
        "mode": "정확전달",
        "recipient_belief": "보류",
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/transfer-item", tags=["player-actions"])
def transfer_player_item(payload: TransferItemRequest, request: Request) -> dict:
    """Give a complete item stack only when the player owns, holds, and co-locates it."""
    session = get_authenticated_game_session(request)
    state = session.snapshot()
    if state.player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    player_id = state.player.character_id
    if payload.recipient_id == player_id:
        raise HTTPException(status_code=422, detail="Cannot give an item to the player themself")
    item = next((entry for entry in state.items if entry.item_id == payload.item_id), None)
    recipient = next(
        (entry for entry in state.npcs if entry.character_id == payload.recipient_id),
        None,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    if recipient is None:
        raise HTTPException(status_code=404, detail="Recipient NPC not found")
    if item.owner_id != player_id or item.holder_id != player_id:
        raise HTTPException(status_code=422, detail="Player must both own and hold the item to give it")
    def location_id(value):
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            location = value.get("location_id")
            return location if isinstance(location, str) else None
        return None
    player_location = location_id(state.player.location)
    recipient_location = location_id(recipient.location)
    item_location = location_id(item.current_location)
    if (
        player_location is None
        or recipient_location is None
        or item_location is None
        or player_location != recipient_location
        or player_location != item_location
    ):
        raise HTTPException(status_code=422, detail="Player, recipient, and item must be at the same known location")
    token = str(uuid4())
    event = EventRecord(
        event_id=f"player-item-gift-event:{token}",
        occurred_at=format_world_datetime(state.world_tick_shijin),
        location=item.current_location,
        cause="플레이어의 자발적 물품 증여",
        related_entities=[player_id, payload.recipient_id, payload.item_id],
        event_type="물품 소유·보유 상태 변경",
        result="증여로 소유권 및 보유권 이전",
    )
    try:
        updated = PlayerInventoryActions(session).transfer(
            payload.item_id,
            event=event,
            transfer_kind="증여",
            new_owner_id=payload.recipient_id,
            new_holder_id=payload.recipient_id,
            new_location=item.current_location,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    transferred_item = next(entry for entry in updated.items if entry.item_id == payload.item_id)
    return {
        "transferred": True,
        "item_id": payload.item_id,
        "recipient_id": payload.recipient_id,
        "transfer_kind": "증여",
        "item": transferred_item.model_dump(),
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/gift-currency", tags=["player-actions"])
def gift_player_currency(payload: GiftCurrencyRequest, request: Request) -> dict:
    """Transfer the player's own funds as a gift; the ledger and event are server-authored."""
    session = get_authenticated_game_session(request)
    state = session.snapshot()
    if state.player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    transaction_token = str(uuid4())
    transaction_id = f"player-gift:{transaction_token}"
    event = EventRecord(
        event_id=f"player-gift-event:{transaction_token}",
        occurred_at=format_world_datetime(state.world_tick_shijin),
        location=state.player.location,
        cause="플레이어의 자발적 증여",
        related_entities=[state.player.character_id, payload.recipient_id],
        event_type="화폐 이동",
        result=f"{payload.amount_wen}문 지급",
    )
    try:
        PlayerCurrencyActions(session).transfer(
            payload.recipient_id,
            transaction_id=transaction_id,
            amount_wen=payload.amount_wen,
            transaction_type="증여",
            event=event,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "transferred": True,
        "transaction_id": transaction_id,
        "amount_wen": payload.amount_wen,
        "transaction_type": "증여",
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/create-family", tags=["player-actions"])
def create_player_family(payload: CreateFamilyRequest, request: Request) -> dict:
    """Create a family with the authenticated player as founder and initial head."""
    session = get_authenticated_game_session(request)
    state = session.snapshot()
    if state.player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    family_token = str(uuid4())
    family_id = f"player-family:{family_token}"
    event = EventRecord(
        event_id=f"player-family-event:{family_token}",
        occurred_at=format_world_datetime(state.world_tick_shijin),
        location=state.player.location,
        cause="플레이어의 가문 창설",
        related_entities=[state.player.character_id],
        event_type="가문 창설",
        result=f"{payload.name} 가문 창설",
    )
    try:
        PlayerFamilyActions(session).create_family(
            family_id=family_id,
            name=payload.name,
            event=event,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "created": True,
        "family_id": family_id,
        "name": payload.name,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/injuries/record-treatment-condition", tags=["player-injuries"])
def record_player_injury_treatment_condition(
    payload: RecordMedicalTreatmentConditionRequest, request: Request,
) -> dict:
    """Record a declared treatment prerequisite through a co-located medical NPC."""
    session = get_authenticated_game_session(request)
    try:
        PlayerInjuryActions(session).record_medical_treatment_condition(
            payload.injury_id,
            payload.condition,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "recorded": True,
        "injury_id": payload.injury_id,
        "condition": payload.condition,
        "player": session.read_player_view(),
        "persistence": "sqlite_autosave_unverified_restore_gated",
    }


@app.post("/api/v1/player/actions/injuries/use-treatment-item", tags=["player-injuries"])
def use_player_injury_treatment_item(
    payload: UseInjuryTreatmentItemRequest, request: Request,
) -> dict:
    """Consume a verified treatment item and record its linked medical action atomically."""
    session = get_authenticated_game_session(request)
    try:
        PlayerInjuryActions(session).use_treatment_item(
            payload.injury_id,
            payload.condition,
            payload.item_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "item_consumed": True,
        "injury_id": payload.injury_id,
        "condition": payload.condition,
        "item_id": payload.item_id,
        "player": session.read_player_view(),
        "persistence": "sqlite_autosave_unverified_restore_gated",
    }


@app.post("/api/v1/player/actions/injuries/begin-treatment", tags=["player-injuries"])
def begin_player_injury_treatment(
    payload: BeginInjuryTreatmentRequest, request: Request,
) -> dict:
    """Begin injury treatment only after all server-verifiable prerequisites exist."""
    session = get_authenticated_game_session(request)
    try:
        PlayerInjuryActions(session).begin_treatment(
            payload.injury_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "treatment_started": True,
        "injury_id": payload.injury_id,
        "player": session.read_player_view(),
        "persistence": "sqlite_autosave_unverified_restore_gated",
    }


@app.post("/api/v1/player/actions/injuries/complete-treatment", tags=["player-injuries"])
def complete_player_injury_treatment(
    payload: CompleteInjuryTreatmentRequest, request: Request,
) -> dict:
    """Complete treatment only after its minimum duration and local physician recheck."""
    session = get_authenticated_game_session(request)
    try:
        PlayerInjuryActions(session).complete_treatment(
            payload.injury_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "treatment_completed": True,
        "injury_id": payload.injury_id,
        "player": session.read_player_view(),
        "persistence": "sqlite_autosave_unverified_restore_gated",
    }


@app.post("/api/v1/player/actions/combat/start", tags=["player-combat"])
def start_player_combat(payload: CombatStartRequest, request: Request) -> dict:
    """Start a server-ordered encounter against one or more co-located NPCs."""
    session = get_authenticated_game_session(request)
    state = session.snapshot()
    if state.player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    opponent_ids = [payload.target_id, *payload.opponent_ids]
    targets = {npc.character_id: npc for npc in state.npcs if npc.character_id in set(opponent_ids)}
    if set(targets) != set(opponent_ids):
        raise HTTPException(status_code=422, detail="One or more opponent NPCs were not found")
    location = state.player.location
    location_id = location if isinstance(location, str) else (
        location.get("location_id") if isinstance(location, dict) else None
    )
    if not isinstance(location_id, str) or not location_id:
        raise HTTPException(status_code=409, detail="Player location is not resolved")
    try:
        PlayerCombatActions(session).start_encounter(
            encounter_id=f"player-combat:{uuid4()}",
            participant_ids=[state.player.character_id, *opponent_ids],
            location_id=location_id,
            occurred_at=format_world_datetime(state.world_tick_shijin),
            quest_id=payload.quest_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "already" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"started": True, "participant_count": len(opponent_ids) + 1, "persistence": "sqlite_autosave_unverified_restore_gated", "player": session.read_player_view()}


@app.post("/api/v1/player/actions/combat/attack", tags=["player-combat"])
def player_combat_attack(payload: CombatActionRequest, request: Request) -> dict:
    session = get_authenticated_game_session(request)
    if not payload.target_id or not payload.martial_art_id or not payload.technique_id:
        raise HTTPException(status_code=422, detail="target_id, martial_art_id, and technique_id are required")
    try:
        PlayerCombatActions(session).attack(
            encounter_id=payload.encounter_id, target_id=payload.target_id,
            martial_art_id=payload.martial_art_id, technique_id=payload.technique_id,
            quest_id=payload.quest_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "turn" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"resolved": True, "persistence": "sqlite_autosave_unverified_restore_gated", "player": session.read_player_view()}


@app.post("/api/v1/player/actions/combat/activate-defense", tags=["player-combat"])
def player_combat_activate_defense(payload: CombatActionRequest, request: Request) -> dict:
    session = get_authenticated_game_session(request)
    if not payload.martial_art_id or not payload.technique_id:
        raise HTTPException(status_code=422, detail="martial_art_id and technique_id are required")
    try:
        PlayerCombatActions(session).activate_defense(
            encounter_id=payload.encounter_id, martial_art_id=payload.martial_art_id,
            technique_id=payload.technique_id, expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "turn" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"activated": True, "persistence": "sqlite_autosave_unverified_restore_gated", "player": session.read_player_view()}


@app.post("/api/v1/player/actions/combat/activate-passive-defense", tags=["player-combat"])
def player_combat_activate_passive_defense(payload: CombatActionRequest, request: Request) -> dict:
    session = get_authenticated_game_session(request)
    if not payload.martial_art_id or not payload.technique_id:
        raise HTTPException(status_code=422, detail="martial_art_id and technique_id are required")
    try:
        PlayerCombatActions(session).activate_passive_defense(
            encounter_id=payload.encounter_id,
            martial_art_id=payload.martial_art_id,
            technique_id=payload.technique_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "turn" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"activated": True, "persistence": "sqlite_autosave_unverified_restore_gated", "player": session.read_player_view()}


@app.post("/api/v1/player/actions/combat/npc-turn", tags=["player-combat"])
def player_combat_npc_turn(payload: CombatActionRequest, request: Request) -> dict:
    session = get_authenticated_game_session(request)
    try:
        PlayerCombatActions(session).take_npc_turn(
            encounter_id=payload.encounter_id, expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "turn" in str(exc) or "awaiting" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"advanced": True, "persistence": "sqlite_autosave_unverified_restore_gated", "player": session.read_player_view()}


@app.post("/api/v1/player/actions/combat/respond", tags=["player-combat"])
def player_combat_respond(payload: CombatResponseRequest, request: Request) -> dict:
    session = get_authenticated_game_session(request)
    try:
        PlayerCombatActions(session).respond_to_npc_attack(
            encounter_id=payload.encounter_id, response=payload.response,
            martial_art_id=payload.martial_art_id, technique_id=payload.technique_id,
            counter_martial_art_id=payload.counter_martial_art_id,
            counter_technique_id=payload.counter_technique_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "awaiting" in str(exc) or "pending" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"resolved": True, "persistence": "sqlite_autosave_unverified_restore_gated", "player": session.read_player_view()}


@app.post("/api/v1/player/actions/combat/recover-status", tags=["player-combat"])
def player_combat_recover_status(payload: CombatStatusRecoveryRequest, request: Request) -> dict:
    session = get_authenticated_game_session(request)
    try:
        PlayerCombatActions(session).recover_status_condition(
            encounter_id=payload.encounter_id,
            condition_id=payload.condition_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "turn" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"resolved": True, "persistence": "sqlite_autosave_unverified_restore_gated", "player": session.read_player_view()}


@app.post("/api/v1/player/actions/opportunities/acquire", tags=["player-actions"])
def acquire_player_opportunity(payload: AcquireOpportunityRequest, request: Request) -> dict:
    """Acquire a personally discovered opportunity and its canonical rewards."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        PlayerOpportunityActions(session).acquire(
            payload.opportunity_id,
            quest_id=payload.quest_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "acquired": True,
        "opportunity_id": payload.opportunity_id,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/opportunities/discover", tags=["player-actions"])
def discover_player_opportunity(payload: DiscoverOpportunityRequest, request: Request) -> dict:
    """Record an on-site discovery for the authenticated player only."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        PlayerOpportunityActions(session).discover(
            payload.opportunity_id,
            quest_id=payload.quest_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "discovered": True,
        "opportunity_id": payload.opportunity_id,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.post("/api/v1/player/actions/travel/start", tags=["player-actions"])
def start_player_travel(payload: PlayerTravelRequest, request: Request) -> dict:
    """Start the server-selected canonical route for the authenticated player."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        PlayerTravelActions(session).start_travel(
            payload.destination_location_id,
            quest_id=payload.quest_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "already traveling" in str(exc) or "active combat" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"travel_started": True, "persistence": "sqlite_autosave_unverified_restore_gated", "player": session.read_player_view()}


@app.post("/api/v1/player/actions/travel/stop", tags=["player-actions"])
def stop_player_travel(payload: PlayerTravelStopRequest, request: Request) -> dict:
    """Stop the authenticated player's active trip at its current canonical position."""
    session = get_authenticated_game_session(request)
    if session.snapshot().player is None:
        raise HTTPException(status_code=409, detail="Player character has not been created")
    try:
        PlayerTravelActions(session).stop_travel(expected_world_tick=payload.expected_world_tick)
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"travel_stopped": True, "persistence": "sqlite_autosave_unverified_restore_gated", "player": session.read_player_view()}


@app.post("/api/v1/player/actions/train", tags=["player-actions"])
def train_player(payload: TrainingRequest, request: Request) -> dict:
    """Train for canonical world time; the server alone calculates and awards XP."""
    session = get_authenticated_game_session(request)
    try:
        PlayerTrainingActions(session).train(
            payload.training_type,
            payload.target_id,
            elapsed_shijin=payload.elapsed_shijin,
            technique_id=payload.technique_id,
            expected_world_tick=payload.expected_world_tick,
        )
    except ValueError as exc:
        status_code = 409 if "world clock changed" in str(exc) or "active combat" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "trained": True,
        "elapsed_shijin": payload.elapsed_shijin,
        "training_type": payload.training_type,
        "target_id": payload.target_id,
        "persistence": "sqlite_autosave_unverified_restore_gated",
        "player": session.read_player_view(),
    }


@app.get("/api/v1/runtime/readiness", tags=["runtime"])
def runtime_readiness() -> dict:
    """Report real integration boundaries; never imply that scaffold is playable."""
    blocker_messages = {
        "campaign_initialization_from_confirmed_character": "정본 NPC 10명·세력 21개와 승인된 초기 의뢰 8개·기연 16개·38방향 이동 경로를 배치합니다. 플레이어 경로 이동·기연 현장 발견·정본 보상 획득, NPC의 근거 기반 이동·기연 목표와 퀘스트 개인 완료 판정은 연결됐습니다. 추가 기연 조사·감정 및 현재 실행 가능한 NPC 행동 종류로 직접 수행할 수 없는 구조화 퀘스트 목표 유형의 자동 배정은 남아 있습니다.",
        "gameplay_action_api_and_ui_integration": "전투 1대1·1대2·1대3 이상 흐름, 핵심 적 개별/일반 적 집단 행동, 아군/적군 NPC 상호 공격 및 NPC 대상 자동 회피·부상 판정, 전투별 상세·요약 기록, 수련, 경로 이동, 기연 현장 발견, 플레이어 증거 기반 퀘스트 완료, NPC 구조화 기연/이동 목표 자동 귀속·개인 완료 판정, 실제 전투 원장 기반 퀘스트 기여도 자동 산정, 정본 공동 물품 보상 수령, 정확한 정보 전달, 화폐 증여, 플레이어 가문 창설은 연결됐습니다. 부상·상태 이상의 잔여 치료·상호작용(치료 도구/약재·실제 회복 효과 및 특수 상태 효과), 무공별 특수 전술 효과, 추가 인벤토리 사용과 상호작용을 연결해야 합니다.",
        "free_deployment_persistent_storage": "무료 배포 대상과 영속 디스크 제공 여부가 아직 확정되지 않았습니다. 임시 파일 시스템이나 다중 worker에서는 계정별 SQLite/메모리 세션 연속성을 보장하지 않습니다.",
    }
    if os.getenv("WUXIA_SAVE_VALIDATOR_SCHEDULER_ENABLED", "").strip().lower() not in {"1", "true", "yes"}:
        blocker_messages["save_validator_sidecar_execution_schedule"] = (
            "별도 프로세스 검증기 CLI는 준비되어 있으나 현재 런타임에 자동 주기 실행 감독자가 연결되지 않았습니다. "
            "검증 전 저장본은 재시작 후 활성화하지 않습니다."
        )
    if not _account_sessions.verified_restore_configured:
        blocker_messages["verified_save_validator_configuration"] = (
            "검증 저장본 자동 활성화·롤백을 사용하려면 운영 환경에 WUXIA_VALIDATOR_VERSION을 설정해야 합니다. 규칙 해시는 보존된 정본 문서에서 자동 계산합니다."
        )
    pending_validation_count = _account_sessions.pending_validation_count()
    if pending_validation_count:
        blocker_messages["unverified_save_restart_gate"] = (
            f"최신 SQLite 저장본 {pending_validation_count}개 계정이 sidecar 검증을 기다리고 있습니다. "
            "검증 통과 전에는 재시작 후 해당 저장본을 활성화하지 않습니다."
        )
    blockers = list(blocker_messages)
    return {
        "api": "ready",
        "gameplay_session": "not_ready",
        "playable_beta": False,
        "blockers": blockers,
        "blocker_messages": blocker_messages,
    }

@app.post("/api/v1/economy/market-quote", tags=["economy"])
def market_quote(payload: MarketQuoteRequest) -> dict:
    """Return a reference-only quote; never create or settle a trade."""
    quote = calculate_market_price_wen(
        base_price_wen=payload.base_price_wen,
        supply_index=payload.supply_index,
        demand_index=payload.demand_index,
        regional_price_index_percent=payload.regional_price_index_percent,
    )
    return {
        "quote_wen": quote,
        "base_price_wen": payload.base_price_wen,
        "supply_index": payload.supply_index,
        "demand_index": payload.demand_index,
        "regional_price_index_percent": payload.regional_price_index_percent,
        "reference_only": True,
    }


@app.post("/api/v1/economy/barter-compare", tags=["economy"])
def barter_compare(payload: BarterCompareRequest) -> dict:
    """Compare caller-supplied values without accepting or settling an exchange."""
    delta = calculate_barter_value_delta_wen(
        offered_values_wen=payload.offered_values_wen,
        requested_values_wen=payload.requested_values_wen,
    )
    return {
        "offered_total_wen": sum(payload.offered_values_wen),
        "requested_total_wen": sum(payload.requested_values_wen),
        "offered_minus_requested_wen": delta,
        "reference_only": True,
    }


@app.post("/api/v1/character/roll-preview", tags=["character"])
def preview_character_rolls(payload: CharacterRollPreviewRequest) -> dict:
    """Resolve only canonical D100 fields already supported by the rule engine."""
    talent = classify_talent_roll(payload.talent_roll)
    try:
        core_stats = resolve_initial_core_stats(payload.core_stat_rolls)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    weapon_affinity = None
    if payload.weapon_affinity_roll is not None:
        grade = classify_weapon_affinity_roll(payload.weapon_affinity_roll)
        modifier = weapon_affinity_numeric_modifier(grade)
        weapon_affinity = {
            "weapon_type": payload.weapon_type,
            "roll": payload.weapon_affinity_roll,
            "grade": grade.value,
            "modifier": {
                "hit_bonus_percentage_points": modifier.hit_bonus_percentage_points,
                "damage_bonus_percent": str(modifier.damage_bonus_percent),
            },
        }
    unresolved = ["constitution", "yin_yang", "weapon_affinity", "origin_and_starting_location"]
    if weapon_affinity is not None:
        unresolved.remove("weapon_affinity")
    if payload.constitution_roll is not None:
        unresolved.remove("constitution")
    if payload.yin_yang_roll is not None:
        unresolved.remove("yin_yang")
    if payload.background_id is not None:
        unresolved.remove("origin_and_starting_location")
    initial_realm = "삼류"
    initial_substage = "초입"
    initial_meridian_capacity = 10
    initial_dantian_capacity = 10
    initial_max_hp = calculate_max_hp(
        sta=core_stats["STA"], realm_bonus=0, constitution_bonus=0, permanent_bonus=0,
    )
    initial_max_mp = calculate_max_mp(
        meridian_capacity=initial_meridian_capacity,
        dantian_capacity=initial_dantian_capacity,
        realm=initial_realm,
        substage=initial_substage,
    )
    selected_background = STARTING_BACKGROUNDS.get(payload.background_id) if payload.background_id else None
    creation_field_status = {
        "talent": {
            "status": "resolved",
            "detail": "정본의 D100 구간표로 재능 등급을 판정했습니다.",
        },
        "core_stats": {
            "status": "resolved",
            "detail": "STR·AGI·STA·DUR·SENSE 독립 D100 결과를 초기 능력치로 반영했습니다.",
        },
        "weapon_affinity": {
            "status": "resolved" if weapon_affinity is not None else "unresolved",
            "detail": (
                "선택한 무기 종류에 대한 정본 적성표와 보정값을 적용했습니다."
                if weapon_affinity is not None
                else "무기 종류와 적성 D100 판정이 필요합니다."
            ),
        },
        "constitution": {
            "status": "resolved" if payload.constitution_roll is not None else "unresolved",
            "detail": (
                "승인된 D1000 구간으로 희귀도·세부 체질·음양 속성을 판정하고 기존 무공 피해 상성 계산에 연결했습니다."
                if payload.constitution_roll is not None
                else "체질 D1000 판정이 필요합니다."
            ),
        },
        "yin_yang": {
            "status": "resolved" if payload.yin_yang_roll is not None else "unresolved",
            "detail": (
                "D100 성향과 무공 음양 속성에 따른 피해 상응/상극 배율을 적용합니다. MP 비용·회복과 숙련 획득에는 영향을 주지 않습니다."
                if payload.yin_yang_roll is not None
                else "음양 성향 D100 판정이 필요합니다."
            ),
        },
        "realm_and_substage": {
            "status": "resolved",
            "detail": "모든 신규 캐릭터는 삼류 초입에서 시작합니다.",
        },
        "hp_and_mp": {
            "status": "resolved",
            "detail": "HP=100+STA×2, MP=50+경맥 용량×2+단전 용량×2+경지/단계 보정. 초기 보정은 0입니다.",
        },
        "meridians_and_dantian": {
            "status": "resolved",
            "detail": "초기 경맥 용량과 단전 용량은 각각 10이며 상태는 정상입니다.",
        },
        "origin_and_starting_location": {
            "status": "resolved" if selected_background is not None else "unresolved",
            "detail": (
                f"{selected_background.label} 배경의 출신·직업·세력·시작 위치를 적용합니다."
                if selected_background is not None
                else "시작 배경을 선택하면 출신·직업·세력·시작 위치가 결정됩니다."
            ),
        },
    }
    return {
        "committed": False,
        "preview_only": True,
        "talent": {
            "roll": payload.talent_roll,
            "grade": talent.value,
            "simultaneous_meditation_method_limit":
                simultaneous_meditation_method_limit(talent),
        },
        "core_stats": {
            stat: {"roll": roll, "value": core_stats[stat]}
            for stat, roll in payload.core_stat_rolls.items()
        },
        "background": (
            {
                "background_id": selected_background.background_id,
                "label": selected_background.label,
                "origin": selected_background.region,
                "starting_location": selected_background.location,
                "occupation": selected_background.occupation,
                "faction": selected_background.faction,
            }
            if selected_background is not None else None
        ),
        "weapon_affinity": weapon_affinity,
        "constitution_rarity": (
            {
                "roll": payload.constitution_roll,
                "rarity": classify_constitution_rarity_roll(payload.constitution_roll).value,
                "subtype": classify_constitution_subtype_roll(payload.constitution_roll),
                "attribute": constitution_attribute_for_subtype(
                    classify_constitution_subtype_roll(payload.constitution_roll)
                ),
                "mechanical_effect": "기존 무공 음양 속성 상성 계산에 적용",
            }
            if payload.constitution_roll is not None else None
        ),
        "yin_yang_tendency": (
            {
                "roll": payload.yin_yang_roll,
                "type": classify_yin_yang_roll(payload.yin_yang_roll).value,
                "rarity": YIN_YANG_RARITY[
                    classify_yin_yang_roll(payload.yin_yang_roll)
                ],
                "mechanical_effect": "무공 음양 속성 상응/상극에 따른 피해 배율",
            }
            if payload.yin_yang_roll is not None else None
        ),
        "unclassified_rolls": {
            key: value for key, value in {
            }.items() if value is not None
        },
        "hp_preview": {
            "sta_component": core_stats["STA"] * 2,
            "final_max_hp": initial_max_hp,
            "final_max_mp": initial_max_mp,
            "initial_realm": initial_realm,
            "initial_substage": initial_substage,
            "meridian_capacity": initial_meridian_capacity,
            "dantian_capacity": initial_dantian_capacity,
            "unresolved_components": [],
            "hp_formula": "100 + (STA * 2) + realm_bonus + constitution_bonus + permanent_bonus",
            "mp_formula": "50 + (경맥 용량 * 2) + (단전 용량 * 2) + 경지 보정 + 단계 보정",
            "preview_only": True,
        },
        "unresolved_creation_fields": unresolved,
        "creation_field_status": creation_field_status,
    }


@app.post("/api/v1/character/roll-preview/random", tags=["character"])
def preview_random_character_rolls(payload: RandomCharacterRollPreviewRequest) -> dict:
    """Roll supported raw dimensions securely; this is still preview-only."""
    generated = CharacterRollPreviewRequest(
        talent_roll=secrets.randbelow(100) + 1,
        core_stat_rolls={
            stat: secrets.randbelow(100) + 1
            for stat in ("STR", "AGI", "STA", "DUR", "SENSE")
        },
        weapon_type=payload.weapon_type,
        weapon_affinity_roll=secrets.randbelow(100) + 1,
        constitution_roll=secrets.randbelow(1000) + 1,
        yin_yang_roll=secrets.randbelow(100) + 1,
        background_id=payload.background_id,
    )
    result = preview_character_rolls(generated)
    result["roll_source"] = "server_secure_random"
    result["committed"] = False
    result["preview_only"] = True
    return result


@app.get("/api/v1/auth/kakao/login", tags=["auth"])
def kakao_login():
    """Start Kakao OAuth; the signed state cookie protects the callback from CSRF."""
    try:
        config = load_config()
    except KakaoAuthError as exc:
        raise HTTPException(status_code=503, detail="Kakao login is not configured") from exc
    state = create_oauth_state(config)
    response = RedirectResponse(build_authorization_url(config, state), status_code=302)
    response.set_cookie(
        OAUTH_STATE_COOKIE_NAME,
        state,
        max_age=OAUTH_STATE_MAX_AGE_SECONDS,
        httponly=True,
        secure=config.cookie_secure,
        samesite="lax",
        path="/api/v1/auth/kakao",
    )
    return response


@app.get("/api/v1/auth/kakao/callback", tags=["auth"])
def kakao_callback(request: Request):
    """Exchange the one-time authorization code and establish a local account session."""
    try:
        config = load_config()
    except KakaoAuthError as exc:
        raise HTTPException(status_code=503, detail="Kakao login is not configured") from exc
    state = request.query_params.get("state")
    cookie_state = request.cookies.get(OAUTH_STATE_COOKIE_NAME)
    if not verify_oauth_state(state, cookie_state, config):
        raise HTTPException(status_code=400, detail="Invalid or expired Kakao login state")
    if request.query_params.get("error"):
        raise HTTPException(status_code=401, detail="Kakao login was not completed")
    code = request.query_params.get("code")
    if not code:
        raise HTTPException(status_code=400, detail="Kakao authorization code is missing")
    try:
        access_token = exchange_authorization_code(code, config)
        account_id = fetch_kakao_account_id(access_token)
    except KakaoAuthError as exc:
        raise HTTPException(status_code=502, detail="Kakao authentication could not be completed") from exc
    response = RedirectResponse("/ui", status_code=303)
    response.set_cookie(
        SESSION_COOKIE_NAME,
        issue_session_cookie(account_id, config),
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        secure=config.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.delete_cookie(OAUTH_STATE_COOKIE_NAME, path="/api/v1/auth/kakao")
    return response


@app.get("/api/v1/auth/me", tags=["auth"])
def authenticated_account(request: Request) -> dict:
    """Return the authenticated local account identity without exposing Kakao tokens."""
    try:
        config = load_config()
    except KakaoAuthError as exc:
        raise HTTPException(status_code=503, detail="Authentication is not configured") from exc
    account_id = read_session_cookie(request.cookies.get(SESSION_COOKIE_NAME), config)
    if account_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return {"authenticated": True, "account_id": account_id, "provider": "kakao"}


@app.post("/api/v1/auth/logout", tags=["auth"])
def logout():
    """Clear the local signed session cookie."""
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return response


@app.get("/", tags=["service"])
def read_root() -> dict[str, str]:
    return {
        "service": "mooheop-mimic-beta",
        "status": "api_ready",
        "game_status": "not_playable",
    }


@app.get("/health", tags=["service"])
def health_check() -> dict[str, str]:
    return {"status": "ok"}
