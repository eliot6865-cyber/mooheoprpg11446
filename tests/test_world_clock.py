from datetime import datetime

import pytest

from app.domain.models import CharacterRecord, GameState, InjuryRecord, QuestRecord
from app.domain.npc_models import NpcScheduleRecord, OpportunityRecord
from app.services.quests import accept_quest
from app.services.world_clock import (
    advance_world_time_on_canonical_calendar,
    calendar_datetime_for_tick,
    format_world_datetime,
    shijin_for_hour,
)


def test_canonical_start_and_two_hour_shijin_boundaries():
    assert calendar_datetime_for_tick(0) == datetime(900, 1, 1, 23, 0)
    assert format_world_datetime(0) == "서기 900년 1월 1일 자시"
    assert calendar_datetime_for_tick(1) == datetime(900, 1, 2, 1, 0)
    assert format_world_datetime(1) == "서기 900년 1월 2일 축시"
    assert format_world_datetime(12) == "서기 900년 1월 2일 자시"


@pytest.mark.parametrize(
    ("hour", "expected"),
    [
        (23, "자시"), (0, "자시"), (1, "축시"), (2, "축시"),
        (3, "인시"), (5, "묘시"), (7, "진시"), (9, "사시"),
        (11, "오시"), (13, "미시"), (15, "신시"), (17, "유시"),
        (19, "술시"), (21, "해시"),
    ],
)
def test_shijin_name_matches_canonical_two_hour_ranges(hour, expected):
    assert shijin_for_hour(hour) == expected


@pytest.mark.parametrize("bad", [True, -1, 1.5, "1"])
def test_world_clock_rejects_invalid_ticks(bad):
    with pytest.raises(ValueError):
        calendar_datetime_for_tick(bad)


def test_world_time_advance_generates_canonical_timestamps_and_persists_last_clock():
    state = GameState(world_state={"weather": "맑음"})
    updated = advance_world_time_on_canonical_calendar(
        state,
        elapsed_shijin=2,
        world_preconditions_by_tick={},
    )
    assert updated.world_tick_shijin == 2
    assert updated.world_state["weather"] == "맑음"
    assert updated.world_state["last_known_datetime"] == "서기 900년 1월 2일 인시"
    assert updated.world_state["last_known_shijin"] == 2


def test_world_clock_applies_only_explicit_active_injury_hp_mp_effects():
    state = GameState(
        player=CharacterRecord(
            character_id="player",
            name="주인공",
            hp=10,
            max_hp=20,
            mp=8,
            max_mp=10,
            injuries=[
                {
                    "injury_id": "bleeding",
                    "name": "출혈성 몸통 부상",
                    "severity": "중상",
                    "body_part": "몸통",
                    "effects": {"hp_per_shijin": -3, "mp_per_shijin": -1},
                    "status": "진행중",
                },
                {
                    "injury_id": "recovered-injury",
                    "name": "회복한 부상",
                    "severity": "경미",
                    "effects": {"hp_per_shijin": -8},
                    "status": "회복",
                },
            ],
        ),
    )
    updated = advance_world_time_on_canonical_calendar(
        state,
        elapsed_shijin=2,
        world_preconditions_by_tick={},
    )
    assert updated.player.hp == 4
    assert updated.player.mp == 6
    assert updated.player.injuries[0]["status"] == "진행중"
    assert updated.player.injuries[1]["status"] == "회복"
    events = [event for event in updated.events if event.event_type == "부상 효과"]
    assert len(events) == 2
    assert events[0].conditions["hp_delta"] == -3
    assert events[0].conditions["mp_delta"] == -1
    assert events[1].occurred_at == "서기 900년 1월 2일 인시"


