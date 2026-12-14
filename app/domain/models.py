"""Typed data contracts derived from the approved canonical specifications.

This module deliberately does not generate IDs, calculate game rules, define
missing state transitions, or connect persistence/authentication services.
Unknown canonical payload shapes remain opaque until separately specified.
"""

from decimal import Decimal, InvalidOperation, ROUND_CEILING
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from app.domain.calendar import format_world_datetime
from app.domain.life_models import DeathRecord, FamilyRecord
from app.domain.npc_models import (
    InformationRecord,
    InformationTransmissionRecord,
    InformationTransmissionPlanRecord,
    NpcMessageRecord,
    NpcGoalRecord,
    NpcScheduleRecord,
    NpcTravelRecord,
    PlayerTravelRecord,
    OpportunityRecord,
    ScheduleExecutionRecord,
    TravelRouteRecord,
    calculate_travel_progress,
)





def _validate_nonempty_id_list(value: list[str]) -> list[str]:
    if any(not item.strip() for item in value):
        raise ValueError("ID lists cannot contain blank values")
    return value


class CanonicalModel(BaseModel):
    """Base for explicitly named canonical fields; unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CharacterCreationDraftRecord(CanonicalModel):
    """Account-scoped, server-rolled character creation draft before campaign commit."""

    draft_id: str = Field(min_length=1)
    background_id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=80)
    age: StrictInt = Field(ge=0)
    gender: str = Field(min_length=1, max_length=40)
    created_at_shijin: StrictInt = Field(ge=0)
    rolls: dict[str, StrictInt]
    rerolled_fields: list[str] = Field(default_factory=list)

    @field_validator("rolls")
    @classmethod
    def validate_character_rolls(cls, value: dict[str, StrictInt]) -> dict[str, StrictInt]:
        dice = {
            "talent_roll": 100, "STR": 100, "AGI": 100, "STA": 100,
            "DUR": 100, "SENSE": 100, "weapon_affinity_roll": 100,
            **{f"weapon_affinity_roll__{weapon_type}": 100 for weapon_type in (
                "검", "도", "창", "극·월아", "봉", "쌍검", "비수·단도",
                "암기", "활·궁", "편·연병기", "부채·철선", "선장·석장",
            )},
            "constitution_roll": 1000, "yin_yang_roll": 100,
        }
        legacy_keys = {"talent_roll", "STR", "AGI", "STA", "DUR", "SENSE", "weapon_affinity_roll", "constitution_roll", "yin_yang_roll"}
        if set(value) not in (legacy_keys, set(dice)):
            raise ValueError("character draft must contain every canonical creation roll")
        expected_dice = {key: sides for key, sides in dice.items() if key in value}
        for field, sides in expected_dice.items():
            roll = value[field]
            if not 1 <= roll <= sides:
                raise ValueError(f"{field} must be from 1 to {sides}")
        return value

    @field_validator("rerolled_fields")
    @classmethod
    def validate_rerolled_fields(cls, value: list[str]) -> list[str]:
        allowed = {
            "talent_roll", "STR", "AGI", "STA", "DUR", "SENSE",
            "weapon_affinity_roll", "constitution_roll", "yin_yang_roll",
            *{f"weapon_affinity_roll__{weapon_type}" for weapon_type in (
                "검", "도", "창", "극·월아", "봉", "쌍검", "비수·단도",
                "암기", "활·궁", "편·연병기", "부채·철선", "선장·석장",
            )},
        }
        if len(value) > 2 or len(value) != len(set(value)) or any(item not in allowed for item in value):
            raise ValueError("character draft may reroll at most two distinct eligible fields")
        return value


class ItemRecord(CanonicalModel):
    """Item fields explicitly listed in DATA_SCHEMA_AND_SAVE.md."""

    item_id: str = Field(min_length=1)
    category: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quantity: StrictInt = Field(gt=0)
    weight: Decimal | str | None
    owner_id: str | None = Field(default=None, min_length=1)
    holder_id: str | None = Field(default=None, min_length=1)
    current_location: Any = None
    status: Any = None
    effect: Any = None
    source: Any = None
    acquisition_event_id: str | None = Field(default=None, min_length=1)
    information_confidence: str | None = None

    @field_validator("weight", mode="before")
    @classmethod
    def validate_weight(cls, value):
        if isinstance(value, bool):
            raise ValueError("weight cannot be boolean")
        if isinstance(value, str) and not value.strip():
            raise ValueError("weight cannot be blank")
        if isinstance(value, (int, float, Decimal, str)):
            try:
                numeric_weight = Decimal(str(value))
            except (InvalidOperation, TypeError, ValueError):
                if isinstance(value, str):
                    return value
                raise ValueError("numeric weight must be finite and non-negative")
            if not numeric_weight.is_finite() or numeric_weight < 0:
                raise ValueError("numeric weight must be finite and non-negative")
            return numeric_weight
        return value


class RewardDefinitionRecord(CanonicalModel):
    """A reusable item reward template referenced by a unique opportunity."""

    reward_definition_id: str = Field(min_length=1)
    category: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quantity: StrictInt = Field(gt=0)
    weight: Decimal | str | None = None
    status: Any = None
    effect: Any = None
    information_confidence: str | None = None


class TechniqueRecord(CanonicalModel):
    """A named martial-art technique; absent values remain explicitly unknown."""

    technique_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    weapon_type: str | None = Field(default=None, min_length=1, max_length=40)
    ap_cost: StrictInt | None = Field(default=None, ge=0)
    mp_cost: StrictInt | None = Field(default=None, ge=0)
    base_damage: StrictInt | None = Field(default=None, ge=0)
    hit_modifier: StrictInt | None = None
    mastery_stars: StrictInt | None = Field(default=None, ge=1, le=10)
    mastery_xp: StrictInt | None = Field(default=None, ge=0, lt=100)
    mastered: StrictBool = False
    effects: Any = None
    conditions: Any = None
    duration: Any = None
    notes: Any = None


class MartialArtRecord(CanonicalModel):
    """Martial art identity, progression, compatibility, and its known techniques."""

    martial_art_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    category: str | None = None
    meditation_max_mp_override: StrictInt | None = Field(default=None, gt=0)
    meditation_recovery_per_shijin: StrictInt | None = Field(default=None, ge=0)
    yin_yang_attribute: Literal["음", "양", "중성"] | None = None
    grade: Literal["기본", "일반", "고급", "절학", "비전", "신공", "전설"] | None = None
    martial_realm_stars: StrictInt | None = Field(default=None, ge=1, le=10)
    martial_realm_mastered: StrictBool = False
    overall_mastery_stars: StrictInt | None = Field(default=None, ge=1, le=10)
    overall_mastery_xp: StrictInt | None = Field(default=None, ge=0, lt=100)
    overall_mastered: StrictBool = False
    manual_completeness: Any = None
    learn_conditions: Any = None
    compatible_weapons: list[str] = Field(default_factory=list)
    compatible_constitutions: list[str] = Field(default_factory=list)
    compatible_yin_yang: list[str] = Field(default_factory=list)
    techniques: list[TechniqueRecord] = Field(default_factory=list)

    @field_validator("compatible_weapons", "compatible_constitutions", "compatible_yin_yang")
    @classmethod
    def validate_compatibility_ids(cls, value: list[str]) -> list[str]:
        return _validate_nonempty_id_list(value)

    @model_validator(mode="after")
    def validate_meditation_profile(self) -> "MartialArtRecord":
        if (
            self.meditation_max_mp_override is not None
            or self.meditation_recovery_per_shijin is not None
        ) and "심법" not in (self.category or ""):
            raise ValueError("meditation profile fields require a 심법 category")
        return self

    advantages: Any = None
    weaknesses: Any = None
    countermeasures: Any = None
    mastery_conditions: Any = None
    known_limits: Any = None
    information_confidence: Any = None


class WeaponAffinityRecord(CanonicalModel):
    """A character weapon aptitude grade for one weapon category."""

    weapon_type: str = Field(min_length=1)
    grade: Literal["둔함", "부족", "평균", "양호", "우수", "천부적", "절대 적성"]
    roll: StrictInt | None = Field(default=None, ge=1, le=100)

    @model_validator(mode="after")
    def validate_roll_grade_pair(self) -> "WeaponAffinityRecord":
        if self.roll is not None:
            expected = (
                "둔함" if self.roll <= 20 else
                "부족" if self.roll <= 40 else
                "평균" if self.roll <= 60 else
                "양호" if self.roll <= 75 else
                "우수" if self.roll <= 90 else
                "천부적" if self.roll <= 99 else
                "절대 적성"
            )
            if self.grade != expected:
                raise ValueError("weapon affinity grade does not match its D100 roll")
        return self


class InjuryRecord(CanonicalModel):
    """Structured injury evidence; treatment effects remain explicitly adjudicated."""

    injury_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    severity: Literal["경미", "중상", "중증", "위중", "영구"]
    body_part: str | None = Field(default=None, min_length=1)
    description: str | None = None
    effects: dict[str, Any] = Field(default_factory=dict)
    treatment_conditions: list[str] = Field(default_factory=list)
    satisfied_treatment_conditions: list[str] = Field(default_factory=list)
    status: Literal["진행중", "치료중", "회복", "영구"] = "진행중"
    incapacitated: StrictBool = False
    cause_event_id: str | None = Field(default=None, min_length=1)
    occurred_at_shijin: StrictInt | None = Field(default=None, ge=0)
    last_worsened_at_shijin: StrictInt | None = Field(default=None, ge=0)
    treatment_event_ids: list[str] = Field(default_factory=list)

    @field_validator("treatment_conditions", "satisfied_treatment_conditions", "treatment_event_ids")
    @classmethod
    def validate_injury_lists(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value) or len(value) != len(set(value)):
            raise ValueError("injury evidence lists must contain unique non-empty values")
        return value

    @model_validator(mode="after")
    def validate_satisfied_treatment_conditions(self) -> "InjuryRecord":
        if not set(self.satisfied_treatment_conditions).issubset(set(self.treatment_conditions)):
            raise ValueError("satisfied injury treatment conditions must be declared prerequisites")
        if (
            self.last_worsened_at_shijin is not None
            and self.occurred_at_shijin is not None
            and self.last_worsened_at_shijin < self.occurred_at_shijin
        ):
            raise ValueError("injury worsening time cannot precede injury occurrence")
        for key in ("hp_per_shijin", "mp_per_shijin"):
            value = self.effects.get(key)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value > 0
            ):
                raise ValueError(f"injury {key} must be a non-positive integer")
        complication = self.effects.get("complication")
        if complication is not None and (
            not isinstance(complication, str)
            or complication not in {"출혈", "내상", "장기 손상"}
        ):
            raise ValueError("injury complication must be 출혈, 내상, or 장기 손상")
        penalties = self.effects.get("stat_penalties", {})
        if not isinstance(penalties, dict):
            raise ValueError("injury stat penalties must be a mapping")
        for stat, amount in penalties.items():
            if stat not in {"STR", "AGI", "STA", "DUR", "SENSE"} or (
                isinstance(amount, bool) or not isinstance(amount, int) or amount < 0
            ):
                raise ValueError("injury stat penalties must use non-negative integer core-stat values")
        return self


class StatusConditionRecord(CanonicalModel):
    """Structured status condition; effects are explicit data, never inferred."""

    condition_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    severity: Literal["경미", "중상", "중증", "위중"] | None = None
    duration_unit: Literal["전투 라운드", "시진", "영구", "미정"] = "미정"
    remaining_duration: StrictInt | None = Field(default=None, ge=1)
    effects: dict[str, Any] = Field(default_factory=dict)
    treatment_conditions: list[str] = Field(default_factory=list)
    failed_recovery_attempts: StrictInt = Field(default=0, ge=0)
    source_event_id: str | None = Field(default=None, min_length=1)
    applied_at_shijin: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_duration(self) -> "StatusConditionRecord":
        if self.remaining_duration is not None and self.duration_unit not in ("전투 라운드", "시진"):
            raise ValueError("a numeric status duration requires a round or shijin unit")
        if self.duration_unit in ("전투 라운드", "시진") and self.remaining_duration is None:
            raise ValueError("timed status conditions require an explicit remaining duration")
        for key in ("hp_per_shijin", "mp_per_shijin"):
            value = self.effects.get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
                raise ValueError(f"{key} must be an explicit integer delta")
        penalties = self.effects.get("stat_penalties", {})
        if not isinstance(penalties, dict):
            raise ValueError("status stat penalties must be a mapping")
        for stat, amount in penalties.items():
            if stat not in {"STR", "AGI", "STA", "DUR", "SENSE"} or isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
                raise ValueError("status stat penalties must use non-negative integer core-stat values")
        ap_cost_increase = self.effects.get("ap_cost_increase", 0)
        if isinstance(ap_cost_increase, bool) or not isinstance(ap_cost_increase, int) or ap_cost_increase < 0:
            raise ValueError("status AP cost increase must be a non-negative integer")
        mp_cost_percent = self.effects.get("mp_cost_percent", 0)
        if isinstance(mp_cost_percent, bool) or not isinstance(mp_cost_percent, int) or not 0 <= mp_cost_percent <= 200:
            raise ValueError("status MP cost percent must be from 0 to 200")
        circulation_blocked = self.effects.get("qi_circulation_blocked", False)
        if not isinstance(circulation_blocked, bool):
            raise ValueError("qi_circulation_blocked must be boolean")
        if any(not item.strip() for item in self.treatment_conditions):
            raise ValueError("status treatment conditions cannot be blank")
        return self


class CharacterRecord(CanonicalModel):
    """Character/NPC fields listed in DATA_SCHEMA_AND_SAVE.md."""

    character_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    age: StrictInt | None = Field(default=None, ge=0)
    birth_tick: StrictInt | None = Field(default=None, ge=0)
    gender: str | None = None
    origin: Any = None
    occupation: Any = None
    faction: Any = None
    talent: Literal["범부", "수재", "천재", "절세천재", "무학의 기재"] | None = None
    constitution: Any = None
    yin_yang: Any = None
    weapon_affinity: WeaponAffinityRecord | None = None  # legacy/currently equipped default
    weapon_affinities: list[WeaponAffinityRecord] = Field(default_factory=list)
    realm: Literal["삼류", "이류", "일류", "절정", "초절정", "화경", "현경", "생사경"] | None = None
    realm_stage: Literal["초입", "완숙", "극의"] | None = None
    hp: StrictInt | None = Field(default=None, ge=0)
    max_hp: StrictInt | None = Field(default=None, gt=0)
    mp: StrictInt | None = Field(default=None, ge=0)
    max_mp: StrictInt | None = Field(default=None, gt=0)
    currency_wen: StrictInt = Field(default=0, ge=0)
    core_stats: dict[str, StrictInt] = Field(default_factory=dict)
    xp: dict[str, StrictInt] = Field(default_factory=dict)
    insights: dict[str, StrictInt] = Field(default_factory=dict)
    insight_xp: dict[str, StrictInt] = Field(default_factory=dict)
    meridians_dantian: dict[str, Any] = Field(default_factory=dict)
    martial_arts: list[MartialArtRecord] = Field(default_factory=list)
    injuries: list[Any] = Field(default_factory=list)
    status_conditions: list[Any] = Field(default_factory=list)
    personality: Any = None
    goals: list[Any] = Field(default_factory=list)
    relationships: list[Any] = Field(default_factory=list)
    known_information: list[Any] = Field(default_factory=list)
    secrets: list[Any] = Field(default_factory=list)
    location: Any = None
    schedule: Any = None
    life_status: Any = None

    @field_validator("core_stats")
    @classmethod
    def validate_core_stat_keys_and_values(cls, value: dict[str, int]) -> dict[str, int]:
        allowed = {"STR", "AGI", "STA", "DUR", "SENSE"}
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown core stat keys: {sorted(unknown)}")
        if value and set(value) != allowed:
            missing = sorted(allowed - set(value))
            raise ValueError(f"core stats must be complete; missing: {missing}")
        for key, stat_value in value.items():
            if isinstance(stat_value, bool) or not isinstance(stat_value, int) or stat_value < 1:
                raise ValueError(f"{key} must be a positive integer")
        return value

    @field_validator("xp")
    @classmethod
    def validate_xp_values(cls, value: dict[str, int]) -> dict[str, int]:
        allowed = {"STR", "AGI", "STA", "DUR", "SENSE"}
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown core-stat XP keys: {sorted(unknown)}")
        for key, xp_value in value.items():
            if isinstance(xp_value, bool) or not isinstance(xp_value, int) or not 0 <= xp_value < 100:
                raise ValueError(f"XP for {key} must be from 0 to 99 after carryover")
        return value

    @field_validator("insights")
    @classmethod
    def validate_insight_areas(cls, value: dict[str, int]) -> dict[str, int]:
        allowed = {
            "internal_cultivation",
            "sword",
            "saber",
            "spear",
            "fist_palm",
            "finger_claw",
            "lightness_footwork",
            "external_body",
            "combat_practice",
            "martial_principles",
        }
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown insight areas: {sorted(unknown)}")
        for area, progress in value.items():
            if isinstance(progress, bool) or not isinstance(progress, int) or not 1 <= progress <= 100:
                raise ValueError(f"insight progress for {area} must be from 1 to 100")
        return value

    @field_validator("insight_xp")
    @classmethod
    def validate_insight_xp(cls, value: dict[str, int]) -> dict[str, int]:
        allowed = {
            "internal_cultivation", "sword", "saber", "spear", "fist_palm",
            "finger_claw", "lightness_footwork", "external_body",
            "combat_practice", "martial_principles",
        }
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown insight XP areas: {sorted(unknown)}")
        for area, progress in value.items():
            if isinstance(progress, bool) or not isinstance(progress, int) or not 0 <= progress < 100:
                raise ValueError(f"insight XP for {area} must be from 0 to 99 after carryover")
        return value

    @field_validator("meridians_dantian")
    @classmethod
    def validate_meridians_dantian(cls, value: dict[str, Any]) -> dict[str, Any]:
        # Preserve additional canonical/legacy nested fields; validate only the
        # capacity fields owned by this progression subsystem.
        for key in ("meridian_capacity", "dantian_capacity"):
            if key in value and (
                isinstance(value[key], bool) or not isinstance(value[key], int) or value[key] < 1
            ):
                raise ValueError(f"{key} must be a positive integer")
        for key in ("meridian_capacity_xp", "dantian_capacity_xp"):
            if key in value and (
                isinstance(value[key], bool) or not isinstance(value[key], int) or not 0 <= value[key] < 100
            ):
                raise ValueError(f"{key} must be from 0 to 99 after carryover")
        if "meridian_condition" in value and (
            not isinstance(value["meridian_condition"], str) or not value["meridian_condition"].strip()
        ):
            raise ValueError("meridian_condition must be a non-empty string")
        if "active_meditation_method_id" in value and (
            not isinstance(value["active_meditation_method_id"], str)
            or not value["active_meditation_method_id"].strip()
        ):
            raise ValueError("active_meditation_method_id must be a non-empty string")
        return value

    @field_validator("injuries")
    @classmethod
    def validate_structured_injuries(cls, value: list[Any]) -> list[Any]:
        injury_ids: list[str] = []
        for injury in value:
            if not isinstance(injury, dict) or "injury_id" not in injury:
                continue
            record = InjuryRecord.model_validate(injury)
            injury_ids.append(record.injury_id)
        if len(injury_ids) != len(set(injury_ids)):
            raise ValueError("structured injury IDs must be unique per character")
        return value

    @field_validator("status_conditions")
    @classmethod
    def validate_structured_status_condition_ids(cls, value: list[Any]) -> list[Any]:
        condition_ids: list[str] = []
        for condition in value:
            if not isinstance(condition, dict):
                continue
            condition_id = condition.get("condition_id")
            if condition_id is not None or "duration_unit" in condition or "remaining_duration" in condition:
                record = StatusConditionRecord.model_validate(condition)
                condition_ids.append(record.condition_id)
            failed_attempts = condition.get("failed_recovery_attempts")
            if failed_attempts is not None and (
                isinstance(failed_attempts, bool)
                or not isinstance(failed_attempts, int)
                or failed_attempts < 0
            ):
                raise ValueError("failed_recovery_attempts must be a non-negative integer")
        if len(condition_ids) != len(set(condition_ids)):
            raise ValueError("structured status condition IDs must be unique per character")
        return value

    @model_validator(mode="after")
    def validate_current_resource_limits(self) -> "CharacterRecord":
        if self.hp is not None and self.max_hp is not None and self.hp > self.max_hp:
            raise ValueError("current HP cannot exceed maximum HP")
        if self.mp is not None and self.max_mp is not None and self.mp > self.max_mp:
            raise ValueError("current MP cannot exceed maximum MP")
        active_meditation_id = self.meridians_dantian.get("active_meditation_method_id")
        if active_meditation_id is not None:
            active_method = next(
                (art for art in self.martial_arts if art.martial_art_id == active_meditation_id),
                None,
            )
            if active_method is None or "심법" not in (active_method.category or ""):
                raise ValueError("active meditation method must reference a known 심법")
        return self


class PendingCombatAttackRecord(CanonicalModel):
    """An NPC hit awaiting the player's explicit defensive choice."""

    action_id: str = Field(min_length=1)
    actor_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    martial_art_id: str = Field(min_length=1)
    technique_id: str = Field(min_length=1)
    hit_roll: StrictInt = Field(ge=1, le=100)
    occurred_at_shijin: StrictInt = Field(ge=0)
    event_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_pending_attack(self) -> "PendingCombatAttackRecord":
        if self.actor_id == self.target_id:
            raise ValueError("pending combat attack actor and target must differ")
        return self


