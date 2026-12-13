"""Typed NPC autonomy, travel, information, and opportunity records.

The models describe approved data contracts only. They do not generate IDs,
invent travel speeds, or execute schedules.
"""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator




def _validate_nonempty_id_list(value: list[str]) -> list[str]:
    if any(not item.strip() for item in value):
        raise ValueError("ID lists cannot contain blank values")
    return value


class NpcModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TravelSegmentRecord(NpcModel):
    origin_location_id: str = Field(min_length=1)
    destination_location_id: str = Field(min_length=1)
    distance_li: Decimal = Field(gt=0)
    travel_time_shijin: StrictInt = Field(ge=1)
    travel_mode: str = Field(min_length=1)

    @field_validator("distance_li", mode="before")
    @classmethod
    def reject_boolean_distance(cls, value):
        if isinstance(value, bool):
            raise ValueError("distance_li must be a finite positive distance")
        return value

    @field_validator("distance_li")
    @classmethod
    def require_finite_distance(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("distance_li must be a finite positive distance")
        return value


class TravelRouteRecord(NpcModel):
    route_id: str = Field(min_length=1)
    origin_location_id: str = Field(min_length=1)
    destination_location_id: str = Field(min_length=1)
    segments: list[TravelSegmentRecord] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_route_continuity(self) -> "TravelRouteRecord":
        if self.segments[0].origin_location_id != self.origin_location_id:
            raise ValueError("first route segment must start at route origin")
        if self.segments[-1].destination_location_id != self.destination_location_id:
            raise ValueError("last route segment must end at route destination")
        for previous, following in zip(self.segments, self.segments[1:]):
            if previous.destination_location_id != following.origin_location_id:
                raise ValueError("route segments must be geographically contiguous")
        return self

    @property
    def total_distance_li(self) -> Decimal:
        return sum((segment.distance_li for segment in self.segments), Decimal("0"))

    @property
    def total_travel_time_shijin(self) -> int:
        return sum(segment.travel_time_shijin for segment in self.segments)


class NpcTravelRecord(NpcModel):
    travel_id: str = Field(min_length=1)
    npc_id: str = Field(min_length=1)
    route_id: str = Field(min_length=1)
    started_at_shijin: StrictInt = Field(ge=0)
    elapsed_shijin: StrictInt = Field(ge=0)
    current_location_id: str = Field(min_length=1)
    distance_traveled_li: Decimal = Field(ge=0)
    status: Literal["이동중", "도착", "중단"]

    @field_validator("distance_traveled_li", mode="before")
    @classmethod
    def reject_boolean_distance(cls, value):
        if isinstance(value, bool):
            raise ValueError("distance_traveled_li must be a finite non-negative distance")
        return value

    @field_validator("distance_traveled_li")
    @classmethod
    def require_finite_distance(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("distance_traveled_li must be a finite non-negative distance")
        return value


class PlayerTravelRecord(NpcModel):
    """One player trip over a flattened, encumbrance-adjusted route path."""

    travel_id: str = Field(min_length=1)
    player_id: str = Field(min_length=1)
    route_ids: list[str] = Field(min_length=1)
    origin_location_id: str = Field(min_length=1)
    destination_location_id: str = Field(min_length=1)
    segments: list[TravelSegmentRecord] = Field(min_length=1)
    started_at_shijin: StrictInt = Field(ge=0)
    elapsed_shijin: StrictInt = Field(ge=0)
    current_location_id: str = Field(min_length=1)
    distance_traveled_li: Decimal = Field(ge=0)
    speed_multiplier: Decimal = Field(gt=0)
    status: Literal["이동중", "도착", "중단"]

    @field_validator("distance_traveled_li", "speed_multiplier", mode="before")
    @classmethod
    def reject_boolean_player_travel_decimal(cls, value):
        if isinstance(value, bool):
            raise ValueError("player travel decimal values must be finite numbers")
        return value

    @field_validator("distance_traveled_li", "speed_multiplier")
    @classmethod
    def require_finite_player_travel_decimal(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("player travel decimal values must be finite")
        return value

    @model_validator(mode="after")
    def validate_player_travel_path(self) -> "PlayerTravelRecord":
        if self.origin_location_id == self.destination_location_id:
            raise ValueError("player travel origin and destination must differ")
        if self.segments[0].origin_location_id != self.origin_location_id:
            raise ValueError("first player travel segment must start at the trip origin")
        if self.segments[-1].destination_location_id != self.destination_location_id:
            raise ValueError("last player travel segment must end at the trip destination")
        for previous, following in zip(self.segments, self.segments[1:]):
            if previous.destination_location_id != following.origin_location_id:
                raise ValueError("player travel segments must be contiguous")
        total_time = sum(segment.travel_time_shijin for segment in self.segments)
        if self.elapsed_shijin > total_time:
            raise ValueError("player travel elapsed time cannot exceed total route time")
        if self.status == "도착" and self.elapsed_shijin != total_time:
            raise ValueError("arrived player travel must complete the full route")
        if self.status == "이동중" and self.elapsed_shijin >= total_time:
            raise ValueError("active player travel must have remaining route time")
        return self


class NpcGoalRecord(NpcModel):
    """A scored, event-sourced NPC objective that can create one scheduled action."""

    goal_id: str = Field(min_length=1)
    npc_id: str = Field(min_length=1)
    goal_type: str = Field(min_length=1)
    description: str = Field(min_length=1)
    priority: StrictInt = Field(ge=1, le=100)
    urgency: StrictInt = Field(ge=0, le=100)
    created_at_shijin: StrictInt = Field(ge=0)
    due_at_shijin: StrictInt | None = Field(default=None, ge=0)
    deadline_shijin: StrictInt | None = Field(default=None, ge=0)
    quest_id: str | None = Field(default=None, min_length=1)
    action_type: Literal["travel", "discover", "acquire", "accept_quest", "trade", "send_message", "share_information", "marry", "train"]
    target_id: str = Field(min_length=1)
    precondition_key: str = Field(min_length=1)
    source_event_id: str = Field(min_length=1)
    status: Literal["활성", "계획됨", "완료"] = "활성"
    schedule_id: str | None = Field(default=None, min_length=1)
    completed_at_shijin: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_goal_state(self) -> "NpcGoalRecord":
        if self.due_at_shijin is not None and self.due_at_shijin < self.created_at_shijin:
            raise ValueError("NPC goal due time cannot precede its creation")
        if self.deadline_shijin is not None and self.deadline_shijin < self.created_at_shijin:
            raise ValueError("NPC goal deadline cannot precede its creation")
        if self.status == "활성" and (self.schedule_id is not None or self.completed_at_shijin is not None):
            raise ValueError("active NPC goal cannot already have a schedule or completion time")
        if self.status == "계획됨" and (self.schedule_id is None or self.completed_at_shijin is not None):
            raise ValueError("planned NPC goal requires a schedule and no completion time")
        if self.status == "완료" and (self.schedule_id is None or self.completed_at_shijin is None):
            raise ValueError("completed NPC goal requires a schedule and completion time")
        return self


class NpcScheduleRecord(NpcModel):
    """A one-shot scheduled NPC action; recurring instances get distinct IDs."""

    schedule_id: str = Field(min_length=1)
    npc_id: str = Field(min_length=1)
    due_at_shijin: StrictInt = Field(ge=0)
    action_type: Literal["travel", "discover", "acquire", "accept_quest", "trade", "send_message", "share_information", "marry", "train"]
    target_id: str = Field(min_length=1)
    quest_id: str | None = Field(default=None, min_length=1)
    precondition_key: str = Field(min_length=1)
    execution_id: str = Field(min_length=1)
    event_id: str = Field(min_length=1)
    result_id: str | None = Field(default=None, min_length=1)
    goal_id: str | None = Field(default=None, min_length=1)
    status: Literal["pending", "executed", "cancelled"] = "pending"


class ScheduleExecutionRecord(NpcModel):
    execution_id: str = Field(min_length=1)
    schedule_id: str = Field(min_length=1)
    npc_id: str = Field(min_length=1)
    executed_at_shijin: StrictInt = Field(ge=0)
    event_id: str = Field(min_length=1)
    result: str = Field(min_length=1)


class InformationRecord(NpcModel):
    information_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    source_event_id: str = Field(min_length=1)
    confidence: Literal["확인", "추정", "소문", "미검증"]
    visibility: Literal["공개", "비공개"]
    summary: str = Field(min_length=1)
    known_by: list[str] = Field(default_factory=list)

    @field_validator("known_by")
    @classmethod
    def validate_knower_ids(cls, value: list[str]) -> list[str]:
        validated = _validate_nonempty_id_list(value)
        if len(validated) != len(set(validated)):
            raise ValueError("information knowledge holder IDs must be unique")
        return validated


class InformationTransmissionRecord(NpcModel):
    transmission_id: str = Field(min_length=1)
    source_information_id: str = Field(min_length=1)
    resulting_information_id: str = Field(min_length=1)
    sender_id: str = Field(min_length=1)
    recipient_id: str = Field(min_length=1)
    mode: Literal["정확전달", "소문", "왜곡", "유출"]
    recipient_belief: Literal["신뢰", "의심", "보류"] = "보류"
    occurred_at_shijin: StrictInt = Field(ge=0)
    event_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_transmission(self) -> "InformationTransmissionRecord":
        if self.sender_id == self.recipient_id:
            raise ValueError("information sender and recipient must differ")
        if self.mode == "정확전달" and self.source_information_id != self.resulting_information_id:
            raise ValueError("accurate transmission must retain the original information ID")
        if self.mode != "정확전달" and self.source_information_id == self.resulting_information_id:
            raise ValueError("rumor, distortion, and leak require a distinct information ID")
        return self


class InformationTransmissionPlanRecord(NpcModel):
    plan_id: str = Field(min_length=1)
    transmission_id: str = Field(min_length=1)
    sender_id: str = Field(min_length=1)
    recipient_id: str = Field(min_length=1)
    source_information_id: str = Field(min_length=1)
    mode: Literal["정확전달", "소문", "왜곡", "유출"]
    resulting_information_id: str | None = None
    transmitted_summary: str | None = None
    recipient_belief: Literal["신뢰", "의심", "보류"] = "보류"
    created_at_shijin: StrictInt = Field(ge=0)
    plan_event_id: str = Field(min_length=1)
    transmission_event_id: str = Field(min_length=1)
    status: Literal["대기", "전달", "취소"] = "대기"

    @model_validator(mode="after")
    def validate_plan(self) -> "InformationTransmissionPlanRecord":
        if self.sender_id == self.recipient_id:
            raise ValueError("information plan sender and recipient must differ")
        if self.plan_event_id == self.transmission_event_id:
            raise ValueError("information plan and transmission events must be distinct")
        if self.mode == "정확전달":
            if self.resulting_information_id not in (None, self.source_information_id) or self.transmitted_summary is not None:
                raise ValueError("accurate information plan must retain original ID and summary")
        elif (
            not self.resulting_information_id
            or self.resulting_information_id == self.source_information_id
            or not self.transmitted_summary
        ):
            raise ValueError("rumor, distortion, and leak plans require a new information ID and summary")
        return self


class NpcMessageRecord(NpcModel):
    """A physical message carrying references to information already known by its sender."""

    message_id: str = Field(min_length=1)
    sender_id: str = Field(min_length=1)
    recipient_id: str = Field(min_length=1)
    route_id: str = Field(min_length=1)
    origin_location_id: str = Field(min_length=1)
    destination_location_id: str = Field(min_length=1)
    information_ids: list[str] = Field(min_length=1)
    sent_at_shijin: StrictInt = Field(ge=0)
    arrival_at_shijin: StrictInt = Field(ge=0)
    delivered_at_shijin: StrictInt | None = Field(default=None, ge=0)
    sent: StrictBool = False

    @field_validator("information_ids")
    @classmethod
    def validate_information_ids(cls, value: list[str]) -> list[str]:
        return _validate_nonempty_id_list(value)

    @model_validator(mode="after")
    def validate_message_timeline(self) -> "NpcMessageRecord":
        if self.sender_id == self.recipient_id:
            raise ValueError("message sender and recipient must differ")
        if self.arrival_at_shijin < self.sent_at_shijin:
            raise ValueError("message arrival cannot precede its send time")
        if self.delivered_at_shijin is not None:
            if not self.sent:
                raise ValueError("an unsent message cannot be marked delivered")
            if self.delivered_at_shijin < self.arrival_at_shijin:
                raise ValueError("message delivery cannot precede its route arrival")
        return self


class OpportunityDiscoveryRecord(NpcModel):
    discovery_id: str = Field(min_length=1)
    character_id: str = Field(min_length=1)
    discovered_at_shijin: StrictInt = Field(ge=0)
    event_id: str = Field(min_length=1)
    source: Literal["현장", "정보"]


class OpportunityAcquisitionRecord(NpcModel):
    acquisition_id: str = Field(min_length=1)
    character_id: str = Field(min_length=1)
    acquired_at_shijin: StrictInt = Field(ge=0)
    event_id: str = Field(min_length=1)


class OpportunityRecord(NpcModel):
    opportunity_id: str = Field(min_length=1)
    location_id: str = Field(min_length=1)
    available_from_shijin: StrictInt = Field(ge=0)
    expires_at_shijin: StrictInt | None = Field(default=None, ge=0)
    precondition_key: str = Field(min_length=1)
    discoveries: list[OpportunityDiscoveryRecord] = Field(default_factory=list)
    acquisition: OpportunityAcquisitionRecord | None = None
    reward_definition_ids: list[str] = Field(default_factory=list)

    @field_validator("reward_definition_ids")
    @classmethod
    def validate_reward_definition_ids(cls, value: list[str]) -> list[str]:
        validated = _validate_nonempty_id_list(value)
        if len(validated) != len(set(validated)):
            raise ValueError("opportunity reward definition IDs must be unique")
        return validated

    @model_validator(mode="after")
    def validate_deadline(self) -> "OpportunityRecord":
        if self.expires_at_shijin is not None and self.expires_at_shijin <= self.available_from_shijin:
            raise ValueError("opportunity expiry must be after its availability")
        return self


def calculate_travel_progress(
    route: TravelRouteRecord,
    elapsed_shijin: int,
) -> tuple[str, Decimal, Literal["이동중", "도착"]]:
    """Derive the last reached location and distance from elapsed route time."""
    if isinstance(elapsed_shijin, bool) or not isinstance(elapsed_shijin, int) or elapsed_shijin < 0:
        raise ValueError("elapsed_shijin must be a non-negative integer")
    if elapsed_shijin > route.total_travel_time_shijin:
        raise ValueError("elapsed travel time exceeds the route duration")

    remaining = elapsed_shijin
    distance = Decimal("0")
    current_location = route.origin_location_id

    for segment in route.segments:
        if remaining >= segment.travel_time_shijin:
            remaining -= segment.travel_time_shijin
            distance += segment.distance_li
            current_location = segment.destination_location_id
            continue
        if remaining > 0:
            distance += (
                segment.distance_li
                * Decimal(remaining)
                / Decimal(segment.travel_time_shijin)
            )
        break

    status: Literal["이동중", "도착"] = (
        "도착" if elapsed_shijin == route.total_travel_time_shijin else "이동중"
    )
    return current_location, distance, status


def schedule_precondition_is_met(
    schedule: NpcScheduleRecord,
    world_preconditions: dict[str, bool],
) -> bool:
    """A scheduled NPC action runs only when its named world condition is true."""
    return world_preconditions.get(schedule.precondition_key) is True


__all__ = [
    "InformationRecord",
    "InformationTransmissionPlanRecord",
    "InformationTransmissionRecord",
    "NpcGoalRecord",
    "NpcMessageRecord",
    "NpcScheduleRecord",
    "NpcTravelRecord",
    "OpportunityAcquisitionRecord",
    "OpportunityDiscoveryRecord",
    "OpportunityRecord",
    "ScheduleExecutionRecord",
    "TravelRouteRecord",
    "TravelSegmentRecord",
    "calculate_travel_progress",
    "schedule_precondition_is_met",
]