def test_world_clock_applies_injury_effects_between_shijin_before_later_npc_actions():
    npc = CharacterRecord(
        character_id="npc-injured",
        name="부상당한 NPC",
        location="place-a",
        hp=1,
        max_hp=1,
        injuries=[{
            "injury_id": "ongoing-bleeding",
            "name": "출혈",
            "severity": "중상",
            "body_part": "몸통",
            "effects": {"hp_per_shijin": -1},
            "status": "진행중",
            "occurred_at_shijin": 0,
        }],
    )
    opportunity = OpportunityRecord(
        opportunity_id="opportunity-at-place-a",
        location_id="place-a",
        available_from_shijin=2,
        precondition_key="opportunity_open",
    )
    schedule = NpcScheduleRecord(
        schedule_id="npc-discovery-at-tick-two",
        npc_id=npc.character_id,
        due_at_shijin=2,
        action_type="discover",
        target_id=opportunity.opportunity_id,
        precondition_key="opportunity_open",
        execution_id="npc-discovery-execution",
        event_id="npc-discovery-event",
        result_id="npc-discovery-result",
    )
    state = GameState(
        npcs=[npc],
        opportunities=[opportunity],
        npc_schedules=[schedule],
    )

    updated = advance_world_time_on_canonical_calendar(
        state,
        elapsed_shijin=2,
        world_preconditions_by_tick={2: {"opportunity_open": True}},
    )

    assert updated.npcs[0].hp == 0
    assert updated.opportunities[0].discoveries == []
    assert updated.npc_schedules[0].status == "pending"
    injury_events = [event for event in updated.events if event.event_type == "부상 효과"]
    assert [event.occurred_at for event in injury_events] == [
        "서기 900년 1월 2일 축시",
        "서기 900년 1월 2일 인시",
    ]


@pytest.mark.parametrize("bad_effect", [1, 1.5, True, "1"])
def test_injury_model_rejects_positive_or_noninteger_injury_tick_effects(bad_effect):
    with pytest.raises(ValueError, match="non-positive integer"):
        CharacterRecord(
            character_id="player",
            name="주인공",
            hp=10,
            max_hp=20,
            injuries=[{
                "injury_id": "invalid-injury",
                "name": "잘못된 부상 효과",
                "severity": "경미",
                "effects": {"hp_per_shijin": bad_effect},
            }],
        )


def test_zero_elapsed_world_clock_does_not_mutate_state():
    state = GameState(world_state={"weather": "맑음"})
    assert advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=0, world_preconditions_by_tick={}
    ) == state


@pytest.mark.parametrize(
    "preconditions",
    [
        {True: {"ready": True}},
        {0: {"ready": True}},
        {1: {"ready": 1}},
        {1: {"": True}},
        {1: ["ready"]},
    ],
)
def test_world_time_rejects_malformed_or_out_of_range_preconditions(preconditions):
    with pytest.raises(ValueError):
        advance_world_time_on_canonical_calendar(
            GameState(), elapsed_shijin=1, world_preconditions_by_tick=preconditions
        )


def test_world_time_rejects_preconditions_outside_requested_advance():
    with pytest.raises(ValueError, match="within the requested time advance"):
        advance_world_time_on_canonical_calendar(
            GameState(world_tick_shijin=4),
            elapsed_shijin=2,
            world_preconditions_by_tick={7: {"npc_ready": True}},
        )



def test_canonical_world_clock_advances_character_age_and_records_birthday():
    state = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공", age=0, birth_tick=0,
        ),
        world_tick_shijin=4379,
    )
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert updated.player.age == 1
    assert any(
        event.event_type == "생일"
        and event.related_entities == ["player"]
        and event.result == "주인공 1세"
        for event in updated.events
    )