class CombatGroupRecord(CanonicalModel):
    """A tactical unit; group handling never merges member character records."""

    group_id: str = Field(min_length=1)
    side_id: str = Field(min_length=1)
    participant_ids: list[str] = Field(min_length=1)
    handling: Literal["개별", "집단"]

    @model_validator(mode="after")
    def validate_group(self) -> "CombatGroupRecord":
        if len(self.participant_ids) != len(set(self.participant_ids)):
            raise ValueError("combat group participants must be unique")
        if self.handling == "집단" and len(self.participant_ids) < 2:
            raise ValueError("group handling requires at least two participants")
        if self.handling == "개별" and len(self.participant_ids) != 1:
            raise ValueError("individual handling requires exactly one participant")
        return self


class CombatEncounterRecord(CanonicalModel):
    encounter_id: str = Field(min_length=1)
    participant_ids: list[str] = Field(min_length=2)
    turn_order: list[str] = Field(min_length=2)
    ap_per_round: dict[str, StrictInt]
    ap_remaining: dict[str, StrictInt]
    current_actor_id: str | None = None
    round_number: StrictInt = Field(default=1, ge=1)
    location_id: str = Field(min_length=1)
    started_at_shijin: StrictInt = Field(ge=0)
    status: Literal["진행중", "종료"] = "진행중"
    winner_id: str | None = None
    # Explicit team assignment for multi-combat. Empty is retained only for
    # legacy 1v1 saves, where each participant is treated as opposing sides.
    side_by_participant: dict[str, str] = Field(default_factory=dict)
    winner_side_id: str | None = None
    combat_groups: list[CombatGroupRecord] = Field(default_factory=list)
    active_defenses: dict[str, dict[str, Any]] = Field(default_factory=dict)
    passive_defenses: dict[str, dict[str, Any]] = Field(default_factory=dict)
    pending_attack: PendingCombatAttackRecord | None = None

    @model_validator(mode="after")
    def validate_encounter(self) -> "CombatEncounterRecord":
        participants = set(self.participant_ids)
        if len(participants) < 2 or len(participants) != len(self.participant_ids):
            raise ValueError("combat encounter requires at least two unique participants")
        if set(self.turn_order) != participants or len(self.turn_order) != len(participants):
            raise ValueError("combat turn order must contain every participant exactly once")
        if set(self.ap_per_round) != participants or set(self.ap_remaining) != participants:
            raise ValueError("combat AP maps must contain exactly the encounter participants")
        if self.side_by_participant:
            if set(self.side_by_participant) != participants:
                raise ValueError("combat side map must contain every participant exactly once")
            side_ids = set(self.side_by_participant.values())
            if any(not isinstance(side_id, str) or not side_id.strip() for side_id in side_ids):
                raise ValueError("combat side IDs must be non-empty strings")
            if len(side_ids) < 2:
                raise ValueError("combat encounter requires at least two opposing sides")
        elif len(participants) > 2:
            raise ValueError("multi-participant combat requires an explicit side map")
        if self.combat_groups:
            group_ids = [group.group_id for group in self.combat_groups]
            grouped_participants = [
                participant_id
                for group in self.combat_groups
                for participant_id in group.participant_ids
            ]
            if len(group_ids) != len(set(group_ids)):
                raise ValueError("combat group IDs must be unique")
            if len(grouped_participants) != len(set(grouped_participants)) or set(grouped_participants) != participants:
                raise ValueError("combat groups must cover each participant exactly once")
            for group in self.combat_groups:
                if any(self.side_by_participant.get(item) != group.side_id for item in group.participant_ids):
                    raise ValueError("combat group members must belong to the group's side")
        if self.winner_side_id is not None:
            if self.side_by_participant:
                if self.winner_side_id not in set(self.side_by_participant.values()):
                    raise ValueError("combat winner side must belong to the encounter")
                if self.winner_id is not None and self.side_by_participant[self.winner_id] != self.winner_side_id:
                    raise ValueError("combat winner must belong to the winning side")
            elif self.winner_side_id != self.winner_id:
                raise ValueError("legacy 1v1 winner side must match winner ID")
        if any(value <= 0 for value in self.ap_per_round.values()):
            raise ValueError("combat AP per round must be positive")
        if any(
            value < 0 or value > self.ap_per_round[character_id]
            for character_id, value in self.ap_remaining.items()
        ):
            raise ValueError("remaining combat AP must be within the round allowance")
        if self.pending_attack is not None:
            if self.status != "진행중" or self.pending_attack.actor_id != self.current_actor_id:
                raise ValueError("pending attack must belong to the active combat actor")
            if self.pending_attack.actor_id not in participants or self.pending_attack.target_id not in participants:
                raise ValueError("pending attack participants must belong to the encounter")
        if not set(self.active_defenses).issubset(participants):
            raise ValueError("active defenses must belong to encounter participants")
        if not set(self.passive_defenses).issubset(participants):
            raise ValueError("passive defenses must belong to encounter participants")
        for defense in self.passive_defenses.values():
            if not isinstance(defense, dict):
                raise ValueError("passive defense state must be an object")
            if not isinstance(defense.get("martial_art_id"), str) or not isinstance(defense.get("technique_id"), str):
                raise ValueError("passive defense must identify its martial art and technique")
        for defense in self.active_defenses.values():
            if not isinstance(defense, dict):
                raise ValueError("active defense state must be an object")
            reduction = defense.get("damage_reduction_percent")
            remaining = defense.get("attacks_remaining")
            if not isinstance(defense.get("martial_art_id"), str) or not isinstance(defense.get("technique_id"), str):
                raise ValueError("active defense must identify its martial art and technique")
            if isinstance(reduction, bool) or not isinstance(reduction, int) or not 1 <= reduction <= 90:
                raise ValueError("active defense reduction must be from 1 to 90 percent")
            if isinstance(remaining, bool) or not isinstance(remaining, int) or remaining < 1:
                raise ValueError("active defense duration must be a positive attack count")
        if self.status == "진행중":
            if self.current_actor_id not in participants or self.ap_remaining[self.current_actor_id] <= 0:
                raise ValueError("active combat encounter requires a current actor with remaining AP")
            if self.winner_id is not None:
                raise ValueError("active combat encounter cannot have a winner")
        else:
            if self.current_actor_id is not None or self.winner_id not in participants:
                raise ValueError("ended combat encounter requires a winner and no current actor")
            if self.winner_side_id is not None and self.side_by_participant and self.side_by_participant.get(self.winner_id) != self.winner_side_id:
                raise ValueError("ended combat winner does not belong to the winning side")
        return self