def test_world_clock_decrements_shijin_status_duration_and_records_expiry():
    state = GameState(
        player=CharacterRecord(
            character_id="player",
            name="주인공",
            status_conditions=[
                {
                    "condition_id": "poison-short",
                    "name": "단기 독",
                    "duration_unit": "시진",
                    "remaining_duration": 1,
                },
                {
                    "condition_id": "poison-long",
                    "name": "장기 독",
                    "duration_unit": "시진",
                    "remaining_duration": 3,
                },
                {
                    "condition_id": "unknown-duration",
                    "name": "지속 미확인 상태",
                },
            ],
        ),
    )
    updated = advance_world_time_on_canonical_calendar(
        state,
        elapsed_shijin=2,
        world_preconditions_by_tick={},
    )
    assert [item["condition_id"] for item in updated.player.status_conditions] == [
        "poison-long", "unknown-duration"
    ]
    assert updated.player.status_conditions[0]["remaining_duration"] == 1
    expiry = [event for event in updated.events if event.event_type == "상태 이상 만료"]
    assert len(expiry) == 1
    assert expiry[0].conditions["expired_at_shijin"] == 1
    assert expiry[0].occurred_at == "서기 900년 1월 2일 축시"


def test_world_clock_does_not_expire_permanent_or_combat_round_conditions():
    state = GameState(
        player=CharacterRecord(
            character_id="player",
            name="주인공",
            status_conditions=[
                {
                    "condition_id": "permanent",
                    "name": "영구 상태",
                    "duration_unit": "영구",
                },
                {
                    "condition_id": "rounds",
                    "name": "전투 지속 상태",
                    "duration_unit": "전투 라운드",
                    "remaining_duration": 2,
                },
            ],
        ),
    )
    updated = advance_world_time_on_canonical_calendar(
        state,
        elapsed_shijin=4,
        world_preconditions_by_tick={},
    )
    assert updated.player.status_conditions == state.player.status_conditions
    assert not any(event.event_type == "상태 이상 만료" for event in updated.events)


def test_world_clock_applies_only_explicit_hp_mp_per_shijin_status_effects():
    state = GameState(
        player=CharacterRecord(
            character_id="player",
            name="주인공",
            hp=10,
            max_hp=20,
            mp=8,
            max_mp=10,
            status_conditions=[{
                "condition_id": "poison",
                "name": "독",
                "duration_unit": "시진",
                "remaining_duration": 3,
                "effects": {"hp_per_shijin": -3, "mp_per_shijin": 2},
            }],
        ),
    )
    updated = advance_world_time_on_canonical_calendar(
        state,
        elapsed_shijin=2,
        world_preconditions_by_tick={},
    )
    assert updated.player.hp == 4
    assert updated.player.mp == 10
    assert updated.player.status_conditions[0]["remaining_duration"] == 1
    effect_events = [event for event in updated.events if event.event_type == "상태 이상 효과"]
    assert len(effect_events) == 2
    assert effect_events[0].conditions["hp_delta"] == -3
    assert effect_events[0].conditions["mp_delta"] == 2
    assert effect_events[1].conditions["mp_delta"] == 0  # MP already reached max_mp on the first tick


def test_world_clock_applies_last_effect_tick_before_status_expiry():
    state = GameState(
        player=CharacterRecord(
            character_id="player",
            name="주인공",
            hp=5,
            max_hp=10,
            status_conditions=[{
                "condition_id": "bleed",
                "name": "출혈",
                "duration_unit": "시진",
                "remaining_duration": 1,
                "effects": {"hp_per_shijin": -8},
            }],
        ),
    )
    updated = advance_world_time_on_canonical_calendar(
        state,
        elapsed_shijin=1,
        world_preconditions_by_tick={},
    )
    assert updated.player.hp == 0
    assert updated.player.status_conditions == []
    assert [event.event_type for event in updated.events] == ["상태 이상 효과", "상태 이상 만료"]
    assert updated.player.life_status is None