class CombatActionRecord(CanonicalModel):
    action_id: str = Field(min_length=1)
    encounter_id: str = Field(min_length=1)
    actor_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    martial_art_id: str = Field(min_length=1)
    technique_id: str = Field(min_length=1)
    round_number: StrictInt = Field(ge=1)
    occurred_at_shijin: StrictInt = Field(ge=0)
    ap_spent: StrictInt = Field(ge=0)
    mp_spent: StrictInt = Field(ge=0)
    defender_ap_spent: StrictInt = Field(ge=0)
    hit_roll: StrictInt = Field(ge=1, le=100)
    critical_roll: StrictInt | None = Field(default=None, ge=1, le=100)
    evasion_selected: StrictBool
    evasion_roll: StrictInt | None = Field(default=None, ge=1, le=100)
    evasion_attempted: StrictBool
    evasion_succeeded: StrictBool | None = None
    defense_type: Literal["막기", "흘리기"] | None = None
    defense_roll: StrictInt | None = Field(default=None, ge=1, le=100)
    defense_succeeded: StrictBool | None = None
    defense_martial_art_id: str | None = Field(default=None, min_length=1)
    defense_technique_id: str | None = Field(default=None, min_length=1)
    hit: StrictBool
    critical: StrictBool
    damage: StrictInt = Field(ge=0)
    result: str = Field(min_length=1)
    event_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_resolution(self) -> "CombatActionRecord":
        if self.actor_id == self.target_id:
            raise ValueError("combat action actor and target must differ")
        if not self.evasion_attempted:
            if self.evasion_succeeded is not None or self.evasion_roll is not None:
                raise ValueError("non-attempted evasion cannot have a result or roll")
        else:
            if not self.evasion_selected or self.evasion_succeeded is None or self.defender_ap_spent < 1 or self.evasion_roll is None:
                raise ValueError("attempted evasion requires selection, a roll, a result, and one AP")
        defense_fields = (
            self.defense_roll, self.defense_succeeded,
            self.defense_martial_art_id, self.defense_technique_id,
        )
        if self.defense_type is None:
            if any(value is not None for value in defense_fields):
                raise ValueError("defense details require a block or parry response")
            if not self.evasion_attempted and self.defender_ap_spent != 0:
                raise ValueError("defender AP can only be spent on evasion, block, or parry")
        else:
            if self.evasion_attempted or any(value is None for value in defense_fields) or self.defender_ap_spent < 1:
                raise ValueError("block/parry requires a separate D100 result, technique, and one AP")
        if not self.hit and (self.critical or self.damage != 0 or self.evasion_attempted):
            raise ValueError("a missed attack cannot crit, deal damage, or trigger evasion")
        if self.evasion_succeeded is True and (self.critical or self.damage != 0 or self.critical_roll is not None):
            raise ValueError("successful evasion must prevent critical damage and skip critical roll")
        if not self.hit and self.critical_roll is not None:
            raise ValueError("missed attacks must not record a critical roll")
        if self.hit and self.evasion_succeeded is not True and self.critical_roll is None:
            raise ValueError("a non-evaded hit requires a critical roll")
        return self


class CurrencyTransactionRecord(CanonicalModel):
    """A character-to-character transfer in the canonical smallest currency unit."""

    transaction_id: str = Field(min_length=1)
    from_character_id: str = Field(min_length=1)
    to_character_id: str = Field(min_length=1)
    amount_wen: StrictInt = Field(gt=0)
    transaction_type: Literal["거래", "보상", "증여", "벌금", "몰수", "환급", "대여", "상환", "상속"]
    occurred_at_shijin: StrictInt = Field(ge=0)
    event_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_participants(self) -> "CurrencyTransactionRecord":
        if self.from_character_id == self.to_character_id:
            raise ValueError("currency transfer participants must differ")
        return self


class TradeRecord(CanonicalModel):
    """Completed full-stack item trade with both payment and custody events."""

    trade_id: str = Field(min_length=1)
    buyer_id: str = Field(min_length=1)
    seller_id: str = Field(min_length=1)
    item_id: str = Field(min_length=1)
    quantity: StrictInt = Field(gt=0)
    amount_wen: StrictInt = Field(gt=0)
    location_id: str = Field(min_length=1)
    occurred_at_shijin: StrictInt = Field(ge=0)
    currency_transaction_id: str = Field(min_length=1)
    currency_event_id: str = Field(min_length=1)
    item_event_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_participants(self) -> "TradeRecord":
        if self.buyer_id == self.seller_id:
            raise ValueError("trade buyer and seller must differ")
        if self.currency_event_id == self.item_event_id:
            raise ValueError("trade payment and item events must be distinct")
        return self


class TradeOfferRecord(CanonicalModel):
    """A mutually agreed trade awaiting its scheduled atomic settlement."""

    offer_id: str = Field(min_length=1)
    buyer_id: str = Field(min_length=1)
    seller_id: str = Field(min_length=1)
    item_id: str = Field(min_length=1)
    amount_wen: StrictInt = Field(gt=0)
    location_id: str = Field(min_length=1)
    created_at_shijin: StrictInt = Field(ge=0)
    buyer_agreed: StrictBool
    seller_agreed: StrictBool
    status: Literal["대기", "체결", "취소"] = "대기"
    offer_event_id: str = Field(min_length=1)
    currency_transaction_id: str = Field(min_length=1)
    currency_event_id: str = Field(min_length=1)
    item_event_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_offer(self) -> "TradeOfferRecord":
        if self.buyer_id == self.seller_id:
            raise ValueError("trade offer buyer and seller must differ")
        if self.buyer_agreed is not True or self.seller_agreed is not True:
            raise ValueError("trade offers require explicit agreement from both parties")
        if len({self.offer_event_id, self.currency_event_id, self.item_event_id}) != 3:
            raise ValueError("trade offer event IDs must be distinct")
        return self


class EventRecord(CanonicalModel):
    """Event fields plus the separately approved F-to-SS event scale."""

    event_id: str = Field(min_length=1)
    grade: Literal["F", "E", "D", "C", "B", "A", "S", "SS"] | None = None
    occurred_at: str = Field(min_length=1)
    location: Any = None
    cause: Any = None
    related_entities: list[str] = Field(default_factory=list)
    event_type: str = Field(min_length=1)
    quest_id: str | None = Field(default=None, min_length=1)
    actor_id: str | None = Field(default=None, min_length=1)
    conditions: Any = None
    deadline: Any = None
    result: Any = None
    impact: Any = None
    witnesses: list[str] = Field(default_factory=list)
    information_visibility: Any = None
    information_confidence: Any = None

    @field_validator("related_entities", "witnesses")
    @classmethod
    def validate_event_entity_ids(cls, value: list[str]) -> list[str]:
        return _validate_nonempty_id_list(value)


class RelationshipRecord(CanonicalModel):
    """Separate relationship axes; only affection has a canonical numeric range."""

    subject_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    trust: Any = None
    affection: StrictInt | None = Field(default=None, ge=-100, le=100)
    wariness: Any = None
    hostility: Any = None
    debt_or_favor: Any = None
    grudge: Any = None
    promises: list[Any] = Field(default_factory=list)
    cause_event_id: str | None = Field(default=None, min_length=1)


class QuestRecord(CanonicalModel):
    """Quest fields plus approved cooperative/exclusive acceptance state."""

    quest_id: str = Field(min_length=1)
    grade: Literal["F", "E", "D", "C", "B", "A", "S", "SS"] | None = None
    client: Any = None
    objective: Any = None
    conditions: Any = None
    restrictions: Any = None
    rewards: Any = None
    deadline: Any = None
    related_entities: list[str] = Field(default_factory=list)
    risk: Any = None
    contribution: Any = None
    status: Any = None
    result: Any = None
    acceptance_mode: Literal["협력", "선점"] | None = None
    reserved_by: str | None = Field(default=None, min_length=1)
    reservation_started_at_shijin: StrictInt | None = Field(default=None, ge=0)
    reopen_at_shijin: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_reservation_state(self) -> "QuestRecord":
        if self.reserved_by is None:
            if self.reservation_started_at_shijin is not None:
                raise ValueError("reservation start requires reserved_by")
        elif self.acceptance_mode != "선점":
            raise ValueError("only exclusive quests can hold a reservation")
        elif self.reservation_started_at_shijin is None:
            raise ValueError("exclusive reservation requires a start time")
        if self.reopen_at_shijin is not None and self.reservation_started_at_shijin is not None:
            if self.reopen_at_shijin < self.reservation_started_at_shijin:
                raise ValueError("quest reopen time cannot precede reservation")
        return self

    @field_validator("related_entities")
    @classmethod
    def validate_quest_entity_ids(cls, value: list[str]) -> list[str]:
        return _validate_nonempty_id_list(value)


class QuestRewardClaimRecord(CanonicalModel):
    """Idempotency ledger for one participant's shared quest-currency claim."""

    claim_id: str = Field(min_length=1)
    quest_id: str = Field(min_length=1)
    character_id: str = Field(min_length=1)
    amount_wen: StrictInt = Field(ge=0)
    total_amount_wen: StrictInt = Field(ge=0)
    payer_id: str = Field(min_length=1)
    claimed_at_shijin: StrictInt = Field(ge=0)
    transaction_id: str | None = Field(default=None, min_length=1)
    event_id: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_payout_pair(self) -> "QuestRewardClaimRecord":
        if self.amount_wen > self.total_amount_wen:
            raise ValueError("individual reward claim cannot exceed the total reward pool")
        if self.amount_wen == 0:
            if self.transaction_id is not None or self.event_id is not None:
                raise ValueError("zero-value reward claims cannot reference a currency transaction")
        elif self.transaction_id is None or self.event_id is None:
            raise ValueError("positive reward claims require transaction and event IDs")
        return self



class QuestItemRewardClaimRecord(CanonicalModel):
    """Idempotency ledger for a completed participant's share of a quest item pool."""
    claim_id: str = Field(min_length=1)
    quest_id: str = Field(min_length=1)
    character_id: str = Field(min_length=1)
    reward_definition_id: str = Field(min_length=1)
    quantity: StrictInt = Field(ge=0)
    total_quantity: StrictInt = Field(gt=0)
    claimed_at_shijin: StrictInt = Field(ge=0)
    item_id: str | None = Field(default=None, min_length=1)
    event_id: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_item_pair(self) -> "QuestItemRewardClaimRecord":
        if self.quantity > self.total_quantity:
            raise ValueError("individual item reward cannot exceed the total reward pool")
        if self.quantity == 0 and (self.item_id is not None or self.event_id is not None):
            raise ValueError("zero-quantity item claims cannot reference an item or event")
        if self.quantity > 0 and (self.item_id is None or self.event_id is None):
            raise ValueError("positive item reward claims require item and event IDs")
        return self


class QuestParticipationRecord(CanonicalModel):
    """One character's acceptance and contribution record for one quest."""

    quest_id: str = Field(min_length=1)
    character_id: str = Field(min_length=1)
    accepted_at_shijin: StrictInt = Field(ge=0)
    status: Literal["수락", "진행중", "완료", "포기", "실패"] = "수락"
    contribution: dict[str, Any] = Field(default_factory=dict)


def _location_id_for_validation(location: Any) -> str | None:
    if isinstance(location, str):
        return location
    if isinstance(location, dict):
        value = location.get("location_id")
        if isinstance(value, str):
            return value
    return None


class GameState(CanonicalModel):
    """Single shared game-state view; UI-specific state stores are not modeled."""

    character_creation_draft: CharacterCreationDraftRecord | None = None

    player: CharacterRecord | None = None
    npcs: list[CharacterRecord] = Field(default_factory=list)
    items: list[ItemRecord] = Field(default_factory=list)
    reward_definitions: list[RewardDefinitionRecord] = Field(default_factory=list)
    events: list[EventRecord] = Field(default_factory=list)
    currency_transactions: list[CurrencyTransactionRecord] = Field(default_factory=list)
    trades: list[TradeRecord] = Field(default_factory=list)
    combat_encounters: list[CombatEncounterRecord] = Field(default_factory=list)
    combat_actions: list[CombatActionRecord] = Field(default_factory=list)
    trade_offers: list[TradeOfferRecord] = Field(default_factory=list)
    quests: list[QuestRecord] = Field(default_factory=list)
    quest_participations: list[QuestParticipationRecord] = Field(default_factory=list)
    quest_reward_claims: list[QuestRewardClaimRecord] = Field(default_factory=list)
    quest_item_reward_claims: list[QuestItemRewardClaimRecord] = Field(default_factory=list)
    families: list[FamilyRecord] = Field(default_factory=list)
    deaths: list[DeathRecord] = Field(default_factory=list)
    relationships: list[RelationshipRecord] = Field(default_factory=list)
    world_state: dict[str, Any] = Field(default_factory=dict)
    factions: dict[str, Any] = Field(default_factory=dict)
    schedules: dict[str, Any] = Field(default_factory=dict)
    records_and_codex: dict[str, Any] = Field(default_factory=dict)
    travel_routes: list[TravelRouteRecord] = Field(default_factory=list)
    npc_travels: list[NpcTravelRecord] = Field(default_factory=list)
    player_travels: list[PlayerTravelRecord] = Field(default_factory=list)
    npc_schedules: list[NpcScheduleRecord] = Field(default_factory=list)
    npc_goals: list[NpcGoalRecord] = Field(default_factory=list)
    schedule_executions: list[ScheduleExecutionRecord] = Field(default_factory=list)
    information: list[InformationRecord] = Field(default_factory=list)
    information_transmissions: list[InformationTransmissionRecord] = Field(default_factory=list)
    information_transmission_plans: list[InformationTransmissionPlanRecord] = Field(default_factory=list)
    npc_messages: list[NpcMessageRecord] = Field(default_factory=list)
    opportunities: list[OpportunityRecord] = Field(default_factory=list)
    world_tick_shijin: StrictInt = Field(default=0, ge=0)

    @model_validator(mode="after")
    def ensure_unique_canonical_ids(self) -> "GameState":
        if self.character_creation_draft is not None and self.player is not None:
            raise ValueError("a committed player character cannot retain an active creation draft")
        character_ids = [
            character.character_id
            for character in ([self.player] if self.player is not None else []) + self.npcs
        ]
        item_ids = [item.item_id for item in self.items]
        reward_definition_ids = [reward.reward_definition_id for reward in self.reward_definitions]
        event_ids = [event.event_id for event in self.events]
        quest_ids = [quest.quest_id for quest in self.quests]
        family_ids = [family.family_id for family in self.families]
        marriage_ids = [
            marriage.marriage_id
            for family in self.families
            for marriage in family.marriages
        ]
        parent_child_relation_ids = [
            relation.relation_id
            for family in self.families
            for relation in family.parent_child
        ]
        succession_record_ids = [
            record.succession_id
            for family in self.families
            for record in family.succession_history
        ]
        currency_transaction_ids = [tx.transaction_id for tx in self.currency_transactions]
        trade_ids = [trade.trade_id for trade in self.trades]
        trade_transaction_ids = [trade.currency_transaction_id for trade in self.trades]
        trade_currency_event_ids = [trade.currency_event_id for trade in self.trades]
        trade_item_event_ids = [trade.item_event_id for trade in self.trades]
        trade_offer_ids = [offer.offer_id for offer in self.trade_offers]
        pending_trade_offer_item_ids = [
            offer.item_id for offer in self.trade_offers if offer.status == "대기"
        ]
        trade_offer_tx_ids = [offer.currency_transaction_id for offer in self.trade_offers]
        trade_offer_currency_event_ids = [offer.currency_event_id for offer in self.trade_offers]
        trade_offer_item_event_ids = [offer.item_event_id for offer in self.trade_offers]
        trade_offer_event_ids = [offer.offer_event_id for offer in self.trade_offers]
        combat_encounter_ids = [encounter.encounter_id for encounter in self.combat_encounters]
        combat_action_ids = [action.action_id for action in self.combat_actions]
        pending_combat_action_ids = [
            encounter.pending_attack.action_id
            for encounter in self.combat_encounters
            if encounter.pending_attack is not None
        ]
        pending_combat_event_ids = [
            encounter.pending_attack.event_id
            for encounter in self.combat_encounters
            if encounter.pending_attack is not None
        ]
        combat_action_ids.extend(pending_combat_action_ids)
        event_ids.extend(pending_combat_event_ids)
        participation_keys = [(p.quest_id, p.character_id) for p in self.quest_participations]
        reward_claim_ids = [claim.claim_id for claim in self.quest_reward_claims]
        reward_claim_keys = [(claim.quest_id, claim.character_id) for claim in self.quest_reward_claims]
        item_reward_claim_ids = [claim.claim_id for claim in self.quest_item_reward_claims]
        item_reward_claim_keys = [(claim.quest_id, claim.character_id, claim.reward_definition_id) for claim in self.quest_item_reward_claims]
        all_reward_claim_ids = reward_claim_ids + item_reward_claim_ids
        martial_art_ids = [
            art.martial_art_id
            for character in ([self.player] if self.player is not None else []) + self.npcs
            for art in character.martial_arts
        ]
        technique_ids = [
            technique.technique_id
            for character in ([self.player] if self.player is not None else []) + self.npcs
            for art in character.martial_arts
            for technique in art.techniques
        ]
        route_ids = [route.route_id for route in self.travel_routes]
        travel_ids = [travel.travel_id for travel in self.npc_travels]
        player_travel_ids = [travel.travel_id for travel in self.player_travels]
        travel_ids.extend(player_travel_ids)
        schedule_ids = [schedule.schedule_id for schedule in self.npc_schedules]
        npc_goal_ids = [goal.goal_id for goal in self.npc_goals]
        schedule_event_ids = [schedule.event_id for schedule in self.npc_schedules]
        scheduled_execution_ids = [schedule.execution_id for schedule in self.npc_schedules]
        scheduled_travel_result_ids = [
            schedule.result_id for schedule in self.npc_schedules
            if schedule.action_type == "travel" and schedule.result_id is not None
        ]
        scheduled_discovery_result_ids = [
            schedule.result_id for schedule in self.npc_schedules
            if schedule.action_type == "discover" and schedule.result_id is not None
        ]
        scheduled_acquisition_result_ids = [
            schedule.result_id for schedule in self.npc_schedules
            if schedule.action_type == "acquire" and schedule.result_id is not None
        ]
        scheduled_marriage_result_ids = [
            schedule.result_id for schedule in self.npc_schedules
            if schedule.action_type == "marry" and schedule.result_id is not None
        ]
        execution_ids = [execution.execution_id for execution in self.schedule_executions]
        executed_schedule_ids = [
            execution.schedule_id for execution in self.schedule_executions
        ]
        information_ids = [info.information_id for info in self.information]
        information_transmission_ids = [item.transmission_id for item in self.information_transmissions]
        information_plan_ids = [item.plan_id for item in self.information_transmission_plans]
        information_plan_transmission_ids = [item.transmission_id for item in self.information_transmission_plans]
        information_plan_transmission_event_ids = [item.transmission_event_id for item in self.information_transmission_plans]
        pending_information_plan_result_ids = [
            item.resulting_information_id
            for item in self.information_transmission_plans
            if item.status == "대기" and item.mode != "정확전달"
        ]
        message_ids = [message.message_id for message in self.npc_messages]
        opportunity_ids = [opportunity.opportunity_id for opportunity in self.opportunities]
        discovery_ids = [
            discovery.discovery_id
            for opportunity in self.opportunities
            for discovery in opportunity.discoveries
        ]
        acquisition_ids = [
            opportunity.acquisition.acquisition_id
            for opportunity in self.opportunities
            if opportunity.acquisition is not None
        ]

        for label, values in (
            ("character_id", character_ids),
            ("item_id", item_ids),
            ("reward_definition_id", reward_definition_ids),
            ("event_id", event_ids),
            ("quest_id", quest_ids),
            ("family_id", family_ids),
            ("marriage_id", marriage_ids),
            ("parent_child_relation_id", parent_child_relation_ids),
            ("succession_record_id", succession_record_ids),
            ("currency_transaction_id", currency_transaction_ids),
            ("trade_id", trade_ids),
            ("trade_currency_transaction_id", trade_transaction_ids),
            ("trade_currency_event_id", trade_currency_event_ids),
            ("trade_item_event_id", trade_item_event_ids),
            ("trade_offer_id", trade_offer_ids),
            ("pending_trade_offer_item_id", pending_trade_offer_item_ids),
            ("trade_offer_transaction_id", trade_offer_tx_ids),
            ("trade_offer_currency_event_id", trade_offer_currency_event_ids),
            ("trade_offer_item_event_id", trade_offer_item_event_ids),
            ("trade_offer_event_id", trade_offer_event_ids),
            ("combat_encounter_id", combat_encounter_ids),
            ("combat_action_id", combat_action_ids),
            ("quest_reward_claim_id", reward_claim_ids),
            ("quest_item_reward_claim_id", item_reward_claim_ids),
            ("martial_art_id", martial_art_ids),
            ("technique_id", technique_ids),
            ("route_id", route_ids),
            ("travel_id", travel_ids),
            ("schedule_id", schedule_ids),
            ("npc_goal_id", npc_goal_ids),
            ("scheduled_event_id", schedule_event_ids),
            ("scheduled_execution_id", scheduled_execution_ids),
            ("scheduled_travel_result_id", scheduled_travel_result_ids),
            ("scheduled_discovery_result_id", scheduled_discovery_result_ids),
            ("scheduled_acquisition_result_id", scheduled_acquisition_result_ids),
            ("scheduled_marriage_result_id", scheduled_marriage_result_ids),
            ("execution_id", execution_ids),
            ("executed_schedule_id", executed_schedule_ids),
            ("information_id", information_ids),
            ("information_transmission_id", information_transmission_ids),
            ("information_plan_id", information_plan_ids),
            ("information_plan_transmission_id", information_plan_transmission_ids),
            ("information_plan_transmission_event_id", information_plan_transmission_event_ids),
            ("pending_information_plan_result_id", pending_information_plan_result_ids),
            ("message_id", message_ids),
            ("opportunity_id", opportunity_ids),
            ("discovery_id", discovery_ids),
            ("acquisition_id", acquisition_ids),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"duplicate {label} in game state")

        executed_schedule_id_set = set(executed_schedule_ids)
        execution_id_set = set(execution_ids)
        travel_id_set = set(travel_ids)
        discovery_id_set = set(discovery_ids)
        acquisition_id_set = set(acquisition_ids)
        marriage_id_set = set(marriage_ids)
        npc_goals_by_id = {goal.goal_id: goal for goal in self.npc_goals}
        npc_schedules_by_id = {schedule.schedule_id: schedule for schedule in self.npc_schedules}
        npc_travels_by_id = {travel.travel_id: travel for travel in self.npc_travels}
        routes_by_id = {route.route_id: route for route in self.travel_routes}
        for schedule in self.npc_schedules:
            if schedule.quest_id is not None:
                if not any(quest.quest_id == schedule.quest_id for quest in self.quests):
                    raise ValueError(f"NPC schedule {schedule.schedule_id} references an unknown quest")
                if schedule.action_type == "accept_quest":
                    if schedule.target_id != schedule.quest_id:
                        raise ValueError(f"NPC quest-acceptance schedule {schedule.schedule_id} has a mismatched target")
                elif not any(
                    item.quest_id == schedule.quest_id
                    and item.character_id == schedule.npc_id
                    and (
                        item.status in {"수락", "진행중"}
                        or (schedule.status == "executed" and item.status == "완료")
                    )
                    for item in self.quest_participations
                ):
                    raise ValueError(f"quest-linked NPC schedule {schedule.schedule_id} requires matching participation")
            if schedule.goal_id is not None:
                goal = npc_goals_by_id.get(schedule.goal_id)
                if (
                    goal is None
                    or goal.schedule_id != schedule.schedule_id
                    or goal.npc_id != schedule.npc_id
                    or goal.action_type != schedule.action_type
                    or goal.target_id != schedule.target_id
                    or goal.precondition_key != schedule.precondition_key
                    or goal.quest_id != schedule.quest_id
                ):
                    raise ValueError(f"NPC schedule {schedule.schedule_id} has an invalid goal reference")
        for schedule in self.npc_schedules:
            if schedule.status != "executed":
                if schedule.schedule_id in executed_schedule_id_set:
                    raise ValueError(
                        f"unexecuted schedule {schedule.schedule_id} reuses an executed schedule ID"
                    )
                if schedule.execution_id in execution_id_set:
                    raise ValueError(
                        f"unexecuted schedule {schedule.schedule_id} reuses an execution ID"
                    )
                if schedule.action_type == "travel" and schedule.result_id in travel_id_set:
                    raise ValueError(
                        f"unexecuted schedule {schedule.schedule_id} reuses a travel result ID"
                    )
                if schedule.action_type == "discover" and schedule.result_id in discovery_id_set:
                    raise ValueError(
                        f"unexecuted schedule {schedule.schedule_id} reuses a discovery result ID"
                    )
                if schedule.action_type == "acquire" and schedule.result_id in acquisition_id_set:
                    raise ValueError(
                        f"unexecuted schedule {schedule.schedule_id} reuses an acquisition result ID"
                    )
                if schedule.action_type == "marry" and f"marriage:{schedule.result_id}" in marriage_id_set:
                    raise ValueError(
                        f"unexecuted schedule {schedule.schedule_id} reuses a marriage result ID"
                    )

        if len(all_reward_claim_ids) != len(set(all_reward_claim_ids)):
            raise ValueError("duplicate quest reward claim ID across reward types")
        if len(participation_keys) != len(set(participation_keys)):
            raise ValueError("duplicate quest participation for character")
        if len(reward_claim_keys) != len(set(reward_claim_keys)):
            raise ValueError("duplicate quest reward claim for participant")
        if len(item_reward_claim_keys) != len(set(item_reward_claim_keys)):
            raise ValueError("duplicate quest item reward claim for participant and reward")
        for participation in self.quest_participations:
            if participation.accepted_at_shijin > self.world_tick_shijin:
                raise ValueError("quest participation is ahead of the world clock")
        for quest in self.quests:
            if quest.reservation_started_at_shijin is not None and quest.reservation_started_at_shijin > self.world_tick_shijin:
                raise ValueError("quest reservation is ahead of the world clock")
        quests_by_id = {quest.quest_id: quest for quest in self.quests}
        character_id_set = set(character_ids)
        npc_id_set = {npc.character_id for npc in self.npcs}
        for participation in self.quest_participations:
            if participation.quest_id not in quests_by_id:
                raise ValueError("quest participation references an unknown quest")
            if participation.character_id not in character_id_set:
                raise ValueError("quest participation references an unknown character")
        for quest in self.quests:
            if quest.reserved_by is not None:
                if quest.reserved_by not in character_id_set:
                    raise ValueError("quest reservation references an unknown character")
                if not any(
                    p.quest_id == quest.quest_id
                    and p.character_id == quest.reserved_by
                    and p.status in ("수락", "진행중")
                    for p in self.quest_participations
                ):
                    raise ValueError("quest reservation owner must be an active participant")

        character_by_id = {
            character.character_id: character
            for character in ([self.player] if self.player is not None else []) + self.npcs
        }
        npc_ids = {npc.character_id for npc in self.npcs}
        for character in character_by_id.values():
            if character.birth_tick is not None and character.birth_tick > self.world_tick_shijin:
                raise ValueError(f"character {character.character_id} birth time is ahead of the world clock")
        event_ids_set = set(event_ids)
        encounters_by_id = {encounter.encounter_id: encounter for encounter in self.combat_encounters}
        characters_by_id = {
            character.character_id: character
            for character in ([self.player] if self.player is not None else []) + self.npcs
        }
        for encounter in self.combat_encounters:
            if encounter.started_at_shijin > self.world_tick_shijin:
                raise ValueError(f"combat encounter {encounter.encounter_id} starts ahead of the world clock")
            if any(participant_id not in character_id_set for participant_id in encounter.participant_ids):
                raise ValueError(f"combat encounter {encounter.encounter_id} references an unknown participant")
            if encounter.pending_attack is not None:
                pending = encounter.pending_attack
                if not encounter.started_at_shijin <= pending.occurred_at_shijin <= self.world_tick_shijin:
                    raise ValueError("pending combat attack time must be within the encounter and world clock")
                attacker = characters_by_id[pending.actor_id]
                art = next((item for item in attacker.martial_arts if item.martial_art_id == pending.martial_art_id), None)
                technique = next((item for item in art.techniques if item.technique_id == pending.technique_id), None) if art else None
                if art is None or technique is None or technique.kind not in ("공격", "공격 초식"):
                    raise ValueError("pending combat attack must reference a known attack technique")
                if any(value is None for value in (
                    art.martial_realm_stars, art.overall_mastery_stars,
                    technique.mastery_stars, technique.ap_cost,
                    technique.mp_cost, technique.base_damage,
                )):
                    raise ValueError("pending combat attack requires complete technique data")
        combat_ap_usage: dict[tuple[str, int, str], int] = {}
        for action in self.combat_actions:
            encounter = encounters_by_id.get(action.encounter_id)
            if encounter is None:
                raise ValueError(f"combat action {action.action_id} references an unknown encounter")
            if action.actor_id not in encounter.participant_ids or action.target_id not in encounter.participant_ids:
                raise ValueError(f"combat action {action.action_id} references a non-participant")
            if action.occurred_at_shijin > self.world_tick_shijin:
                raise ValueError(f"combat action {action.action_id} is ahead of the world clock")
            if action.round_number > encounter.round_number:
                raise ValueError(f"combat action {action.action_id} is ahead of its encounter round")
            event = next((item for item in self.events if item.event_id == action.event_id), None)
            if (
                event is None
                or event.event_type != "전투 행동"
                or not {action.action_id, action.encounter_id, action.actor_id, action.target_id}.issubset(set(event.related_entities))
                or event.result != action.result
                or event.location != encounter.location_id
            ):
                raise ValueError(f"combat action {action.action_id} has an invalid event reference")
        for goal in self.npc_goals:
            if goal.npc_id not in npc_ids:
                raise ValueError(f"NPC goal {goal.goal_id} references an unknown NPC")
            if goal.source_event_id not in event_ids_set:
                raise ValueError(f"NPC goal {goal.goal_id} references an unknown source event")
            if goal.created_at_shijin > self.world_tick_shijin:
                raise ValueError(f"NPC goal {goal.goal_id} is ahead of the world clock")
            if goal.quest_id is not None:
                if not any(quest.quest_id == goal.quest_id for quest in self.quests):
                    raise ValueError(f"NPC goal {goal.goal_id} references an unknown quest")
                if goal.action_type == "accept_quest":
                    if goal.target_id != goal.quest_id:
                        raise ValueError(f"NPC quest-acceptance goal {goal.goal_id} has a mismatched target")
                elif not any(
                    item.quest_id == goal.quest_id
                    and item.character_id == goal.npc_id
                    and (
                        item.status in {"수락", "진행중"}
                        or (goal.status == "완료" and item.status == "완료")
                    )
                    for item in self.quest_participations
                ):
                    raise ValueError(f"quest-linked NPC goal {goal.goal_id} requires matching participation")
            if goal.status == "활성":
                if goal.schedule_id is not None:
                    raise ValueError(f"active NPC goal {goal.goal_id} cannot have a schedule")
            else:
                schedule = npc_schedules_by_id.get(goal.schedule_id)
                if schedule is None or schedule.goal_id != goal.goal_id:
                    raise ValueError(f"NPC goal {goal.goal_id} references an unknown schedule")
                execution = next(
                    (item for item in self.schedule_executions if item.schedule_id == schedule.schedule_id),
                    None,
                )
                if goal.status == "계획됨":
                    if schedule.status == "cancelled":
                        raise ValueError(f"planned NPC goal {goal.goal_id} cannot reference a cancelled schedule")
                    if schedule.status == "executed" and schedule.action_type != "travel":
                        raise ValueError(f"completed immediate NPC goal {goal.goal_id} must be marked complete")
                else:
                    if schedule.status != "executed" or execution is None:
                        raise ValueError(f"completed NPC goal {goal.goal_id} requires an executed schedule")
                    if schedule.action_type == "travel":
                        travel = npc_travels_by_id.get(schedule.result_id)
                        route = routes_by_id.get(schedule.target_id)
                        if travel is None or travel.status != "도착" or route is None:
                            raise ValueError(f"travel goal {goal.goal_id} cannot complete before arrival")
                        expected_completion = travel.started_at_shijin + route.total_travel_time_shijin
                        if goal.completed_at_shijin != expected_completion:
                            raise ValueError(
                                f"travel goal {goal.goal_id} completion time must match route arrival"
                            )
                    elif goal.completed_at_shijin != execution.executed_at_shijin:
                        raise ValueError(
                            f"NPC goal {goal.goal_id} completion time must match its schedule execution"
                        )
                if goal.completed_at_shijin is not None and goal.completed_at_shijin > self.world_tick_shijin:
                    raise ValueError(f"NPC goal {goal.goal_id} completion is ahead of the world clock")

        from app.services.rewards import calculate_contribution_score, distribute_integer_reward

        completed_contributions_by_quest: dict[str, dict[str, Any]] = {}
        for participation in self.quest_participations:
            try:
                calculate_contribution_score(participation.contribution)
            except ValueError as exc:
                raise ValueError(
                    f"quest participation {participation.quest_id}/{participation.character_id} "
                    f"has invalid contribution data: {exc}"
                ) from exc
            if participation.status == "완료":
                completed_contributions_by_quest.setdefault(participation.quest_id, {})[
                    participation.character_id
                ] = participation.contribution

        for claim in self.quest_reward_claims:
            if claim.quest_id not in quests_by_id:
                raise ValueError("quest reward claim references an unknown quest")
            if claim.character_id not in character_id_set or claim.payer_id not in character_id_set:
                raise ValueError("quest reward claim references an unknown character")
            if quests_by_id[claim.quest_id].status != "완료":
                raise ValueError("quest reward claim requires a completed quest")
            allocation = distribute_integer_reward(
                claim.total_amount_wen,
                completed_contributions_by_quest.get(claim.quest_id, {}),
            )
            if claim.amount_wen != allocation.get(claim.character_id, 0):
                raise ValueError("quest currency claim does not match its contribution allocation")
            if claim.claimed_at_shijin > self.world_tick_shijin:
                raise ValueError("quest reward claim is ahead of the world clock")
            if claim.transaction_id is not None and claim.transaction_id not in currency_transaction_ids:
                raise ValueError("quest reward claim references an unknown currency transaction")
            if claim.event_id is not None and claim.event_id not in event_ids_set:
                raise ValueError("quest reward claim references an unknown event")
            if claim.transaction_id is not None:
                tx = next(tx for tx in self.currency_transactions if tx.transaction_id == claim.transaction_id)
                if (tx.from_character_id != claim.payer_id or tx.to_character_id != claim.character_id
                    or tx.amount_wen != claim.amount_wen or tx.transaction_type != "보상"
                    or tx.event_id != claim.event_id
                    or tx.occurred_at_shijin != claim.claimed_at_shijin):
                    raise ValueError("quest reward claim does not match its currency transaction")
                event = next(event for event in self.events if event.event_id == claim.event_id)
                if (
                    event.event_type != "화폐 이동"
                    or not {claim.quest_id, claim.payer_id, claim.character_id, claim.claim_id}.issubset(set(event.related_entities))
                ):
                    raise ValueError("quest reward claim has an invalid currency event")

        for claim in self.quest_item_reward_claims:
            quest = quests_by_id.get(claim.quest_id)
            if quest is None or quest.status != "완료":
                raise ValueError("quest item reward claim requires a completed quest")
            if claim.character_id not in character_id_set:
                raise ValueError("quest item reward claim references an unknown character")
            participant = next((p for p in self.quest_participations if p.quest_id == claim.quest_id and p.character_id == claim.character_id), None)
            if participant is None or participant.status != "완료":
                raise ValueError("quest item reward claim requires a completed participant")
            item_allocation = distribute_integer_reward(
                claim.total_quantity,
                completed_contributions_by_quest.get(claim.quest_id, {}),
            )
            if claim.quantity != item_allocation.get(claim.character_id, 0):
                raise ValueError("quest item claim does not match its contribution allocation")
            if claim.reward_definition_id not in reward_definition_ids:
                raise ValueError("quest item reward claim references an unknown reward definition")
            if claim.claimed_at_shijin > self.world_tick_shijin:
                raise ValueError("quest item reward claim is ahead of the world clock")
            if claim.item_id is not None and claim.item_id not in item_ids:
                raise ValueError("quest item reward claim references an unknown item")
            if claim.event_id is not None and claim.event_id not in event_ids_set:
                raise ValueError("quest item reward claim references an unknown event")
            if claim.item_id is not None:
                item = next(item for item in self.items if item.item_id == claim.item_id)
                if item.acquisition_event_id != claim.event_id or item.quantity != claim.quantity:
                    raise ValueError("quest item reward claim does not match its item")
                template = next(
                    reward for reward in self.reward_definitions
                    if reward.reward_definition_id == claim.reward_definition_id
                )
                if (
                    item.category != template.category
                    or item.name != template.name
                    or str(item.weight) != str(template.weight)
                    or item.status != template.status
                    or item.effect != template.effect
                    or item.information_confidence != template.information_confidence
                ):
                    raise ValueError("quest reward item does not match its reward definition")
                source = item.source
                provenance_matches = False
                while isinstance(source, dict):
                    if source.get("quest_id") == claim.quest_id and source.get("reward_definition_id") == claim.reward_definition_id and source.get("claim_id") == claim.claim_id:
                        provenance_matches = True
                        break
                    source = source.get("previous_source")
                if not provenance_matches:
                    raise ValueError("quest item reward claim has lost its acquisition provenance")
                event = next(event for event in self.events if event.event_id == claim.event_id)
                if (
                    event.event_type != "퀘스트 물품 보상"
                    or event.result != f"{template.name} {claim.quantity}개 지급"
                    or not {claim.quest_id, claim.character_id, claim.reward_definition_id, claim.claim_id, claim.item_id}.issubset(set(event.related_entities))
                ):
                    raise ValueError("quest item reward claim has an invalid event")
        item_claim_groups = {}
        for claim in self.quest_item_reward_claims:
            item_claim_groups.setdefault((claim.quest_id, claim.reward_definition_id), []).append(claim)
        for claims in item_claim_groups.values():
            if len({claim.total_quantity for claim in claims}) != 1:
                raise ValueError("quest item reward claims must share one reward pool")
            if sum(claim.quantity for claim in claims) > claims[0].total_quantity:
                raise ValueError("quest item reward claims exceed the total reward pool")

        claims_by_quest: dict[str, list[QuestRewardClaimRecord]] = {}
        for claim in self.quest_reward_claims:
            claims_by_quest.setdefault(claim.quest_id, []).append(claim)
        for quest_id, claims in claims_by_quest.items():
            terms = {(claim.total_amount_wen, claim.payer_id) for claim in claims}
            if len(terms) != 1:
                raise ValueError("quest reward claims must share one reward pool and payer")
            if sum(claim.amount_wen for claim in claims) > claims[0].total_amount_wen:
                raise ValueError("quest reward claims exceed the total reward pool")
        information_by_id = {info.information_id: info for info in self.information}
        opportunities_by_id = {opportunity.opportunity_id: opportunity for opportunity in self.opportunities}
        reward_definitions_by_id = {reward.reward_definition_id: reward for reward in self.reward_definitions}
        for opportunity in self.opportunities:
            if not set(opportunity.reward_definition_ids).issubset(reward_definitions_by_id):
                raise ValueError(f"opportunity {opportunity.opportunity_id} references an unknown reward definition")
        schedules_by_id = {schedule.schedule_id: schedule for schedule in self.npc_schedules}

        for route in self.travel_routes:
            if route.origin_location_id == route.destination_location_id:
                raise ValueError(f"route {route.route_id} origin and destination must differ")

        active_player_travels = [travel for travel in self.player_travels if travel.status == "이동중"]
        if len(active_player_travels) > 1:
            raise ValueError("the player cannot have multiple active travel records")
        for travel in self.player_travels:
            if self.player is None or travel.player_id != self.player.character_id:
                raise ValueError("player travel must reference the current player")
            if travel.started_at_shijin + travel.elapsed_shijin > self.world_tick_shijin:
                raise ValueError(f"player travel {travel.travel_id} is ahead of the world clock")
            if travel.status == "이동중" and travel.started_at_shijin + travel.elapsed_shijin != self.world_tick_shijin:
                raise ValueError(f"active player travel {travel.travel_id} is behind the world clock")
            if not set(travel.route_ids).issubset(routes_by_id):
                raise ValueError(f"player travel {travel.travel_id} references an unknown route")
            route_chain = [routes_by_id[route_id] for route_id in travel.route_ids]
            if route_chain[0].origin_location_id != travel.origin_location_id or route_chain[-1].destination_location_id != travel.destination_location_id:
                raise ValueError(f"player travel {travel.travel_id} route chain endpoints do not match")
            if any(left.destination_location_id != right.origin_location_id for left, right in zip(route_chain, route_chain[1:])):
                raise ValueError(f"player travel {travel.travel_id} route chain is not contiguous")
            original_segments = [segment for route in route_chain for segment in route.segments]
            if len(original_segments) != len(travel.segments):
                raise ValueError(f"player travel {travel.travel_id} segment count does not match its route chain")
            for original, adjusted in zip(original_segments, travel.segments):
                expected_segment_time = max(
                    1,
                    int((Decimal(original.travel_time_shijin) / travel.speed_multiplier).to_integral_value(rounding=ROUND_CEILING)),
                )
                if (
                    original.origin_location_id != adjusted.origin_location_id
                    or original.destination_location_id != adjusted.destination_location_id
                    or original.distance_li != adjusted.distance_li
                    or original.travel_mode != adjusted.travel_mode
                    or adjusted.travel_time_shijin != expected_segment_time
                ):
                    raise ValueError(f"player travel {travel.travel_id} segment does not match its canonical route/speed snapshot")
            synthetic_route = TravelRouteRecord(
                route_id=travel.travel_id,
                origin_location_id=travel.origin_location_id,
                destination_location_id=travel.destination_location_id,
                segments=travel.segments,
            )
            expected_location, expected_distance, expected_status = calculate_travel_progress(
                synthetic_route, travel.elapsed_shijin,
            )
            if travel.current_location_id != expected_location or travel.distance_traveled_li != expected_distance:
                raise ValueError(f"player travel {travel.travel_id} progress does not match elapsed time")
            if travel.status == "도착" and expected_status != "도착":
                raise ValueError(f"player travel {travel.travel_id} arrival status is invalid")
            if travel.status == "이동중":
                if self.player.location != travel.current_location_id and not (
                    isinstance(self.player.location, dict)
                    and self.player.location.get("location_id") == travel.current_location_id
                ):
                    raise ValueError("active player travel location must match the player's current location")
                if any(encounter.status == "진행중" and self.player.character_id in encounter.participant_ids for encounter in self.combat_encounters):
                    raise ValueError("player cannot be in active combat while traveling")

        active_travel_npc_ids = [
            travel.npc_id for travel in self.npc_travels if travel.status == "이동중"
        ]
        if len(active_travel_npc_ids) != len(set(active_travel_npc_ids)):
            raise ValueError("an NPC cannot have multiple active travel records")
        for travel in self.npc_travels:
            if travel.started_at_shijin + travel.elapsed_shijin > self.world_tick_shijin:
                raise ValueError(f"travel {travel.travel_id} is ahead of the world clock")
            if (
                travel.status == "이동중"
                and travel.started_at_shijin + travel.elapsed_shijin != self.world_tick_shijin
            ):
                raise ValueError(f"active travel {travel.travel_id} is behind the world clock")
            if travel.npc_id not in npc_ids:
                raise ValueError(f"travel {travel.travel_id} references an unknown NPC")
            route = routes_by_id.get(travel.route_id)
            if route is None:
                raise ValueError(f"travel {travel.travel_id} references an unknown route")
            expected_location, expected_distance, expected_status = calculate_travel_progress(
                route, travel.elapsed_shijin
            )
            if travel.current_location_id != expected_location:
                raise ValueError(f"travel {travel.travel_id} location does not match elapsed route progress")
            if travel.distance_traveled_li != expected_distance:
                raise ValueError(f"travel {travel.travel_id} distance does not match elapsed route progress")
            if travel.status == "도착" and expected_status != "도착":
                raise ValueError(f"travel {travel.travel_id} is marked arrived before route completion")
            if travel.status == "이동중" and expected_status != "이동중":
                raise ValueError(f"travel {travel.travel_id} is marked moving after route completion")
            if travel.status == "중단" and expected_status == "도착":
                raise ValueError(f"travel {travel.travel_id} is marked stopped after route completion")
            if travel.status == "이동중" and _location_id_for_validation(character_by_id[travel.npc_id].location) != travel.current_location_id:
                raise ValueError(f"travel {travel.travel_id} location differs from its NPC location")

        events_by_id = {event.event_id: event for event in self.events}
        information_by_id = {info.information_id: info for info in self.information}
        information_plans_by_id = {plan.plan_id: plan for plan in self.information_transmission_plans}
        transmissions_by_id = {item.transmission_id: item for item in self.information_transmissions}
        for plan in self.information_transmission_plans:
            source = information_by_id.get(plan.source_information_id)
            if source is None or plan.sender_id not in source.known_by:
                raise ValueError(f"information plan {plan.plan_id} sender must know its source information")
            if plan.sender_id not in character_id_set or plan.recipient_id not in character_id_set:
                raise ValueError(f"information plan {plan.plan_id} references an unknown character")
            if plan.sender_id not in npc_id_set:
                raise ValueError(f"information plan {plan.plan_id} sender must be an NPC")
            if plan.created_at_shijin > self.world_tick_shijin:
                raise ValueError(f"information plan {plan.plan_id} is ahead of the world clock")
            if (
                plan.status == "대기"
                and plan.mode != "정확전달"
                and plan.resulting_information_id in information_by_id
            ):
                raise ValueError(f"pending information plan {plan.plan_id} reserves an existing information ID")
            if plan.mode == "유출" and source.visibility != "비공개":
                raise ValueError("information leak plans require private source information")
            plan_event = events_by_id.get(plan.plan_event_id)
            if plan_event is None or (
                plan_event.event_type != "정보 전달 계획"
                or plan_event.result != plan.mode
                or not {
                    plan.plan_id, plan.sender_id, plan.recipient_id
                }.issubset(set(plan_event.related_entities))
            ):
                raise ValueError(f"information plan {plan.plan_id} has an invalid plan event")
            transmission = transmissions_by_id.get(plan.transmission_id)
            if plan.status == "전달":
                if transmission is None or (
                    transmission.source_information_id != plan.source_information_id
                    or transmission.sender_id != plan.sender_id
                    or transmission.recipient_id != plan.recipient_id
                    or transmission.mode != plan.mode
                    or transmission.event_id != plan.transmission_event_id
                    or transmission.resulting_information_id != (plan.resulting_information_id or plan.source_information_id)
                    or transmission.recipient_belief != plan.recipient_belief
                ):
                    raise ValueError(f"delivered information plan {plan.plan_id} has no matching transmission")
                result_info = information_by_id.get(transmission.resulting_information_id)
                if plan.mode != "정확전달" and (
                    result_info is None or result_info.summary != plan.transmitted_summary
                ):
                    raise ValueError(f"delivered information plan {plan.plan_id} result does not match its planned summary")
            elif transmission is not None:
                raise ValueError(f"pending or cancelled information plan {plan.plan_id} already has a transmission")
            elif plan.transmission_event_id in event_ids_set:
                raise ValueError(f"information plan {plan.plan_id} reuses a reserved transmission event ID")
        for transmission in self.information_transmissions:
            source_info = information_by_id.get(transmission.source_information_id)
            result_info = information_by_id.get(transmission.resulting_information_id)
            if source_info is None or result_info is None:
                raise ValueError(f"information transmission {transmission.transmission_id} references unknown information")
            if transmission.sender_id not in character_id_set or transmission.recipient_id not in character_id_set:
                raise ValueError(f"information transmission {transmission.transmission_id} references an unknown character")
            if transmission.sender_id not in source_info.known_by:
                raise ValueError(f"information transmission {transmission.transmission_id} sender does not know the source")
            if transmission.recipient_id not in result_info.known_by:
                raise ValueError(f"information transmission {transmission.transmission_id} recipient does not know the result")
            if transmission.sender_id not in result_info.known_by:
                raise ValueError(f"information transmission {transmission.transmission_id} sender does not know the result")
            if transmission.mode == "유출" and source_info.visibility != "비공개":
                raise ValueError("information leak transmissions require private source information")
            if transmission.occurred_at_shijin > self.world_tick_shijin:
                raise ValueError(f"information transmission {transmission.transmission_id} is ahead of the world clock")
            event = events_by_id.get(transmission.event_id)
            if event is None or (
                event.event_type != "정보 전달"
                or event.result != f"{transmission.sender_id} → {transmission.recipient_id}: {transmission.mode}"
                or not {
                    transmission.transmission_id,
                    transmission.sender_id,
                    transmission.recipient_id,
                }.issubset(set(event.related_entities))
            ):
                raise ValueError(f"information transmission {transmission.transmission_id} has an invalid event")
            if transmission.mode == "정확전달":
                if result_info.information_id != source_info.information_id or transmission.recipient_id not in source_info.known_by:
                    raise ValueError("accurate information transmission must add the recipient to the original record")
            else:
                expected_confidence = "미검증" if transmission.mode == "왜곡" else "소문"
                if (
                    result_info.subject_id != source_info.subject_id
                    or result_info.source_event_id != source_info.source_event_id
                    or result_info.confidence != expected_confidence
                    or result_info.visibility != source_info.visibility
                ):
                    raise ValueError("rumor or distorted information must preserve its source and visibility metadata")

        active_combatants: set[str] = set()
        combat_encounters_by_id = {encounter.encounter_id: encounter for encounter in self.combat_encounters}
        for encounter in self.combat_encounters:
            if any(character_id not in character_id_set for character_id in encounter.participant_ids):
                raise ValueError(f"combat encounter {encounter.encounter_id} references an unknown participant")
            if encounter.started_at_shijin > self.world_tick_shijin:
                raise ValueError(f"combat encounter {encounter.encounter_id} is ahead of the world clock")
            if encounter.status == "진행중":
                overlap = active_combatants.intersection(encounter.participant_ids)
                if overlap:
                    raise ValueError("a character cannot participate in multiple active combat encounters")
                active_combatants.update(encounter.participant_ids)
                for participant_id in encounter.participant_ids:
                    participant = character_by_id[participant_id]
                    if participant.hp is None or (
                        participant.hp <= 0
                        and (
                            participant_id == encounter.current_actor_id
                            or encounter.ap_remaining[participant_id] > 0
                        )
                    ):
                        raise ValueError("active combat participants must have positive HP unless defeated and inactive")
        if active_combatants.intersection(active_travel_npc_ids):
            raise ValueError("an NPC cannot be moving during an active combat encounter")
        for action in self.combat_actions:
            encounter = combat_encounters_by_id.get(action.encounter_id)
            if encounter is None:
                raise ValueError(f"combat action {action.action_id} references an unknown encounter")
            if action.actor_id not in encounter.participant_ids or action.target_id not in encounter.participant_ids:
                raise ValueError(f"combat action {action.action_id} references a non-participant")
            if action.occurred_at_shijin > self.world_tick_shijin:
                raise ValueError(f"combat action {action.action_id} is ahead of the world clock")
            if action.occurred_at_shijin < encounter.started_at_shijin:
                raise ValueError(f"combat action {action.action_id} predates its encounter")
            if action.round_number > encounter.round_number:
                raise ValueError(f"combat action {action.action_id} is ahead of its encounter round")
            if action.ap_spent > encounter.ap_per_round[action.actor_id]:
                raise ValueError(f"combat action {action.action_id} spends more AP than its actor's round allowance")
            if action.defender_ap_spent > encounter.ap_per_round[action.target_id]:
                raise ValueError(f"combat action {action.action_id} spends more AP than its target's round allowance")
            for participant_id, spent in (
                (action.actor_id, action.ap_spent),
                (action.target_id, action.defender_ap_spent),
            ):
                key = (action.encounter_id, action.round_number, participant_id)
                combat_ap_usage[key] = combat_ap_usage.get(key, 0) + spent
                if combat_ap_usage[key] > encounter.ap_per_round[participant_id]:
                    raise ValueError(
                        f"combat actions exceed cumulative AP for {participant_id} "
                        f"in encounter round {action.round_number}"
                    )
            event = events_by_id.get(action.event_id)
            if event is None or event.event_type != "전투 행동" or not {
                action.action_id, action.encounter_id, action.actor_id, action.target_id
            }.issubset(set(event.related_entities)):
                raise ValueError(f"combat action {action.action_id} has an invalid event")

        transactions_by_id = {tx.transaction_id: tx for tx in self.currency_transactions}
        events_by_id = {event.event_id: event for event in self.events}
        for trade in self.trades:
            if trade.buyer_id not in character_id_set or trade.seller_id not in character_id_set:
                raise ValueError(f"trade {trade.trade_id} references an unknown participant")
            if trade.item_id not in item_ids:
                raise ValueError(f"trade {trade.trade_id} references an unknown item")
            if trade.occurred_at_shijin > self.world_tick_shijin:
                raise ValueError(f"trade {trade.trade_id} is ahead of the world clock")
            transaction = transactions_by_id.get(trade.currency_transaction_id)
            if transaction is None:
                raise ValueError(f"trade {trade.trade_id} references an unknown currency transaction")
            if (
                transaction.from_character_id != trade.buyer_id
                or transaction.to_character_id != trade.seller_id
                or transaction.amount_wen != trade.amount_wen
                or transaction.transaction_type != "거래"
                or transaction.occurred_at_shijin != trade.occurred_at_shijin
                or transaction.event_id != trade.currency_event_id
            ):
                raise ValueError(f"trade {trade.trade_id} does not match its payment transaction")
            payment_event = events_by_id.get(trade.currency_event_id)
            item_event = events_by_id.get(trade.item_event_id)
            if (
                payment_event is None
                or payment_event.event_type != "화폐 이동"
                or payment_event.result != f"{trade.amount_wen}문 지급"
                or not {trade.trade_id, trade.buyer_id, trade.seller_id}.issubset(set(payment_event.related_entities))
            ):
                raise ValueError(f"trade {trade.trade_id} has an invalid payment event")
            if (
                item_event is None
                or item_event.event_type != "물품 소유·보유 상태 변경"
                or item_event.location != trade.location_id
                or item_event.result != "거래로 소유권 및 보유권 이전"
                or not {trade.trade_id, trade.item_id, trade.buyer_id, trade.seller_id}.issubset(set(item_event.related_entities))
            ):
                raise ValueError(f"trade {trade.trade_id} has an invalid item transfer event")

        trades_by_id = {trade.trade_id: trade for trade in self.trades}
        for offer in self.trade_offers:
            if offer.buyer_id not in character_id_set or offer.seller_id not in character_id_set:
                raise ValueError(f"trade offer {offer.offer_id} references an unknown participant")
            if offer.item_id not in item_ids:
                raise ValueError(f"trade offer {offer.offer_id} references an unknown item")
            if offer.created_at_shijin > self.world_tick_shijin:
                raise ValueError(f"trade offer {offer.offer_id} is ahead of the world clock")
            offer_event = events_by_id.get(offer.offer_event_id)
            if (
                offer_event is None
                or offer_event.event_type != "거래 제안"
                or offer_event.location != offer.location_id
                or offer_event.result != f"{offer.amount_wen}문 합의"
                or not {offer.offer_id, offer.item_id, offer.buyer_id, offer.seller_id}.issubset(set(offer_event.related_entities))
            ):
                raise ValueError(f"trade offer {offer.offer_id} has an invalid proposal event")
            trade = trades_by_id.get(offer.offer_id)
            if offer.status == "체결":
                if trade is None or (
                    trade.buyer_id != offer.buyer_id
                    or trade.seller_id != offer.seller_id
                    or trade.item_id != offer.item_id
                    or trade.amount_wen != offer.amount_wen
                    or trade.location_id != offer.location_id
                    or trade.currency_transaction_id != offer.currency_transaction_id
                    or trade.currency_event_id != offer.currency_event_id
                    or trade.item_event_id != offer.item_event_id
                ):
                    raise ValueError(f"settled trade offer {offer.offer_id} does not match its trade")
            elif trade is not None:
                raise ValueError(f"unsettled trade offer {offer.offer_id} already has a completed trade")
            else:
                if offer.currency_transaction_id in currency_transaction_ids:
                    raise ValueError(f"unsettled trade offer {offer.offer_id} already has a currency transaction")
                if offer.currency_event_id in event_ids_set or offer.item_event_id in event_ids_set:
                    raise ValueError(f"unsettled trade offer {offer.offer_id} already has settlement events")

        for transaction in self.currency_transactions:
            if transaction.from_character_id not in character_id_set or transaction.to_character_id not in character_id_set:
                raise ValueError(f"currency transaction {transaction.transaction_id} references an unknown character")
            if transaction.event_id not in event_ids_set:
                raise ValueError(f"currency transaction {transaction.transaction_id} references an unknown event")
            if transaction.occurred_at_shijin > self.world_tick_shijin:
                raise ValueError(f"currency transaction {transaction.transaction_id} is ahead of the world clock")
            transaction_event = next(event for event in self.events if event.event_id == transaction.event_id)
            if (
                transaction_event.event_type != "화폐 이동"
                or transaction_event.result != f"{transaction.amount_wen}문 지급"
                or not {
                    transaction.from_character_id, transaction.to_character_id
                }.issubset(set(transaction_event.related_entities))
            ):
                raise ValueError(f"currency transaction {transaction.transaction_id} has an invalid event reference")

        for item in self.items:
            if item.owner_id is not None and item.acquisition_event_id is None:
                raise ValueError(f"owned item {item.item_id} requires an acquisition event")
            if item.acquisition_event_id is not None and item.acquisition_event_id not in event_ids_set:
                raise ValueError(f"item {item.item_id} references an unknown acquisition event")
            if isinstance(item.source, dict) and item.source.get("transfer_event_id") is not None:
                transfer_event_id = item.source["transfer_event_id"]
                transfer_event = next(
                    (event for event in self.events if event.event_id == transfer_event_id),
                    None,
                )
                if transfer_event is None:
                    raise ValueError(f"item {item.item_id} references an unknown transfer event")
                if (
                    transfer_event.event_type != "물품 소유·보유 상태 변경"
                    or item.item_id not in transfer_event.related_entities
                    or transfer_event.location != item.current_location
                ):
                    raise ValueError(f"item {item.item_id} has an invalid transfer event reference")


        parent_ids_by_child: dict[str, set[str]] = {}
        deceased_character_ids = {death.character_id for death in self.deaths}
        for family in self.families:
            members = set(family.member_ids)
            if not members.issubset(character_id_set):
                raise ValueError(f"family {family.family_id} references an unknown member")
            if family.established_at_shijin > self.world_tick_shijin:
                raise ValueError(f"family {family.family_id} is established ahead of the world clock")
            nested_ids = (
                [record.marriage_id for record in family.marriages]
                + [record.relation_id for record in family.parent_child]
                + [record.succession_id for record in family.succession_history]
            )
            if len(nested_ids) != len(set(nested_ids)):
                raise ValueError(f"family {family.family_id} has duplicate life-record IDs")
            for marriage in family.marriages:
                if not set(marriage.partner_ids).issubset(members):
                    raise ValueError(f"family {family.family_id} marriage references a non-member")
                if marriage.married_at_shijin > self.world_tick_shijin or (marriage.ended_at_shijin is not None and marriage.ended_at_shijin > self.world_tick_shijin):
                    raise ValueError(f"family {family.family_id} marriage timestamp is ahead of the world clock")
                marriage_event = events_by_id.get(marriage.event_id)
                if (
                    marriage_event is None
                    or marriage_event.event_type != "혼인"
                    or not set(marriage.partner_ids).issubset(set(marriage_event.related_entities))
                ):
                    raise ValueError(f"family {family.family_id} has an invalid marriage event")
                if marriage.status == "혼인":
                    if marriage.ended_event_id is not None or marriage.ended_at_shijin is not None:
                        raise ValueError(f"family {family.family_id} active marriage has an end record")
                    if set(marriage.partner_ids) & deceased_character_ids:
                        raise ValueError(f"family {family.family_id} active marriage includes a deceased partner")
                else:
                    if marriage.status == "사별" and not (set(marriage.partner_ids) & deceased_character_ids):
                        raise ValueError(f"family {family.family_id} widowhood has no deceased partner")
                    end_event = events_by_id.get(marriage.ended_event_id)
                    expected_end_type = "혼인 해소" if marriage.status == "해소" else "사별"
                    if (
                        end_event is None
                        or end_event.event_type != expected_end_type
                        or not set(marriage.partner_ids).issubset(set(end_event.related_entities))
                    ):
                        raise ValueError(f"family {family.family_id} has an invalid marriage end event")
            for relation in family.parent_child:
                if relation.child_id in parent_ids_by_child:
                    raise ValueError(f"character {relation.child_id} has multiple birth lineage records")
                parent_ids_by_child[relation.child_id] = set(relation.parent_ids)
                if relation.child_id not in members or not set(relation.parent_ids).issubset(members):
                    raise ValueError(f"family {family.family_id} parentage references a non-member")
                if relation.born_at_shijin > self.world_tick_shijin:
                    raise ValueError(f"family {family.family_id} birth is ahead of the world clock")
                child = character_by_id[relation.child_id]
                if child.birth_tick is not None and child.birth_tick != relation.born_at_shijin:
                    raise ValueError(f"family {family.family_id} birth time differs from the child's birth tick")
                if any(
                    character_by_id[parent_id].birth_tick is not None
                    and character_by_id[parent_id].birth_tick > relation.born_at_shijin
                    for parent_id in relation.parent_ids
                ):
                    raise ValueError(f"family {family.family_id} parent was born after the child")
                birth_event = events_by_id.get(relation.event_id)
                if (
                    birth_event is None
                    or birth_event.event_type != "출생"
                    or not {relation.child_id, *relation.parent_ids}.issubset(set(birth_event.related_entities))
                ):
                    raise ValueError(f"family {family.family_id} has an invalid birth event")
            expected_head_id = family.founder_id
            for succession in family.succession_history:
                if succession.predecessor_id not in members or succession.successor_id not in members:
                    raise ValueError(f"family {family.family_id} succession references a non-member")
                if succession.predecessor_id != expected_head_id:
                    raise ValueError(f"family {family.family_id} succession history does not follow the prior head")
                if succession.occurred_at_shijin > self.world_tick_shijin:
                    raise ValueError(f"family {family.family_id} succession is ahead of the world clock")
                succession_event = events_by_id.get(succession.event_id)
                if (
                    succession_event is None
                    or succession_event.event_type != "가주 승계"
                    or not {succession.predecessor_id, succession.successor_id}.issubset(set(succession_event.related_entities))
                ):
                    raise ValueError(f"family {family.family_id} has an invalid succession event")
                expected_head_id = succession.successor_id
            if (family.succession_history or family.head_id is not None) and family.head_id != expected_head_id:
                raise ValueError(f"family {family.family_id} head does not match its succession history")

        visiting: set[str] = set()
        visited: set[str] = set()

        def visit_parentage(character_id: str) -> None:
            if character_id in visiting:
                raise ValueError("family parentage contains a lineage cycle")
            if character_id in visited:
                return
            visiting.add(character_id)
            for parent_id in parent_ids_by_child.get(character_id, set()):
                visit_parentage(parent_id)
            visiting.remove(character_id)
            visited.add(character_id)

        for child_id in parent_ids_by_child:
            visit_parentage(child_id)

        for relationship in self.relationships:
            if relationship.subject_id not in character_by_id or relationship.target_id not in character_by_id:
                raise ValueError("relationship references an unknown character")
            if relationship.cause_event_id is not None and relationship.cause_event_id not in event_ids_set:
                raise ValueError("relationship references an unknown cause event")

        for info in self.information:
            if len(info.known_by) != len(set(info.known_by)):
                raise ValueError(f"information {info.information_id} has duplicate knowers")
            if info.source_event_id not in event_ids_set:
                raise ValueError(f"information {info.information_id} references an unknown source event")
            if any(character_id not in character_by_id for character_id in info.known_by):
                raise ValueError(f"information {info.information_id} references an unknown knower")

        for message in self.npc_messages:
            if len(message.information_ids) != len(set(message.information_ids)):
                raise ValueError(f"message {message.message_id} has duplicate information references")
            if message.sent and message.sent_at_shijin > self.world_tick_shijin:
                raise ValueError(f"message {message.message_id} is marked sent before its send time")
            if message.delivered_at_shijin is not None and message.delivered_at_shijin > self.world_tick_shijin:
                raise ValueError(f"message {message.message_id} delivery is ahead of the world clock")
            if message.sender_id not in character_by_id or message.recipient_id not in character_by_id:
                raise ValueError(f"message {message.message_id} references an unknown participant")
            route = routes_by_id.get(message.route_id)
            if route is None:
                raise ValueError(f"message {message.message_id} references an unknown route")
            if (
                message.origin_location_id != route.origin_location_id
                or message.destination_location_id != route.destination_location_id
            ):
                raise ValueError(f"message {message.message_id} route endpoint snapshot does not match its route")
            if message.arrival_at_shijin != message.sent_at_shijin + route.total_travel_time_shijin:
                raise ValueError(f"message {message.message_id} arrival time does not match route duration")
            for information_id in message.information_ids:
                info = information_by_id.get(information_id)
                if info is None:
                    raise ValueError(f"message {message.message_id} references unknown information")
                if message.sender_id not in info.known_by:
                    raise ValueError(f"message {message.message_id} attempts to transfer information the sender does not know")
            if message.delivered_at_shijin is not None:
                if not message.sent or message.delivered_at_shijin < message.arrival_at_shijin:
                    raise ValueError(f"message {message.message_id} delivery timestamp/status is inconsistent")
                for information_id in message.information_ids:
                    info = information_by_id[information_id]
                    if message.recipient_id not in info.known_by:
                        raise ValueError(
                            f"delivered message {message.message_id} recipient does not know information {information_id}"
                        )

        for schedule in self.npc_schedules:
            if schedule.npc_id not in npc_ids:
                raise ValueError(f"schedule {schedule.schedule_id} references an unknown NPC")
            if schedule.action_type == "share_information":
                plan = next((item for item in self.information_transmission_plans if item.plan_id == schedule.target_id), None)
                if plan is None:
                    raise ValueError(f"information schedule {schedule.schedule_id} references an unknown plan")
                if schedule.npc_id != plan.sender_id:
                    raise ValueError(f"information schedule {schedule.schedule_id} actor does not match its plan sender")
                if schedule.status == "executed":
                    if plan.status != "전달":
                        raise ValueError(f"information schedule {schedule.schedule_id} requires a delivered plan")
                    execution = next(
                        (item for item in self.schedule_executions
                         if item.schedule_id == schedule.schedule_id),
                        None,
                    )
                    transmission = next(
                        (item for item in self.information_transmissions
                         if item.transmission_id == plan.transmission_id),
                        None,
                    )
                    execution_event = events_by_id.get(schedule.event_id)
                    if (
                        execution is None
                        or transmission is None
                        or execution.result != "정보 전달"
                        or execution.executed_at_shijin != transmission.occurred_at_shijin
                        or execution_event is None
                        or execution_event.event_type != "NPC 정보 전달 실행"
                        or execution_event.result != plan.mode
                        or not {schedule.npc_id, plan.plan_id}.issubset(set(execution_event.related_entities))
                        or execution.executed_at_shijin < plan.created_at_shijin
                    ):
                        raise ValueError(f"information schedule {schedule.schedule_id} has an invalid execution event")
                if schedule.status != "executed" and plan.status == "전달":
                    raise ValueError(f"information schedule {schedule.schedule_id} cannot remain pending after delivery")
            if schedule.action_type == "trade":
                offer = next((item for item in self.trade_offers if item.offer_id == schedule.target_id), None)
                trade = next((item for item in self.trades if item.trade_id == schedule.target_id), None)
                if offer is None:
                    raise ValueError(f"trade schedule {schedule.schedule_id} references an unknown trade offer")
                if schedule.npc_id not in {offer.buyer_id, offer.seller_id}:
                    raise ValueError(f"trade schedule {schedule.schedule_id} actor is not a trade participant")
                if schedule.status == "executed" and (offer.status != "체결" or trade is None):
                    raise ValueError(f"trade schedule {schedule.schedule_id} requires a completed trade result")
                if schedule.status == "executed":
                    execution = next(
                        (item for item in self.schedule_executions
                         if item.schedule_id == schedule.schedule_id),
                        None,
                    )
                    execution_event = events_by_id.get(schedule.event_id)
                    if (
                        execution is None
                        or execution.npc_id != schedule.npc_id
                        or execution.executed_at_shijin != trade.occurred_at_shijin
                        or execution.result != "거래 체결"
                        or execution_event is None
                        or execution_event.event_type != "NPC 거래 실행"
                        or execution_event.location != offer.location_id
                        or execution_event.result != "거래 체결"
                        or not {schedule.npc_id, offer.offer_id}.issubset(set(execution_event.related_entities))
                    ):
                        raise ValueError(f"trade schedule {schedule.schedule_id} has an invalid execution record or event")
                if schedule.status != "executed" and trade is not None:
                    raise ValueError(f"trade schedule {schedule.schedule_id} cannot remain unexecuted after settlement")
            if schedule.action_type == "accept_quest":
                quest = quests_by_id.get(schedule.target_id)
                if quest is None:
                    raise ValueError(f"quest schedule {schedule.schedule_id} references an unknown quest")
                if schedule.status == "executed":
                    participation = next(
                        (
                            item for item in self.quest_participations
                            if item.quest_id == schedule.target_id
                            and item.character_id == schedule.npc_id
                        ),
                        None,
                    )
                    event = events_by_id.get(schedule.event_id)
                    if participation is None or participation.accepted_at_shijin < schedule.due_at_shijin:
                        raise ValueError(
                            f"executed quest schedule {schedule.schedule_id} has no matching participation"
                        )
                    if (
                        event is None
                        or event.event_type != "퀘스트 수락"
                        or not {schedule.npc_id, schedule.target_id}.issubset(set(event.related_entities))
                    ):
                        raise ValueError(
                            f"executed quest schedule {schedule.schedule_id} has an invalid acceptance event"
                        )
            if schedule.action_type == "travel" and schedule.target_id not in routes_by_id:
                raise ValueError(f"schedule {schedule.schedule_id} references an unknown travel route")
            if schedule.action_type in ("discover", "acquire") and schedule.target_id not in opportunities_by_id:
                raise ValueError(f"schedule {schedule.schedule_id} references an unknown opportunity")
            if schedule.action_type == "send_message":
                if schedule.target_id not in message_ids:
                    raise ValueError(f"schedule {schedule.schedule_id} references an unknown message")
                message = next(item for item in self.npc_messages if item.message_id == schedule.target_id)
                if (
                    message.sender_id != schedule.npc_id
                    or (
                        schedule.status == "pending"
                        and message.sent_at_shijin > schedule.due_at_shijin
                    )
                ):
                    raise ValueError(f"schedule {schedule.schedule_id} does not match its message sender/time")
                if schedule.status == "executed":
                    if not message.sent:
                        raise ValueError(f"executed message schedule {schedule.schedule_id} has not sent its message")
                    execution = next(
                        (item for item in self.schedule_executions
                         if item.schedule_id == schedule.schedule_id),
                        None,
                    )
                    route = routes_by_id[message.route_id]
                    event = events_by_id.get(schedule.event_id)
                    if (
                        execution is None
                        or event is None
                        or execution.executed_at_shijin != message.sent_at_shijin
                        or execution.executed_at_shijin < schedule.due_at_shijin
                        or event.event_type != "서신 발송"
                        or event.location != route.origin_location_id
                        or event.result != "전달 대기"
                        or not {message.sender_id, message.recipient_id, message.message_id}.issubset(set(event.related_entities))
                    ):
                        raise ValueError(f"executed message schedule {schedule.schedule_id} has an invalid send event")
                if schedule.status != "executed" and message.sent:
                    raise ValueError(f"unexecuted message schedule {schedule.schedule_id} already sent its message")
            if schedule.action_type in ("travel", "discover", "acquire", "marry") and schedule.result_id is None:
                raise ValueError(f"schedule {schedule.schedule_id} requires a result_id")
            if schedule.action_type == "marry":
                if schedule.npc_id == schedule.target_id or schedule.target_id not in npc_id_set:
                    raise ValueError(f"marriage schedule {schedule.schedule_id} has an invalid partner")
                matches = [
                    (family, marriage)
                    for family in self.families
                    for marriage in family.marriages
                    if marriage.marriage_id == f"marriage:{schedule.result_id}"
                ]
                if schedule.status == "executed":
                    execution = next(
                        (item for item in self.schedule_executions
                         if item.schedule_id == schedule.schedule_id),
                        None,
                    )
                    event = events_by_id.get(schedule.event_id)
                    if (
                        len(matches) != 1
                        or execution is None
                        or execution.result != "혼인 성립"
                        or set(matches[0][1].partner_ids) != {schedule.npc_id, schedule.target_id}
                        or matches[0][1].married_at_shijin != execution.executed_at_shijin
                        or matches[0][1].event_id != schedule.event_id
                        or event is None
                        or event.event_type != "혼인"
                        or event.result != "혼인 성립"
                        or not {schedule.npc_id, schedule.target_id}.issubset(set(event.related_entities))
                    ):
                        raise ValueError(f"executed marriage schedule {schedule.schedule_id} has an invalid marriage record or event")
                elif matches:
                    raise ValueError(f"unexecuted marriage schedule {schedule.schedule_id} already has a marriage record")
            if schedule.status == "executed" and schedule.event_id not in event_ids_set:
                raise ValueError(f"executed schedule {schedule.schedule_id} has no event")
            if schedule.status != "executed" and schedule.event_id in event_ids_set:
                raise ValueError(f"unexecuted schedule {schedule.schedule_id} already has an event")

        for execution in self.schedule_executions:
            if execution.executed_at_shijin > self.world_tick_shijin:
                raise ValueError(f"execution {execution.execution_id} is ahead of the world clock")
            schedule = schedules_by_id.get(execution.schedule_id)
            if execution.npc_id not in npc_ids or execution.event_id not in event_ids_set:
                raise ValueError(f"execution {execution.execution_id} references an unknown NPC or event")
            if schedule is not None:
                if execution.npc_id != schedule.npc_id or execution.event_id != schedule.event_id:
                    raise ValueError(f"execution {execution.execution_id} does not match its schedule actor/event")
                if execution.execution_id != schedule.execution_id or execution.executed_at_shijin < schedule.due_at_shijin:
                    raise ValueError(f"execution {execution.execution_id} does not match its schedule ID/time")
                if schedule.status != "executed":
                    raise ValueError(f"execution {execution.execution_id} exists for a non-executed schedule")

        for schedule in self.npc_schedules:
            matching = [item for item in self.schedule_executions if item.schedule_id == schedule.schedule_id]
            if schedule.status == "executed" and len(matching) != 1:
                raise ValueError(f"executed schedule {schedule.schedule_id} must have exactly one execution record")
            if schedule.status != "executed" and matching:
                raise ValueError(f"pending or cancelled schedule {schedule.schedule_id} cannot have an execution record")
            if schedule.status == "executed" and schedule.action_type == "travel":
                travel = next(
                    (item for item in self.npc_travels if item.travel_id == schedule.result_id),
                    None,
                )
                if travel is None:
                    raise ValueError(f"executed travel schedule {schedule.schedule_id} has no travel record")
                execution = next(
                    item for item in self.schedule_executions
                    if item.schedule_id == schedule.schedule_id
                )
                route = routes_by_id[schedule.target_id]
                event = events_by_id[schedule.event_id]
                if (
                    travel.npc_id != schedule.npc_id
                    or travel.route_id != schedule.target_id
                    or travel.started_at_shijin != execution.executed_at_shijin
                    or event.event_type != "NPC 이동 시작"
                    or event.location != route.origin_location_id
                    or event.result != "이동중"
                    or not {schedule.npc_id, route.route_id}.issubset(set(event.related_entities))
                ):
                    raise ValueError(f"executed travel schedule {schedule.schedule_id} has an invalid travel event or record")
            if schedule.status == "executed" and schedule.action_type == "discover":
                opportunity = opportunities_by_id[schedule.target_id]
                discovery = next(
                    (item for item in opportunity.discoveries if item.discovery_id == schedule.result_id),
                    None,
                )
                execution = next(
                    item for item in self.schedule_executions
                    if item.schedule_id == schedule.schedule_id
                )
                event = events_by_id[schedule.event_id]
                if (
                    discovery is None
                    or discovery.character_id != schedule.npc_id
                    or discovery.discovered_at_shijin != execution.executed_at_shijin
                    or discovery.event_id != schedule.event_id
                    or event.event_type != "기연 발견"
                    or event.location != opportunity.location_id
                    or event.result != "발견"
                    or not {schedule.npc_id, opportunity.opportunity_id}.issubset(set(event.related_entities))
                ):
                    raise ValueError(f"executed discovery schedule {schedule.schedule_id} has an invalid discovery event or record")
            if schedule.status == "executed" and schedule.action_type == "acquire":
                opportunity = opportunities_by_id[schedule.target_id]
                acquisition = opportunity.acquisition
                execution = next(
                    item for item in self.schedule_executions
                    if item.schedule_id == schedule.schedule_id
                )
                event = events_by_id[schedule.event_id]
                if (
                    acquisition is None
                    or acquisition.acquisition_id != schedule.result_id
                    or acquisition.character_id != schedule.npc_id
                    or acquisition.acquired_at_shijin != execution.executed_at_shijin
                    or acquisition.event_id != schedule.event_id
                    or event.event_type != "기연 획득"
                    or event.location != opportunity.location_id
                    or event.result != "획득"
                    or not {schedule.npc_id, opportunity.opportunity_id}.issubset(set(event.related_entities))
                ):
                    raise ValueError(f"executed acquisition schedule {schedule.schedule_id} has an invalid acquisition event or record")

        for opportunity in self.opportunities:
            discovery_character_ids = [
                discovery.character_id for discovery in opportunity.discoveries
            ]
            if len(discovery_character_ids) != len(set(discovery_character_ids)):
                raise ValueError(f"opportunity {opportunity.opportunity_id} has duplicate discoverers")
            for discovery in opportunity.discoveries:
                if discovery.discovered_at_shijin > self.world_tick_shijin:
                    raise ValueError(f"opportunity {opportunity.opportunity_id} has a discovery ahead of the world clock")
                if discovery.discovered_at_shijin < opportunity.available_from_shijin:
                    raise ValueError(f"opportunity {opportunity.opportunity_id} has a discovery before availability")
                if opportunity.expires_at_shijin is not None and discovery.discovered_at_shijin >= opportunity.expires_at_shijin:
                    raise ValueError(f"opportunity {opportunity.opportunity_id} has a discovery after expiry")
            if opportunity.acquisition is not None:
                acquired_at = opportunity.acquisition.acquired_at_shijin
                if acquired_at > self.world_tick_shijin:
                    raise ValueError(f"opportunity {opportunity.opportunity_id} has an acquisition ahead of the world clock")
                if acquired_at < opportunity.available_from_shijin:
                    raise ValueError(f"opportunity {opportunity.opportunity_id} has an acquisition before availability")
                if opportunity.expires_at_shijin is not None and acquired_at >= opportunity.expires_at_shijin:
                    raise ValueError(f"opportunity {opportunity.opportunity_id} has an acquisition after expiry")
            if any(discovery.character_id not in character_by_id for discovery in opportunity.discoveries):
                raise ValueError(f"opportunity {opportunity.opportunity_id} has a discovery by an unknown character")
            if any(discovery.event_id not in event_ids_set for discovery in opportunity.discoveries):
                raise ValueError(f"opportunity {opportunity.opportunity_id} has a discovery without an event")
            if opportunity.acquisition is not None:
                if opportunity.acquisition.character_id not in character_by_id:
                    raise ValueError(f"opportunity {opportunity.opportunity_id} has an acquisition by an unknown character")
                if opportunity.acquisition.event_id not in event_ids_set:
                    raise ValueError(f"opportunity {opportunity.opportunity_id} has an acquisition without an event")
                acquired_with_direct_discovery = any(
                    discovery.character_id == opportunity.acquisition.character_id
                    for discovery in opportunity.discoveries
                )
                acquired_with_public_information = any(
                    info.subject_id == opportunity.opportunity_id
                    and info.visibility == "공개"
                    and opportunity.acquisition.character_id in info.known_by
                    for info in self.information
                )
                if not (acquired_with_direct_discovery or acquired_with_public_information):
                    raise ValueError(
                        f"opportunity {opportunity.opportunity_id} acquisition requires "
                        "a discovery or received public information"
                    )

        return self


    @model_validator(mode="after")
    def validate_death_records(self) -> "GameState":
        all_characters = ([self.player] if self.player is not None else []) + self.npcs
        characters = {character.character_id: character for character in all_characters}
        npc_ids = {character.character_id for character in self.npcs}
        event_by_id = {event.event_id: event for event in self.events}
        death_ids = [death.death_id for death in self.deaths]
        deceased_ids = [death.character_id for death in self.deaths]
        death_event_ids = [death.event_id for death in self.deaths]
        if len(death_ids) != len(set(death_ids)):
            raise ValueError("duplicate NPC death ID")
        if len(deceased_ids) != len(set(deceased_ids)):
            raise ValueError("duplicate NPC death record for character")
        if len(death_event_ids) != len(set(death_event_ids)):
            raise ValueError("duplicate NPC death event reference")
        deaths_by_character = {death.character_id: death for death in self.deaths}
        active_travel_npc_ids = {
            travel.npc_id for travel in self.npc_travels if travel.status == "이동중"
        }
        for death in self.deaths:
            if death.character_id in npc_ids and death.character_id in active_travel_npc_ids:
                raise ValueError(f"deceased NPC {death.character_id} cannot have active travel")
            character = characters.get(death.character_id)
            event = event_by_id.get(death.event_id)
            if character is None:
                raise ValueError(f"death {death.death_id} references an unknown character")
            if not isinstance(character.life_status, dict) or character.life_status.get("status") != "사망":
                raise ValueError(f"death {death.death_id} is not reflected in character life status")
            if (
                character.life_status.get("cause") != death.cause
                or character.life_status.get("died_at_shijin") != death.occurred_at_shijin
                or character.life_status.get("event_id") != death.event_id
                or character.hp != 0
            ):
                raise ValueError(f"death {death.death_id} has inconsistent NPC death state")
            if death.occurred_at_shijin > self.world_tick_shijin:
                raise ValueError(f"death {death.death_id} is ahead of the world clock")
            if (
                event is None
                or event.event_type != "사망"
                or event.result != death.cause
                or death.character_id not in event.related_entities
                or event.occurred_at != format_world_datetime(death.occurred_at_shijin)
                or event.location != _location_id_for_validation(character.location)
            ):
                raise ValueError(f"death {death.death_id} has an invalid death event")
            if death.inherited_by is not None:
                if self.player is not None and death.character_id == self.player.character_id:
                    raise ValueError("player death cannot trigger automatic inheritance")
                heir = characters.get(death.inherited_by)
                eligible_family_members = {
                    member_id
                    for family in self.families
                    if death.character_id in family.member_ids
                    for member_id in family.member_ids
                }
                if (
                    heir is None
                    or heir.hp == 0
                    or death.inherited_by not in eligible_family_members
                ):
                    raise ValueError(f"death {death.death_id} has an invalid inheritance recipient")
        for character in all_characters:
            if (
                isinstance(character.life_status, dict)
                and character.life_status.get("status") == "사망"
                and character.character_id not in deaths_by_character
            ):
                raise ValueError(f"character {character.character_id} has death status without a death record")
        return self