def test_combat_injury_bleeding_applies_per_shijin_and_stops_after_recovery():
    from app.services.injury_adjudication import adjudicate_combat_injury

    character = CharacterRecord(
        character_id="player",
        name="주인공",
        hp=10,
        max_hp=100,
    )
    injured, injury_event = adjudicate_combat_injury(
        character,
        damage=30,
        critical=False,
        injury_roll=1,
        body_part_roll=50,
        action_id="bleeding-hit",
        combat_event_id="bleeding-combat",
        occurred_at=format_world_datetime(0),
        occurred_at_shijin=0,
        location="양주",
        attacker_id="attacker",
        attacker_name="공격자",
    )
    assert injured.injuries[0]["effects"]["complication"] == "출혈"
    assert injured.injuries[0]["effects"]["hp_per_shijin"] == -1
    state = GameState(player=injured, events=[injury_event], world_tick_shijin=0)

    advanced = advance_world_time_on_canonical_calendar(
        state,
        elapsed_shijin=2,
        world_preconditions_by_tick={},
    )
    assert advanced.player.hp == 8
    assert len([event for event in advanced.events if event.event_type == "부상 효과"]) == 2

    recovered_player = advanced.player.model_copy(update={
        "injuries": [
            {**advanced.player.injuries[0], "status": "회복"},
        ],
    })
    recovered_state = GameState.model_validate({
        **advanced.model_dump(),
        "player": recovered_player.model_dump(),
    })
    after_recovery = advance_world_time_on_canonical_calendar(
        recovered_state,
        elapsed_shijin=2,
        world_preconditions_by_tick={},
    )
    assert after_recovery.player.hp == 8
    assert len([event for event in after_recovery.events if event.event_type == "부상 효과"]) == 2


def test_critical_organ_damage_can_reduce_hp_to_zero_without_declaring_death():
    from app.services.injury_adjudication import adjudicate_combat_injury

    character = CharacterRecord(
        character_id="player",
        name="주인공",
        hp=1,
        max_hp=100,
    )
    injured, event = adjudicate_combat_injury(
        character,
        damage=60,
        critical=True,
        injury_roll=1,
        body_part_roll=20,
        action_id="organ-hit",
        combat_event_id="organ-combat",
        occurred_at=format_world_datetime(0),
        occurred_at_shijin=0,
        location="양주",
        attacker_id="attacker",
        attacker_name="공격자",
    )
    assert injured.injuries[0]["effects"]["complication"] == "장기 손상"
    assert injured.injuries[0]["effects"]["hp_per_shijin"] == -3
    state = GameState(player=injured, events=[event], world_tick_shijin=0)
    advanced = advance_world_time_on_canonical_calendar(
        state,
        elapsed_shijin=1,
        world_preconditions_by_tick={},
    )
    assert advanced.player.hp == 0
    assert advanced.player.life_status is None
    assert advanced.player.injuries[0]["status"] == "진행중"



def test_canonical_world_clock_automatically_expires_overdue_quest_participation():
    state = GameState(
        player=CharacterRecord(character_id="player", name="주인공"),
        quests=[QuestRecord(
            quest_id="clock-deadline-quest",
            acceptance_mode="협력",
            deadline=1,
            status="모집중",
        )],
    )
    accepted = accept_quest(
        state,
        quest_id="clock-deadline-quest",
        character_id="player",
        current_shijin=0,
    )
    updated = advance_world_time_on_canonical_calendar(
        accepted,
        elapsed_shijin=1,
        world_preconditions_by_tick={},
    )
    assert updated.world_tick_shijin == 1
    assert updated.quest_participations[0].status == "실패"
    assert updated.events[-1].event_type == "퀘스트 참여 결과"
    assert updated.events[-1].result == "기한 만료"
    assert updated.events[-1].occurred_at == "서기 900년 1월 2일 축시"