class SaveRecord(CanonicalModel):
    """Save metadata and the unified state snapshot described by the save schema."""

    save_id: str = Field(min_length=1)
    save_version: StrictInt
    created_at: str = Field(min_length=1)
    in_game_datetime: str = Field(min_length=1)
    parent_save_id: str | None = Field(default=None, min_length=1)
    rule_version: str = Field(min_length=1)
    world_version: str = Field(min_length=1)
    rules_hash: str | None = Field(default=None, min_length=1)
    validator_version: str | None = Field(default=None, min_length=1)
    validation_execution_id: str | None = Field(default=None, min_length=1)
    last_validated_at: str | None = Field(default=None, min_length=1)
    validation_result: Literal[
        "미검증", "미연결", "검증 대기", "검증 통과", "검증 거부", "롤백 완료"
    ]
    rollback_save_id: str | None = Field(default=None, min_length=1)
    change_summary: Any = None
    state: GameState

    @model_validator(mode="after")
    def validate_validation_metadata(self) -> "SaveRecord":
        expected_datetime = format_world_datetime(self.state.world_tick_shijin)
        if self.in_game_datetime != expected_datetime:
            raise ValueError("save in_game_datetime must match the state world clock")
        if "last_known_shijin" in self.state.world_state:
            last_known_tick = self.state.world_state["last_known_shijin"]
            if (
                isinstance(last_known_tick, bool)
                or not isinstance(last_known_tick, int)
                or last_known_tick != self.state.world_tick_shijin
            ):
                raise ValueError("save last_known_shijin must match the state world clock")
        if (
            "last_known_datetime" in self.state.world_state
            and self.state.world_state["last_known_datetime"] != expected_datetime
        ):
            raise ValueError("save last_known_datetime must match the state world clock")
        if self.parent_save_id == self.save_id:
            raise ValueError("save cannot be its own parent")
        if self.rollback_save_id == self.save_id:
            raise ValueError("save cannot roll back to itself")
        if self.validation_result == "롤백 완료" and self.rollback_save_id is None:
            raise ValueError("completed rollback requires rollback_save_id")
        if self.validation_result in ("검증 통과", "검증 거부", "롤백 완료"):
            required = {
                "rules_hash": self.rules_hash,
                "validator_version": self.validator_version,
                "validation_execution_id": self.validation_execution_id,
                "last_validated_at": self.last_validated_at,
            }
            missing = [name for name, value in required.items() if value is None]
            if missing:
                raise ValueError(
                    f"validator result requires metadata: {', '.join(missing)}"
                )
        return self


__all__ = [
    "CharacterRecord",
    "CurrencyTransactionRecord",
    "TradeRecord",
    "TradeOfferRecord",
    "CombatEncounterRecord",
    "CombatActionRecord",
    "EventRecord",
    "GameState",
    "ItemRecord",
    "RewardDefinitionRecord",
    "MartialArtRecord",
    "TechniqueRecord",
    "WeaponAffinityRecord",
    "QuestRecord",
    "QuestParticipationRecord",
    "QuestRewardClaimRecord",
    "QuestItemRewardClaimRecord",
    "RelationshipRecord",
    "SaveRecord",
]