def test_untreated_complication_worsens_by_severity_interval_and_records_each_transition():
    state = GameState(
        player=CharacterRecord(
            character_id="player",
            name="주인공",
            hp=100,
            max_hp=100,
            injuries=[{
                "injury_id": "bleeding-arm",
                "name": "출혈성 팔 부상",
                "severity": "경미",
                "body_part": "왼팔",
                "effects": {"complication": "출혈"},
                "status": "진행중",
                "occurred_at_shijin": 0,
            }],
        ),
        world_tick_shijin=0,
    )
    before_first_worsening = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=11, world_preconditions_by_tick={},
    )
    assert before_first_worsening.player.injuries[0]["severity"] == "경미"
    assert before_first_worsening.player.injuries[0]["last_worsened_at_shijin"] is None
    first = advance_world_time_on_canonical_calendar(
        before_first_worsening, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert first.player.injuries[0]["severity"] == "중상"
    assert first.player.injuries[0]["last_worsened_at_shijin"] == 12
    assert first.player.injuries[0]["effects"]["hp_per_shijin"] == -1
    assert first.player.injuries[0]["effects"]["stat_penalties"] == {"STR": 2}
    second = advance_world_time_on_canonical_calendar(
        first, elapsed_shijin=8, world_preconditions_by_tick={},
    )
    assert second.player.injuries[0]["severity"] == "중증"
    assert second.player.injuries[0]["last_worsened_at_shijin"] == 20
    assert second.player.injuries[0]["incapacitated"] is False
    assert second.player.injuries[0]["effects"]["hp_per_shijin"] == -2
    third = advance_world_time_on_canonical_calendar(
        second, elapsed_shijin=4, world_preconditions_by_tick={},
    )
    assert third.player.injuries[0]["severity"] == "위중"
    assert third.player.injuries[0]["last_worsened_at_shijin"] == 24
    assert third.player.injuries[0]["incapacitated"] is True
    assert third.player.injuries[0]["effects"]["hp_per_shijin"] == -3
    assert third.player.injuries[0]["effects"]["stat_penalties"] == {"STR": 4}
    worsening_events = [event for event in third.events if event.event_type == "부상 악화"]
    assert len(worsening_events) == 3
    assert [event.conditions["severity_after"] for event in worsening_events] == ["중상", "중증", "위중"]


def test_internal_and_organ_complications_use_slower_worsening_intervals():
    internal = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공", hp=100, max_hp=100,
            injuries=[{
                "injury_id": "internal",
                "name": "내상",
                "severity": "경미",
                "effects": {"complication": "내상"},
                "status": "진행중",
                "occurred_at_shijin": 0,
            }],
        ),
        world_tick_shijin=0,
    )
    internal = advance_world_time_on_canonical_calendar(
        internal, elapsed_shijin=17, world_preconditions_by_tick={},
    )
    assert internal.player.injuries[0]["severity"] == "경미"
    internal = advance_world_time_on_canonical_calendar(
        internal, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert internal.player.injuries[0]["severity"] == "중상"

    organ = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공", hp=100, max_hp=100,
            injuries=[{
                "injury_id": "organ",
                "name": "장기 손상",
                "severity": "경미",
                "effects": {"complication": "장기 손상"},
                "status": "진행중",
                "occurred_at_shijin": 0,
            }],
        ),
        world_tick_shijin=0,
    )
    organ = advance_world_time_on_canonical_calendar(
        organ, elapsed_shijin=23, world_preconditions_by_tick={},
    )
    assert organ.player.injuries[0]["severity"] == "경미"
    organ = advance_world_time_on_canonical_calendar(
        organ, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert organ.player.injuries[0]["severity"] == "중상"


def test_treatment_in_progress_pauses_complication_worsening():
    state = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공", hp=100, max_hp=100,
            injuries=[{
                "injury_id": "treated-bleeding",
                "name": "치료 중인 출혈",
                "severity": "경미",
                "effects": {"complication": "출혈"},
                "status": "치료중",
                "occurred_at_shijin": 0,
            }],
        ),
        world_tick_shijin=0,
    )
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=24, world_preconditions_by_tick={},
    )
    assert updated.player.injuries[0]["severity"] == "경미"
    assert updated.player.injuries[0]["last_worsened_at_shijin"] is None
    assert not [event for event in updated.events if event.event_type == "부상 악화"]


def test_injury_worsening_timestamp_cannot_precede_injury_occurrence():
    with pytest.raises(ValueError, match="cannot precede injury occurrence"):
        InjuryRecord(
            injury_id="invalid-time",
            name="잘못된 시간",
            severity="경미",
            effects={"complication": "출혈"},
            status="진행중",
            occurred_at_shijin=10,
            last_worsened_at_shijin=9,
        )

def test_world_clock_rejects_future_injury_occurrence_or_worsening_timestamps():
    for field in ("occurred_at_shijin", "last_worsened_at_shijin"):
        injury = {
            "injury_id": f"future-{field}",
            "name": "미래 시각 부상",
            "severity": "경미",
            "effects": {"complication": "출혈"},
            "status": "진행중",
            "occurred_at_shijin": 0,
            "last_worsened_at_shijin": None,
        }
        injury[field] = 2
        state = GameState(
            player=CharacterRecord(
                character_id="player", name="주인공", hp=100, max_hp=100,
                injuries=[injury],
            ),
            world_tick_shijin=0,
        )
        with pytest.raises(ValueError, match="later than the current world tick"):
            advance_world_time_on_canonical_calendar(
                state, elapsed_shijin=1, world_preconditions_by_tick={},
            )

def test_complication_worsening_refreshes_treatment_prerequisites_without_losing_custom_conditions():
    state = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공", hp=100, max_hp=100,
            injuries=[{
                "injury_id": "organ-worsening",
                "name": "몸통 중증 부상",
                "severity": "중증",
                "body_part": "몸통",
                "effects": {
                    "complication": "내상",
                    "hp_per_shijin": -2,
                    "stat_penalties": {"DUR": 3},
                },
                "treatment_conditions": ["의원의 진찰", "내상 진찰", "기혈 안정 처치", "특별한 증거"],
                "satisfied_treatment_conditions": ["의원의 진찰", "기혈 안정 처치"],
                "status": "진행중",
                "occurred_at_shijin": 0,
            }],
        ),
        world_tick_shijin=0,
    )
    updated = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=6, world_preconditions_by_tick={},
    )
    injury = updated.player.injuries[0]
    assert injury["severity"] == "위중"
    assert injury["effects"]["complication"] == "장기 손상"
    assert injury["effects"]["hp_per_shijin"] == -3
    assert injury["effects"]["stat_penalties"] == {"DUR": 4}
    assert injury["treatment_conditions"] == [
        "의원의 진찰", "응급 처치", "장기 손상 진찰", "기혈 안정 처치", "특별한 증거",
    ]
    assert injury["satisfied_treatment_conditions"] == ["의원의 진찰", "기혈 안정 처치"]

def test_injury_created_during_world_advance_begins_upkeep_on_the_following_shijin():
    state = GameState(
        player=CharacterRecord(
            character_id="player", name="주인공", hp=100, max_hp=100,
            injuries=[{
                "injury_id": "fresh-bleeding",
                "name": "새 출혈",
                "severity": "중상",
                "body_part": "왼팔",
                "effects": {"complication": "출혈", "hp_per_shijin": -1},
                "status": "진행중",
                "occurred_at_shijin": 1,
            }],
        ),
        world_tick_shijin=0,
    )
    occurrence_tick = advance_world_time_on_canonical_calendar(
        state, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert occurrence_tick.player.hp == 100
    assert not [event for event in occurrence_tick.events if event.event_type == "부상 효과"]
    next_tick = advance_world_time_on_canonical_calendar(
        occurrence_tick, elapsed_shijin=1, world_preconditions_by_tick={},
    )
    assert next_tick.player.hp == 99
    assert len([event for event in next_tick.events if event.event_type == "부상 효과"]) == 1
