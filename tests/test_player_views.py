import pytest

from app.domain.models import (
    CharacterRecord,
    WeaponAffinityRecord,
    EventRecord,
    GameState,
    InformationRecord,
    ItemRecord,
    QuestParticipationRecord,
    QuestRecord,
    RelationshipRecord,
    MartialArtRecord,
    TechniqueRecord,
)
from app.domain.life_models import DeathRecord
from app.domain.npc_models import NpcMessageRecord, TravelRouteRecord, TravelSegmentRecord
from app.domain.calendar import format_world_datetime
from app.services.life import record_player_death
from app.services.player_views import (
    get_player_dashboard,
    get_player_character_sheet,
    get_player_combat_history,
    get_player_economy,
    get_player_family_history,
    get_player_inventory,
    get_player_known_information,
    get_player_messages,
    get_player_public_rumors,
    get_player_quest_board,
    get_player_quest_journal,
    get_player_read_model,
    get_player_relationships,
)


def base_state():
    return GameState(
        player=CharacterRecord(
            character_id="player", name="주인공", currency_wen=1200,
            location="장안", core_stats={"STR": 20, "AGI": 30, "STA": 40, "DUR": 50, "SENSE": 60},
        ),
        npcs=[
            CharacterRecord(character_id="npc", name="NPC"),
            CharacterRecord(character_id="npc2", name="다른 NPC"),
        ],
    )


def test_character_sheet_resolves_location_id_for_legacy_place_dict():
    state = base_state()
    player = state.player.model_copy(update={
        "location": {"region": "중원·하남", "place": "낙양", "information_status": "확인"}
    })
    state = state.model_copy(update={"player": player})
    location = get_player_character_sheet(state)["identity"]["location"]
    assert location["place"] == "낙양"
    assert location["location_id"] == "낙양"


def test_player_dashboard_uses_canonical_clock_and_own_counters():
    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "world_tick_shijin": 1,
        "items": [
            ItemRecord(item_id="held", category="도구", name="밧줄", quantity=2, weight=1,
                       owner_id="player", holder_id="player", current_location="장안",
                       acquisition_event_id="acq-held"),
            ItemRecord(item_id="stored", category="장비", name="검", quantity=1, weight=2,
                       owner_id="player", holder_id="npc", current_location="낙양",
                       acquisition_event_id="acq-stored"),
        ],
        "events": [
            EventRecord(event_id="acq-held", occurred_at="시각", related_entities=["held", "player"],
                        event_type="물품 획득", result="획득"),
            EventRecord(event_id="acq-stored", occurred_at="시각", related_entities=["stored", "player"],
                        event_type="물품 획득", result="획득"),
        ],
        "quests": [QuestRecord(quest_id="q1", status="진행중")],
        "quest_participations": [
            QuestParticipationRecord(quest_id="q1", character_id="player",
                                     accepted_at_shijin=1, status="진행중")
        ],
    })
    view = get_player_dashboard(state)
    assert view["world_clock"]["datetime"] == "서기 900년 1월 2일 축시"
    assert view["encumbrance"]["capacity_kg"] == "10"
    assert view["encumbrance"]["carried_weight_kg"] == "2"
    assert view["inventory"] == {
        "held_stack_count": 1, "held_item_quantity": 2,
        "owned_stack_count": 2, "owned_elsewhere_stack_count": 1,
    }
    assert view["quests"]["active"] == 1


def test_player_inventory_separates_ownership_from_physical_custody():
    from app.services.inventory import record_item_transfer

    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "items": [
            ItemRecord(item_id="held", category="도구", name="밧줄", quantity=1, weight=1,
                       owner_id="player", holder_id="player", current_location="장안",
                       acquisition_event_id="acq-held"),
            ItemRecord(item_id="stored", category="장비", name="검", quantity=1, weight=2,
                       owner_id="player", holder_id="npc", current_location="낙양",
                       acquisition_event_id="acq-stored"),
            ItemRecord(item_id="borrowed", category="장비", name="창", quantity=1, weight=2,
                       owner_id="npc", holder_id="player", current_location="장안",
                       acquisition_event_id="acq-borrowed"),
        ],
        "events": [
            EventRecord(event_id="acq-held", occurred_at="시각", related_entities=["held", "player"],
                        event_type="물품 획득", result="획득"),
            EventRecord(event_id="acq-stored", occurred_at="시각", related_entities=["stored", "player"],
                        event_type="물품 획득", result="획득"),
            EventRecord(event_id="acq-borrowed", occurred_at="시각", related_entities=["borrowed", "npc"],
                        event_type="물품 획득", result="획득"),
        ],
    })
    state = record_item_transfer(
        state,
        item_id="stored",
        event=EventRecord(
            event_id="stored-transfer",
            occurred_at="이후",
            location="낙양",
            related_entities=["stored", "player", "npc"],
            event_type="물품 소유·보유 상태 변경",
            result="위탁 보관",
            information_visibility="공개",
        ),
        transfer_kind="위탁",
        new_owner_id=None,
        new_holder_id="npc",
        new_location="낙양",
    )
    state = record_item_transfer(
        state,
        item_id="borrowed",
        event=EventRecord(
            event_id="borrowed-private-transfer",
            occurred_at="이후",
            location="장안",
            related_entities=["borrowed", "player", "npc"],
            event_type="물품 소유·보유 상태 변경",
            result="비공개 이전",
            information_visibility="비공개",
        ),
        transfer_kind="반환",
        new_owner_id=None,
        new_holder_id="npc",
        new_location="장안",
    )
    view = get_player_inventory(state)
    assert [item["item_id"] for item in view["held"]] == ["held"]
    assert [item["item_id"] for item in view["owned_elsewhere"]] == ["stored"]
    history_ids = {entry["event"]["event_id"] for entry in view["transfer_history"]}
    assert "stored-transfer" in history_ids
    assert "borrowed-private-transfer" not in history_ids
    assert {"acq-held", "acq-stored", "acq-borrowed"}.issubset(history_ids)


def test_quest_journal_excludes_quests_without_player_participation():
    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [
            QuestRecord(
                quest_id="player-quest",
                objective="플레이어 임무",
                rewards={"unique": [{"name": "미발견 비급", "visibility": "미발견"}]},
                related_entities=["npc-secret-contact"],
                contribution={"npc": {"combat": 100}},
                result={"npc_private_outcome": "비공개 결말"},
            ),
            QuestRecord(quest_id="other-quest", objective="타인 임무"),
        ],
        "quest_participations": [
            QuestParticipationRecord(quest_id="player-quest", character_id="player",
                                     accepted_at_shijin=0),
            QuestParticipationRecord(quest_id="other-quest", character_id="npc",
                                     accepted_at_shijin=0),
        ],
    })
    journal = get_player_quest_journal(state)
    assert len(journal) == 1
    assert journal[0]["quest"]["quest_id"] == "player-quest"
    assert journal[0]["quest"]["objective"] == "플레이어 임무"
    assert "rewards" not in journal[0]["quest"]
    assert "related_entities" not in journal[0]["quest"]
    assert "contribution" not in journal[0]["quest"]
    assert "result" not in journal[0]["quest"]


def test_known_information_hides_private_records_not_known_by_player():
    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "events": [
            EventRecord(event_id="e1", occurred_at="시각", event_type="정보 출처", result="기록"),
            EventRecord(event_id="e2", occurred_at="시각", event_type="정보 출처", result="기록"),
            EventRecord(event_id="e3", occurred_at="시각", event_type="정보 출처", result="기록"),
        ],
        "information": [
            InformationRecord(
                information_id="public", subject_id="npc", source_event_id="e1",
                confidence="확인", visibility="공개", summary="공개된 소식",
            ),
            InformationRecord(
                information_id="known-private", subject_id="npc", source_event_id="e2",
                confidence="추정", visibility="비공개", summary="알고 있는 비밀",
                known_by=["player"],
            ),
            InformationRecord(
                information_id="hidden-private", subject_id="npc", source_event_id="e3",
                confidence="확인", visibility="비공개", summary="아직 모르는 비밀",
                known_by=["npc"],
            ),
        ],
    })
    known = get_player_known_information(state)
    assert {item["information_id"] for item in known} == {"known-private"}
    assert all("known_by" not in item for item in known)


def test_relationship_view_hides_npc_internal_feelings_about_the_player():
    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "relationships": [
            RelationshipRecord(subject_id="player", target_id="npc", affection=30),
            RelationshipRecord(subject_id="npc", target_id="player", affection=20),
            RelationshipRecord(subject_id="npc", target_id="npc2", affection=99),
        ],
    })
    relationships = get_player_relationships(state)
    assert {(item["subject_id"], item["target_id"]) for item in relationships} == {
        ("player", "npc")
    }


def test_player_read_model_rejects_uncreated_player():
    with pytest.raises(ValueError, match="not been created"):
        get_player_read_model(GameState())



def test_player_character_sheet_projects_only_players_canonical_character_fields():
    from app.domain.models import MartialArtRecord, TechniqueRecord

    state = base_state()
    player = state.player.model_copy(update={
        "age": 22,
        "origin": "강남",
        "occupation": "무인",
        "faction": "무소속",
        "talent": "천재",
        "constitution": {"type": "양맥"},
        "yin_yang": "양",
        "weapon_affinities": [
            WeaponAffinityRecord(weapon_type="검", grade="천부적", roll=95),
            WeaponAffinityRecord(weapon_type="도", grade="둔함", roll=10),
        ],
        "realm": "삼류",
        "realm_stage": "초입",
        "hp": 180,
        "max_hp": 200,
        "mp": 60,
        "max_mp": 80,
        "xp": {"STR": 15, "AGI": 20},
        "insights": {"sword": 35},
        "martial_arts": [MartialArtRecord(
            martial_art_id="sword-art",
            name="기초검법",
            techniques=[TechniqueRecord(technique_id="cut", name="베기", kind="공격")],
        )],
        "injuries": [{"body_part": "왼팔", "severity": "경미"}],
        "status_conditions": [{"condition_id": "tired", "name": "피로"}],
        "life_status": "생존",
    })
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})
    sheet = get_player_character_sheet(state)
    assert sheet["identity"]["name"] == "주인공"
    assert sheet["identity"]["age"] == 22
    assert sheet["cultivation"]["realm"] == "삼류"
    assert sheet["cultivation"]["hp"] == 180
    assert sheet["cultivation"]["max_hp"] == 200
    assert sheet["cultivation"]["mp"] == 60
    assert sheet["cultivation"]["max_mp"] == 80
    assert [item["weapon_type"] for item in sheet["cultivation"]["weapon_affinities"]] == ["검", "도"]
    assert sheet["growth"]["core_stat_xp"] == {"STR": 15, "AGI": 20}
    assert sheet["growth"]["insights"] == {"sword": 35}
    assert sheet["martial_arts"][0]["martial_art_id"] == "sword-art"
    assert sheet["condition"]["injuries"][0]["body_part"] == "왼팔"
    assert sheet["condition"]["status_conditions"][0]["condition_id"] == "tired"


def test_player_read_model_includes_character_sheet_without_mutable_state_aliases():
    state = base_state()
    read_model = get_player_read_model(state)
    read_model["character_sheet"]["growth"]["core_stats"]["STR"] = 999
    assert state.player.core_stats["STR"] == 20



def test_player_economy_contains_only_personal_currency_and_trade_records():
    from app.domain.models import CurrencyTransactionRecord, ItemRecord
    from app.services.trading import create_trade_offer, settle_item_trade

    state = base_state()
    player = state.player.model_copy(update={"currency_wen": 8750, "location": "장안"})
    seller = state.npcs[0].model_copy(update={"currency_wen": 100, "location": "장안"})
    other = state.npcs[1].model_copy(update={"location": "장안"})
    state = GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump(),
        "npcs": [seller.model_dump(), other.model_dump()],
        "items": [ItemRecord(
            item_id="item", category="장비", name="검", quantity=1, weight=2,
            owner_id="npc", holder_id="npc", current_location="장안",
            acquisition_event_id="acquire",
        ).model_dump()],
        "events": [
            EventRecord(
                event_id="acquire", occurred_at="시각", related_entities=["npc", "item"],
                event_type="물품 취득", result="취득",
            ),
            EventRecord(
                event_id="other-payment", occurred_at="시각",
                related_entities=["npc", "npc2"], event_type="화폐 이동", result="100문 지급",
            ),
        ],
        "currency_transactions": [CurrencyTransactionRecord(
            transaction_id="tx-other", from_character_id="npc", to_character_id="npc2",
            amount_wen=100, transaction_type="증여", occurred_at_shijin=0,
            event_id="other-payment",
        ).model_dump()],
    })
    traded = settle_item_trade(
        state,
        trade_id="trade-player",
        buyer_id="player",
        seller_id="npc",
        item_id="item",
        amount_wen=250,
        trade_location_id="장안",
        buyer_agreed=True,
        seller_agreed=True,
        currency_transaction_id="tx-player",
        currency_event_id="pay-player",
        item_event_id="transfer-player",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )
    offered = create_trade_offer(
        traded,
        offer_id="offer-player",
        buyer_id="npc2",
        seller_id="player",
        item_id="item",
        amount_wen=200,
        location_id="장안",
        buyer_agreed=True,
        seller_agreed=True,
        offer_event_id="offer-event",
        currency_transaction_id="tx-pending",
        currency_event_id="pay-pending",
        item_event_id="transfer-pending",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )
    economy = get_player_economy(offered)
    assert economy["balance_wen"] == 8500
    assert [item["transaction_id"] for item in economy["transactions"]] == ["tx-player"]
    assert [item["trade_id"] for item in economy["completed_trades"]] == ["trade-player"]
    assert [item["offer_id"] for item in economy["trade_offers"]] == ["offer-player"]



def test_player_family_history_limits_lineage_to_records_involving_player():
    from app.domain.life_models import (
        FamilyRecord,
        MarriageRecord,
        ParentChildRecord,
        SuccessionRecord,
    )

    state = base_state()
    family = FamilyRecord(
        family_id="family-1",
        name="이씨 가문",
        member_ids=["player", "npc", "npc2"],
        founder_id="npc",
        head_id="player",
        established_at_shijin=0,
        marriages=[
            MarriageRecord(
                marriage_id="marriage-player",
                partner_ids=["player", "npc"],
                married_at_shijin=0,
                event_id="marriage-event",
            ),
            MarriageRecord(
                marriage_id="marriage-others",
                partner_ids=["npc", "npc2"],
                married_at_shijin=0,
                event_id="other-marriage-event",
            ),
        ],
        parent_child=[
            ParentChildRecord(
                relation_id="parent-player",
                parent_ids=["npc"],
                child_id="player",
                born_at_shijin=0,
                event_id="birth-player",
            ),
            ParentChildRecord(
                relation_id="parent-other",
                parent_ids=["npc"],
                child_id="npc2",
                born_at_shijin=0,
                event_id="birth-other",
            ),
        ],
        succession_history=[
            SuccessionRecord(
                succession_id="succession-other",
                predecessor_id="npc",
                successor_id="npc2",
                occurred_at_shijin=0,
                event_id="succession-other-event",
            ),
            SuccessionRecord(
                succession_id="succession-player",
                predecessor_id="npc2",
                successor_id="player",
                occurred_at_shijin=0,
                event_id="succession-player-event",
            ),
        ],
    )
    family_events = [
        EventRecord(
            event_id=event_id,
            occurred_at="시각",
            related_entities=related,
            event_type=event_type,
            result="기록",
        )
        for event_id, related, event_type in [
            ("marriage-event", ["player", "npc"], "혼인"),
            ("other-marriage-event", ["npc", "npc2"], "혼인"),
            ("birth-player", ["npc", "player"], "출생"),
            ("birth-other", ["npc", "npc2"], "출생"),
            ("succession-player-event", ["npc2", "player"], "가주 승계"),
            ("succession-other-event", ["npc", "npc2"], "가주 승계"),
        ]
    ]
    state = GameState.model_validate({
        **state.model_dump(),
        "families": [family.model_dump()],
        "events": family_events,
    })
    history = get_player_family_history(state)
    assert len(history) == 1
    assert history[0]["family_id"] == "family-1"
    assert [item["marriage_id"] for item in history[0]["marriages"]] == ["marriage-player"]
    assert [item["relation_id"] for item in history[0]["parent_child"]] == ["parent-player"]
    assert [item["succession_id"] for item in history[0]["succession_history"]] == ["succession-player"]



def test_player_character_sheet_detaches_all_nested_mutable_character_fields():
    state = base_state()
    player = state.player.model_copy(update={
        "personality": ["신중함"],
        "origin": {"region": "강남"},
        "constitution": {"type": "양맥"},
        "goals": ["강호 유람"],
        "meridians_dantian": {"단전": {"상태": "안정"}},
        "injuries": [{"body_part": "왼팔", "severity": "경미"}],
        "status_conditions": [{"condition_id": "tired", "name": "피로"}],
    })
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})

    sheet = get_player_character_sheet(state)
    sheet["identity"]["origin"]["region"] = "변경된 지역"
    sheet["cultivation"]["constitution"]["type"] = "변경된 체질"
    sheet["identity"]["personality"].append("충동적")
    sheet["identity"]["goals"].append("무단 변경")
    sheet["cultivation"]["meridians_dantian"]["단전"]["상태"] = "손상"
    sheet["condition"]["injuries"][0]["severity"] = "중상"
    sheet["condition"]["status_conditions"][0]["name"] = "기절"

    assert state.player.origin == {"region": "강남"}
    assert state.player.constitution == {"type": "양맥"}
    assert state.player.personality == ["신중함"]
    assert state.player.goals == ["강호 유람"]
    assert state.player.meridians_dantian == {"단전": {"상태": "안정"}}
    assert state.player.injuries == [{"body_part": "왼팔", "severity": "경미"}]
    assert state.player.status_conditions == [{"condition_id": "tired", "name": "피로"}]


def test_player_reputation_and_crafting_panels_show_only_own_nonprivate_event_evidence():
    state = base_state()
    events = [
        EventRecord(
            event_id="player-fame",
            occurred_at="서기 900년 1월 1일 자시",
            related_entities=["player"],
            actor_id="player",
            event_type="명성 상승",
            result="공적이 알려짐",
            information_visibility="공개",
        ),
        EventRecord(
            event_id="other-reputation",
            occurred_at="서기 900년 1월 1일 자시",
            related_entities=["npc"],
            actor_id="npc",
            event_type="평판 하락",
            result="타인의 평판 변화",
            information_visibility="공개",
        ),
        EventRecord(
            event_id="private-wanted",
            occurred_at="서기 900년 1월 1일 자시",
            related_entities=["player"],
            actor_id="player",
            event_type="현상금 변경",
            result="비공개 수배",
            information_visibility="비공개",
        ),
        EventRecord(
            event_id="player-research",
            occurred_at="서기 900년 1월 1일 자시",
            related_entities=["player", "material-a"],
            actor_id="player",
            event_type="연구 진행",
            result="실험 기록",
            information_visibility="공개",
        ),
        EventRecord(
            event_id="other-crafting",
            occurred_at="서기 900년 1월 1일 자시",
            related_entities=["npc"],
            actor_id="npc",
            event_type="제작 완료",
            result="타인의 제작",
            information_visibility="공개",
        ),
    ]
    state = GameState.model_validate({**state.model_dump(), "events": [item.model_dump() for item in events]})
    view = get_player_read_model(state)

    assert [item["event_id"] for item in view["reputation_history"]] == ["player-fame"]
    assert [item["event_id"] for item in view["crafting_research_history"]] == ["player-research"]


def test_player_chronicle_excludes_explicitly_private_events():
    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "events": [
            EventRecord(
                event_id="public-related",
                occurred_at="시각",
                related_entities=["player"],
                event_type="공개 사건",
                result="공개된 결과",
                information_visibility="공개",
            ),
            EventRecord(
                event_id="private-related",
                occurred_at="시각",
                related_entities=["player"],
                event_type="비공개 사건",
                result="숨겨진 결과",
                information_visibility="비공개",
            ),
            EventRecord(
                event_id="private-witness",
                occurred_at="시각",
                witnesses=["player"],
                event_type="비공개 목격",
                result="숨겨진 목격 내용",
                information_visibility="비공개",
            ),
            EventRecord(
                event_id="legacy-unknown",
                occurred_at="시각",
                related_entities=["player"],
                event_type="기존 공개 범위 미지정 기록",
                result="기존 기록",
            ),
        ],
    })

    chronicle = get_player_read_model(state)["chronicle"]
    assert {event["event_id"] for event in chronicle} == {
        "public-related", "legacy-unknown"
    }



def test_player_quest_journal_excludes_other_characters_reward_claims():
    from app.domain.models import QuestRewardClaimRecord

    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [QuestRecord(
            quest_id="shared-quest", objective="공동 임무", status="완료",
        )],
        "quest_participations": [
            QuestParticipationRecord(
                quest_id="shared-quest", character_id="player",
                accepted_at_shijin=0, status="완료",
                contribution={"investigation": 100},
            ),
            QuestParticipationRecord(
                quest_id="shared-quest", character_id="npc",
                accepted_at_shijin=0, status="완료",
                contribution={"investigation": 100},
            ),
        ],
        "quest_reward_claims": [
            QuestRewardClaimRecord(
                claim_id="player-currency", quest_id="shared-quest",
                character_id="player", amount_wen=0, total_amount_wen=0,
                payer_id="npc2", claimed_at_shijin=0,
            ),
            QuestRewardClaimRecord(
                claim_id="npc-currency", quest_id="shared-quest",
                character_id="npc", amount_wen=0, total_amount_wen=0,
                payer_id="npc2", claimed_at_shijin=0,
            ),
        ],
    })

    journal = get_player_quest_journal(state)
    assert len(journal) == 1
    assert journal[0]["currency_reward_claim"]["claim_id"] == "player-currency"
    assert journal[0]["item_reward_claims"] == []
    assert "npc-currency" not in str(journal)


def test_player_read_model_exposes_only_the_players_own_schedule_as_a_detached_projection():
    state = base_state()
    player = state.player.model_copy(update={
        "schedule": [{"schedule_id": "player-plan", "activity": "휴식"}],
    })
    npc = state.npcs[0].model_copy(update={
        "schedule": [{"schedule_id": "npc-private-plan", "activity": "비밀 회동"}],
    })
    state = GameState.model_validate({
        **state.model_dump(),
        "player": player.model_dump(),
        "npcs": [npc.model_dump()],
    })
    view = get_player_read_model(state)
    assert view["player_schedule"] == [{"schedule_id": "player-plan", "activity": "휴식"}]
    assert "npc-private-plan" not in str(view)
    view["player_schedule"][0]["activity"] = "변조"
    assert state.player.schedule[0]["activity"] == "휴식"


def test_player_read_model_does_not_publish_npc_autonomy_internal_ledgers():
    read_model = get_player_read_model(base_state())

    assert "npc_goals" not in read_model
    assert "npc_schedules" not in read_model
    assert "npc_travels" not in read_model
    assert "schedule_executions" not in read_model
    assert "npc_messages" not in read_model
    assert "opportunities" not in read_model
    assert "information_transmissions" not in read_model
    assert "information_transmission_plans" not in read_model


def test_player_dashboard_omits_internal_relationship_knowledge_secret_and_schedule_ledgers():
    state = base_state()
    player = state.player.model_copy(update={
        "relationships": [{"subject_id": "npc", "target_id": "player", "affection": 99}],
        "known_information": [{"information_id": "secret-graph", "known_by": ["npc"]}],
        "secrets": [{"secret_id": "undiscovered", "summary": "숨겨진 비밀"}],
        "schedule": [{"schedule_id": "private-plan"}],
    })
    state = GameState.model_validate({**state.model_dump(), "player": player.model_dump()})

    character = get_player_dashboard(state)["character"]
    assert "relationships" not in character
    assert "known_information" not in character
    assert "secrets" not in character
    assert "schedule" not in character



def test_player_quest_journal_excludes_other_characters_item_reward_claims():
    from app.domain.models import QuestItemRewardClaimRecord

    state = base_state()
    reward_id = "shared-herb"
    quest_id = "shared-item-quest"
    claim_specs = [
        ("player", "player-item-claim", "player-herb"),
        ("npc", "npc-item-claim", "npc-herb"),
    ]
    events = []
    items = []
    claims = []
    for character_id, claim_id, item_id in claim_specs:
        event_id = f"{claim_id}:event"
        events.append(EventRecord(
            event_id=event_id,
            occurred_at="시각",
            related_entities=[quest_id, character_id, reward_id, claim_id, item_id],
            event_type="퀘스트 물품 보상",
            result="약초 1개 지급",
        ))
        items.append(ItemRecord(
            item_id=item_id,
            category="영약",
            name="약초",
            quantity=1,
            weight="미확인",
            owner_id=character_id,
            holder_id=character_id,
            current_location="장안",
            source={
                "quest_id": quest_id,
                "reward_definition_id": reward_id,
                "claim_id": claim_id,
            },
            acquisition_event_id=event_id,
        ))
        claims.append(QuestItemRewardClaimRecord(
            claim_id=claim_id,
            quest_id=quest_id,
            character_id=character_id,
            reward_definition_id=reward_id,
            quantity=1,
            total_quantity=2,
            claimed_at_shijin=0,
            item_id=item_id,
            event_id=event_id,
        ))

    state = GameState.model_validate({
        **state.model_dump(),
        "quests": [QuestRecord(quest_id=quest_id, objective="공동 임무", status="완료")],
        "reward_definitions": [{
            "reward_definition_id": reward_id,
            "category": "영약",
            "name": "약초",
            "quantity": 2,
            "weight": "미확인",
        }],
        "quest_participations": [
            QuestParticipationRecord(
                quest_id=quest_id, character_id="player",
                accepted_at_shijin=0, status="완료",
                contribution={"investigation": 100},
            ),
            QuestParticipationRecord(
                quest_id=quest_id, character_id="npc",
                accepted_at_shijin=0, status="완료",
                contribution={"investigation": 100},
            ),
        ],
        "quest_item_reward_claims": [claim.model_dump() for claim in claims],
        "items": [item.model_dump() for item in items],
        "events": [event.model_dump() for event in events],
    })

    journal = get_player_quest_journal(state)
    assert len(journal) == 1
    assert [claim["claim_id"] for claim in journal[0]["item_reward_claims"]] == [
        "player-item-claim"
    ]
    assert "npc-item-claim" not in str(journal)


def test_player_combat_history_excludes_encounters_without_player_participation():
    from app.domain.models import CombatEncounterRecord

    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "player": state.player.model_copy(update={"hp": 100}).model_dump(),
        "npcs": [
            state.npcs[0].model_copy(update={"hp": 100}).model_dump(),
            state.npcs[1].model_copy(update={"hp": 100}).model_dump(),
            CharacterRecord(
                character_id="npc3", name="세 번째 NPC", hp=100,
                location="낙양",
                core_stats={"STR": 10, "AGI": 10, "STA": 10, "DUR": 10, "SENSE": 10},
            ).model_dump(),
        ],
    })
    encounters = [
        CombatEncounterRecord(
            encounter_id="player-encounter",
            participant_ids=["player", "npc"],
            turn_order=["player", "npc"],
            ap_per_round={"player": 2, "npc": 2},
            ap_remaining={"player": 2, "npc": 2},
            current_actor_id="player",
            location_id="장안",
            started_at_shijin=0,
        ),
        CombatEncounterRecord(
            encounter_id="npc-encounter",
            participant_ids=["npc2", "npc3"],
            turn_order=["npc2", "npc3"],
            ap_per_round={"npc2": 2, "npc3": 2},
            ap_remaining={"npc2": 2, "npc3": 2},
            current_actor_id="npc2",
            location_id="낙양",
            started_at_shijin=0,
        ),
    ]
    state = GameState.model_validate({
        **state.model_dump(),
        "combat_encounters": [item.model_dump() for item in encounters],
    })

    history = get_player_combat_history(state)
    assert [item["encounter_id"] for item in history["encounters"]] == [
        "player-encounter"
    ]
    assert history["actions"] == []
    assert history["summaries"] == [{
        "encounter_id": "player-encounter",
        "participant_ids": ["player", "npc"],
        "location_id": "장안",
        "started_at_shijin": 0,
        "rounds_elapsed": 1,
        "status": "진행중",
        "outcome": "진행중",
        "winner_id": None,
        "winner_side_id": None,
        "combat_groups": [],
        "action_count": 0,
        "player_damage_dealt": 0,
        "player_damage_received": 0,
    }]



def test_player_opportunity_journal_exposes_only_discovered_or_known_opportunities():
    from app.domain.npc_models import (
        OpportunityAcquisitionRecord,
        OpportunityDiscoveryRecord,
        OpportunityRecord,
    )
    from app.services.player_views import get_player_opportunity_journal

    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "events": [
            EventRecord(
                event_id="discovery-player",
                occurred_at="시각",
                related_entities=["player", "op-discovered"],
                event_type="기연 발견",
                result="발견",
            ),
            EventRecord(
                event_id="discovery-acquired",
                occurred_at="시각",
                related_entities=["player", "op-acquired"],
                event_type="기연 발견",
                result="발견",
            ),
            EventRecord(
                event_id="acquisition-player",
                occurred_at="시각",
                related_entities=["player", "op-acquired"],
                event_type="기연 획득",
                result="획득",
            ),
            EventRecord(
                event_id="information-source",
                occurred_at="시각",
                related_entities=["op-known"],
                event_type="정보 출처",
                result="기록",
            ),
            EventRecord(
                event_id="hidden-information-source",
                occurred_at="시각",
                related_entities=["op-hidden"],
                event_type="정보 출처",
                result="기록",
            ),
        ],
        "information": [
            InformationRecord(
                information_id="known-opportunity-info",
                subject_id="op-known",
                source_event_id="information-source",
                confidence="추정",
                visibility="비공개",
                summary="북쪽 산중에 기연이 있다는 소문",
                known_by=["player"],
            ),
            InformationRecord(
                information_id="hidden-opportunity-info",
                subject_id="op-hidden",
                source_event_id="hidden-information-source",
                confidence="확인",
                visibility="비공개",
                summary="플레이어가 모르는 기연",
                known_by=["npc"],
            ),
        ],
        "opportunities": [
            OpportunityRecord(
                opportunity_id="op-discovered",
                location_id="hidden-valley",
                available_from_shijin=0,
                precondition_key="none",
                discoveries=[
                    OpportunityDiscoveryRecord(
                        discovery_id="discovery-1",
                        character_id="player",
                        discovered_at_shijin=0,
                        event_id="discovery-player",
                        source="현장",
                    )
                ],
                reward_definition_ids=[],
            ),
            OpportunityRecord(
                opportunity_id="op-acquired",
                location_id="old-temple",
                available_from_shijin=0,
                precondition_key="none",
                discoveries=[
                    OpportunityDiscoveryRecord(
                        discovery_id="discovery-acquired-1",
                        character_id="player",
                        discovered_at_shijin=0,
                        event_id="discovery-acquired",
                        source="현장",
                    )
                ],
                acquisition=OpportunityAcquisitionRecord(
                    acquisition_id="acquisition-1",
                    character_id="player",
                    acquired_at_shijin=0,
                    event_id="acquisition-player",
                ),
            ),
            OpportunityRecord(
                opportunity_id="op-known",
                location_id="secret-cave",
                available_from_shijin=0,
                precondition_key="none",
            ),
            OpportunityRecord(
                opportunity_id="op-hidden",
                location_id="unknown-place",
                available_from_shijin=0,
                precondition_key="none",
            ),
            OpportunityRecord(
                opportunity_id="op-unseen",
                location_id="unvisited-place",
                available_from_shijin=0,
                precondition_key="none",
            ),
        ],
    })

    journal = get_player_opportunity_journal(state)
    by_id = {item["opportunity_id"]: item for item in journal}

    assert set(by_id) == {"op-discovered", "op-acquired", "op-known"}
    assert by_id["op-discovered"]["knowledge_status"] == "발견"
    assert by_id["op-discovered"]["location_id"] == "hidden-valley"
    assert by_id["op-acquired"]["knowledge_status"] == "획득"
    assert by_id["op-acquired"]["location_id"] == "old-temple"
    assert by_id["op-known"]["knowledge_status"] == "정보 보유"
    assert by_id["op-known"]["location_id"] is None
    assert by_id["op-known"]["known_information"][0]["summary"] == "북쪽 산중에 기연이 있다는 소문"
    assert all("reward_definition_ids" not in item for item in journal)

def test_public_rumors_exclude_private_information_even_when_player_knows_other_private_facts():
    state = base_state()
    state.information = [
        InformationRecord(
            information_id="public-rumor",
            subject_id="opportunity-public",
            source_event_id="public-event",
            confidence="소문",
            visibility="공개",
            summary="북쪽 산중에 오래된 유적이 있다는 소문",
            known_by=["npc", "player"],
        ),
        InformationRecord(
            information_id="private-known",
            subject_id="private-subject",
            source_event_id="private-event",
            confidence="확인",
            visibility="비공개",
            summary="주인공만 알고 있는 비밀",
            known_by=["player"],
        ),
        InformationRecord(
            information_id="private-unknown",
            subject_id="private-subject-2",
            source_event_id="private-event-2",
            confidence="확인",
            visibility="비공개",
            summary="다른 인물의 비밀",
            known_by=["npc"],
        ),
    ]

    rumors = get_player_public_rumors(state)

    assert [item["information_id"] for item in rumors] == ["public-rumor"]
    assert rumors[0]["summary"] == "북쪽 산중에 오래된 유적이 있다는 소문"
    assert "known_by" not in rumors[0]
    assert get_player_read_model(state)["public_rumors"] == rumors

def test_player_quest_board_hides_unheard_public_notices_until_player_learns_them():
    state = base_state()
    state = GameState.model_validate({
        **state.model_dump(),
        "events": [
            EventRecord(event_id="heard-event", occurred_at="시각", event_type="의뢰 게시", result="공개 게시"),
            EventRecord(event_id="unheard-event", occurred_at="시각", event_type="의뢰 게시", result="공개 게시"),
        ],
        "quests": [
            QuestRecord(quest_id="heard-quest", objective="객잔에서 들은 의뢰"),
            QuestRecord(quest_id="unheard-quest", objective="아직 듣지 못한 의뢰"),
        ],
        "information": [
            InformationRecord(
                information_id="heard-notice", subject_id="heard-quest",
                source_event_id="heard-event", confidence="소문", visibility="공개",
                summary="객잔 주인이 전한 의뢰", known_by=["player"],
            ),
            InformationRecord(
                information_id="unheard-notice", subject_id="unheard-quest",
                source_event_id="unheard-event", confidence="소문", visibility="공개",
                summary="플레이어가 아직 모르는 의뢰", known_by=["npc"],
            ),
        ],
    })
    board = get_player_quest_board(state)
    assert [item["quest_id"] for item in board] == ["heard-quest"]
    assert board[0]["public_notices"] == ["객잔 주인이 전한 의뢰"]


def test_public_rumors_are_not_disclosed_until_player_knows_them():
    state = base_state()
    state.information = [
        InformationRecord(
            information_id="heard", subject_id="rumor", source_event_id="e1",
            confidence="소문", visibility="공개", summary="객잔에서 들은 소문",
            known_by=["player"],
        ),
        InformationRecord(
            information_id="unheard", subject_id="rumor2", source_event_id="e2",
            confidence="소문", visibility="공개", summary="아직 듣지 못한 소문",
            known_by=["npc"],
        ),
    ]
    assert [item["information_id"] for item in get_player_public_rumors(state)] == ["heard"]


def test_player_message_projection_shows_only_outgoing_and_delivered_incoming_messages():
    state = base_state()
    route_ab = TravelRouteRecord(
        route_id="route-ab",
        origin_location_id="place-a",
        destination_location_id="place-b",
        segments=[TravelSegmentRecord(
            origin_location_id="place-a",
            destination_location_id="place-b",
            distance_li=10,
            travel_time_shijin=1,
            travel_mode="도보",
        )],
    )
    route_ba = TravelRouteRecord(
        route_id="route-ba",
        origin_location_id="place-b",
        destination_location_id="place-a",
        segments=[TravelSegmentRecord(
            origin_location_id="place-b",
            destination_location_id="place-a",
            distance_li=10,
            travel_time_shijin=1,
            travel_mode="도보",
        )],
    )
    route_ab_slow = TravelRouteRecord(
        route_id="route-ab-slow",
        origin_location_id="place-a",
        destination_location_id="place-b",
        segments=[TravelSegmentRecord(
            origin_location_id="place-a",
            destination_location_id="place-b",
            distance_li=20,
            travel_time_shijin=2,
            travel_mode="도보",
        )],
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "world_tick_shijin": 1,
        "player": state.player.model_copy(update={"location": "place-b"}).model_dump(),
        "npcs": [
            state.npcs[0].model_copy(update={"location": "place-a"}).model_dump(),
            state.npcs[1].model_copy(update={"location": "place-a"}).model_dump(),
        ],
        "travel_routes": [route_ab, route_ba, route_ab_slow],
        "events": [
            EventRecord(
                event_id="source-event",
                occurred_at="서기 900년 1월 1일 자시",
                related_entities=["npc"],
                event_type="정보 수집",
                result="확인",
            ),
        ],
        "information": [
            InformationRecord(
                information_id="private-received",
                subject_id="subject-a",
                source_event_id="source-event",
                confidence="확인",
                visibility="비공개",
                summary="실제로 전달받은 비밀",
                known_by=["npc", "player"],
            ),
            InformationRecord(
                information_id="private-outgoing",
                subject_id="subject-b",
                source_event_id="source-event",
                confidence="확인",
                visibility="비공개",
                summary="플레이어가 발신한 비밀",
                known_by=["player"],
            ),
            InformationRecord(
                information_id="private-undelivered",
                subject_id="subject-c",
                source_event_id="source-event",
                confidence="확인",
                visibility="비공개",
                summary="아직 전달받지 못한 비밀",
                known_by=["npc2"],
            ),
        ],
        "npc_messages": [
            NpcMessageRecord(
                message_id="incoming-delivered",
                sender_id="npc",
                recipient_id="player",
                route_id="route-ab",
                origin_location_id="place-a",
                destination_location_id="place-b",
                information_ids=["private-received"],
                sent_at_shijin=0,
                arrival_at_shijin=1,
                delivered_at_shijin=1,
                sent=True,
            ),
            NpcMessageRecord(
                message_id="incoming-pending",
                sender_id="npc2",
                recipient_id="player",
                route_id="route-ab-slow",
                origin_location_id="place-a",
                destination_location_id="place-b",
                information_ids=["private-undelivered"],
                sent_at_shijin=0,
                arrival_at_shijin=2,
                sent=True,
            ),
            NpcMessageRecord(
                message_id="outgoing-player",
                sender_id="player",
                recipient_id="npc",
                route_id="route-ba",
                origin_location_id="place-b",
                destination_location_id="place-a",
                information_ids=["private-outgoing"],
                sent_at_shijin=1,
                arrival_at_shijin=2,
                sent=True,
            ),
            NpcMessageRecord(
                message_id="third-party",
                sender_id="npc",
                recipient_id="npc2",
                route_id="route-ab",
                origin_location_id="place-a",
                destination_location_id="place-b",
                information_ids=["private-received"],
                sent_at_shijin=0,
                arrival_at_shijin=1,
                sent=True,
            ),
        ],
    })

    messages = get_player_messages(state)
    assert [item["message_id"] for item in messages] == [
        "incoming-delivered", "outgoing-player"
    ]
    assert messages[0]["status"] == "전달 완료"
    assert messages[0]["information"][0]["summary"] == "실제로 전달받은 비밀"
    assert messages[1]["status"] == "전달 대기"
    assert messages[1]["information"][0]["summary"] == "플레이어가 발신한 비밀"
    assert "private-undelivered" not in str(messages)
    assert "third-party" not in str(messages)
    assert get_player_read_model(state)["messages"] == messages


def test_public_character_and_faction_codex_exclude_private_character_and_faction_data():
    state = base_state()
    source_event = EventRecord(
        event_id="codex-source",
        occurred_at="서기 900년 1월 1일 자시",
        related_entities=["player", "npc"],
        event_type="정보 수집",
        result="확인",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "events": [source_event],
        "information": [
            InformationRecord(
                information_id="known-character-fact",
                subject_id="npc",
                source_event_id=source_event.event_id,
                confidence="확인",
                visibility="비공개",
                summary="주인공이 확인한 인물 정보",
                known_by=["player"],
            ),
            InformationRecord(
                information_id="hidden-character-fact",
                subject_id="npc",
                source_event_id=source_event.event_id,
                confidence="확인",
                visibility="비공개",
                summary="주인공이 모르는 인물 비밀",
                known_by=["npc"],
            ),
            InformationRecord(
                information_id="known-faction-fact",
                subject_id="faction-a",
                source_event_id=source_event.event_id,
                confidence="소문",
                visibility="공개",
                summary="정파 연합에 관한 공개 소문",
                known_by=[],
            ),
            InformationRecord(
                information_id="hidden-faction-fact",
                subject_id="faction-a",
                source_event_id=source_event.event_id,
                confidence="확인",
                visibility="비공개",
                summary="정파 연합의 비공개 자산",
                known_by=["npc"],
            ),
        ],
        "records_and_codex": {
            "public_npc_profiles": {
                "npc": {
                    "name": "NPC",
                    "alias": "백의객",
                    "reported_realm": "절정으로 알려짐",
                    "appearance_grade": "수려",
                    "public_profile": "공개된 인물 소개",
                    "source": "정본 공개 명부",
                    "hidden_stats": {"STR": 999},
                    "private_schedule": "비공개",
                },
                "unknown-hidden-npc": {
                    "name": "숨겨진 인물",
                    "public_profile": "아직 존재하지 않는 인물",
                },
            },
        },
        "factions": {
            "faction-a": {
                "name": "정파 연합",
                "type": "연합체",
                "base": "낙양",
                "role": "공개된 역할",
                "source": "정본 공개 세력 명부",
                "private_strength": 999999,
                "secret_assets": ["hidden"],
            },
        },
        "relationships": [
            RelationshipRecord(
                subject_id="player",
                target_id="npc",
                trust=40,
                affection=20,
                debt_or_favor={"status": "은혜"},
                grudge=None,
            ),
            RelationshipRecord(
                subject_id="npc",
                target_id="player",
                trust="비공개 내부 신뢰",
                affection=90,
                hostility="숨김",
            ),
        ],
    })

    read_model = get_player_read_model(state)
    assert read_model["character_codex"] == [{
        "character_id": "npc",
        "name": "NPC",
        "alias": "백의객",
        "reported_realm": "절정으로 알려짐",
        "appearance_grade": "수려",
        "public_profile": "공개된 인물 소개",
        "source": "정본 공개 명부",
        "known_information": [{
            "information_id": "known-character-fact",
            "summary": "주인공이 확인한 인물 정보",
            "confidence": "확인",
            "visibility": "비공개",
        }],
    }]
    assert read_model["faction_codex"] == [{
        "faction_id": "faction-a",
        "name": "정파 연합",
        "type": "연합체",
        "base": "낙양",
        "role": "공개된 역할",
        "source": "정본 공개 세력 명부",
        "known_information": [{
            "information_id": "known-faction-fact",
            "summary": "정파 연합에 관한 공개 소문",
            "confidence": "소문",
            "visibility": "공개",
        }],
    }]
    assert len(read_model["relationships"]) == 1
    assert read_model["relationships"][0]["subject_id"] == "player"
    assert "hidden_stats" not in str(read_model["character_codex"])
    assert "private_strength" not in str(read_model["faction_codex"])
    assert "주인공이 모르는 인물 비밀" not in str(read_model["character_codex"])
    assert "정파 연합의 비공개 자산" not in str(read_model["faction_codex"])

def test_combat_preparation_shows_active_player_encounter_and_only_known_opponent_information():
    from app.services.combat import activate_active_defense, start_combat_encounter

    state = base_state()
    guard_art = MartialArtRecord(
        martial_art_id="guard-art",
        name="철포삼",
        category="호신",
        overall_mastery_stars=2,
        overall_mastered=False,
        techniques=[TechniqueRecord(
            technique_id="guard-technique",
            name="철포삼 호신",
            kind="능동 방어",
            ap_cost=1,
            mp_cost=8,
            mastery_stars=2,
            mastered=False,
            duration=2,
            effects={"damage_reduction_percent": 30},
        )],
    )
    player = state.player.model_copy(update={
        "hp": 100, "max_hp": 100, "mp": 80, "max_mp": 80,
        "realm": "삼류", "realm_stage": "초입", "location": "장안",
        "core_stats": {"STR": 40, "AGI": 40, "STA": 40, "DUR": 40, "SENSE": 40},
        "martial_arts": [guard_art],
    })
    npc = state.npcs[0].model_copy(update={
        "hp": 999, "max_hp": 999, "mp": 999, "max_mp": 999,
        "realm": "삼류", "realm_stage": "초입", "location": "장안",
        "core_stats": {"STR": 999, "AGI": 999, "STA": 999, "DUR": 999, "SENSE": 999},
    })
    source_event = EventRecord(
        event_id="opponent-known-source",
        occurred_at="서기 900년 1월 1일 자시",
        related_entities=["player", "npc"],
        event_type="정보 수집",
        result="확인",
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "player": player,
        "npcs": [npc, state.npcs[1]],
        "events": [source_event],
        "information": [
            InformationRecord(
                information_id="known-opponent-style",
                subject_id="npc",
                source_event_id=source_event.event_id,
                confidence="소문",
                visibility="비공개",
                summary="상대는 검술을 익혔다는 소문",
                known_by=["player"],
            ),
            InformationRecord(
                information_id="hidden-opponent-secret",
                subject_id="npc",
                source_event_id=source_event.event_id,
                confidence="확인",
                visibility="비공개",
                summary="주인공이 모르는 비밀",
                known_by=["npc"],
            ),
        ],
    })
    state = start_combat_encounter(
        state,
        encounter_id="active-fight",
        participant_ids=["player", "npc"],
        turn_order=["player", "npc"],
        location_id="장안",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )
    state = activate_active_defense(
        state,
        encounter_id="active-fight",
        character_id="player",
        martial_art_id="guard-art",
        technique_id="guard-technique",
        event_id="player-defense-event",
        occurred_at="서기 900년 1월 1일 자시",
        current_shijin=0,
    )

    preparation = get_player_read_model(state)["combat_preparation"]
    active = preparation["active_encounters"][0]
    assert active["encounter_id"] == "active-fight"
    assert active["is_player_turn"] is False
    assert active["current_actor_id"] == "npc"
    assert active["player_ap_remaining"] == 1
    assert active["player_active_defense"] == {
        "martial_art_id": "guard-art",
        "technique_id": "guard-technique",
        "damage_reduction_percent": 30,
        "attacks_remaining": 2,
    }
    assert active["opponents"][0]["known_information"][0]["summary"] == "상대는 검술을 익혔다는 소문"
    assert "hidden-opponent-secret" not in str(preparation)
    assert "999" not in str(preparation)

def test_player_read_model_exposes_only_own_confirmed_death_and_choices():
    state = base_state()
    event = EventRecord(
        event_id="player-death-event",
        occurred_at=format_world_datetime(state.world_tick_shijin),
        location="장안",
        cause="전투 중 치명상",
        related_entities=["player"],
        event_type="사망",
        result="전투 중 치명상",
    )
    dead = record_player_death(
        state, death_id="player-death", cause="전투 중 치명상",
        event=event, current_shijin=state.world_tick_shijin,
    )
    view = get_player_read_model(dead)
    assert view["player_death"]["is_dead"] is True
    assert view["player_death"]["cause"] == "전투 중 치명상"
    assert view["player_death"]["available_choices"] == [
        "end_run", "rollback_latest_verified_save"
    ]
    assert view["player_death"]["automatic_inheritance"] is False



def test_player_view_never_exposes_private_npc_leaks_or_counterintelligence_events():
    state = base_state()
    source_event = EventRecord(
        event_id="view-private-source", occurred_at="시각",
        related_entities=["private-subject"], event_type="비밀 정보",
        information_visibility="비공개",
    )
    public_source_event = EventRecord(
        event_id="view-public-source", occurred_at="시각",
        related_entities=["player", "public-subject"], event_type="공개 정보",
        result="공개적으로 확인된 사실", information_visibility="공개",
    )
    private_leak_event = EventRecord(
        event_id="view-private-leak", occurred_at="시각",
        related_entities=["player", "npc", "npc2", "opaque-transmission"],
        witnesses=["player"], event_type="정보 전달",
        result="유출", information_visibility="비공개",
    )
    private_detection_event = EventRecord(
        event_id="view-private-detection", occurred_at="시각",
        related_entities=["player", "npc"], witnesses=["player"],
        event_type="NPC 정보 유출 탐지",
        result="비공개 유출 탐지", information_visibility="비공개",
    )
    private_source = InformationRecord(
        information_id="view-private-info", subject_id="private-subject",
        source_event_id=source_event.event_id, confidence="확인",
        visibility="비공개", summary="내부 비밀", known_by=["npc"],
    )
    leaked_copy = InformationRecord(
        information_id="view-private-leak-copy", subject_id="private-subject",
        source_event_id=source_event.event_id, confidence="소문",
        visibility="비공개", summary="유출된 내부 비밀", known_by=["npc", "npc2"],
    )
    public_info = InformationRecord(
        information_id="view-public-info", subject_id="public-subject",
        source_event_id=public_source_event.event_id, confidence="확인",
        visibility="공개", summary="공개적으로 확인된 사실", known_by=["npc"],
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "events": [source_event, public_source_event, private_leak_event, private_detection_event],
        "information": [private_source, leaked_copy, public_info],
    })

    view = get_player_read_model(state)

    assert [item["information_id"] for item in view["known_information"]] == [public_info.information_id]
    assert [item["information_id"] for item in view["public_rumors"]] == [public_info.information_id]
    chronicle_ids = {event["event_id"] for event in view["chronicle"]}
    assert "view-public-source" in chronicle_ids
    assert "view-private-leak" not in chronicle_ids
    assert "view-private-detection" not in chronicle_ids


def test_read_model_exposes_only_direct_travel_destinations_from_player_location():
    base = base_state()
    routes = [
        TravelRouteRecord(
            route_id="route-a-b",
            origin_location_id="장안",
            destination_location_id="낙양",
            segments=[TravelSegmentRecord(
                origin_location_id="장안",
                destination_location_id="낙양",
                distance_li=10,
                travel_time_shijin=2,
                travel_mode="도보",
            )],
        ),
        TravelRouteRecord(
            route_id="route-a-c-1",
            origin_location_id="장안",
            destination_location_id="소주",
            segments=[TravelSegmentRecord(
                origin_location_id="장안",
                destination_location_id="소주",
                distance_li=8,
                travel_time_shijin=2,
                travel_mode="도보",
            )],
        ),
        TravelRouteRecord(
            route_id="route-a-c-2",
            origin_location_id="장안",
            destination_location_id="소주",
            segments=[TravelSegmentRecord(
                origin_location_id="장안",
                destination_location_id="소주",
                distance_li=12,
                travel_time_shijin=3,
                travel_mode="도보",
            )],
        ),
        TravelRouteRecord(
            route_id="route-c-d",
            origin_location_id="소주",
            destination_location_id="항주",
            segments=[TravelSegmentRecord(
                origin_location_id="소주",
                destination_location_id="항주",
                distance_li=5,
                travel_time_shijin=1,
                travel_mode="도보",
            )],
        ),
    ]
    state = GameState.model_validate({
        **base.model_dump(),
        "travel_routes": [route.model_dump() for route in routes],
    })

    destinations = get_player_read_model(state)["direct_travel_destinations"]

    assert destinations == [
        {"location_id": "낙양", "route_count": 1},
        {"location_id": "소주", "route_count": 2},
    ]


def test_nearby_known_npcs_only_exposes_public_profiles_for_living_npcs_at_player_location():
    state = base_state()
    dead_npc = CharacterRecord(
        character_id="dead-npc",
        name="사망한 인물",
        location="장안",
        life_status={"status": "사망", "cause": "기록된 사망", "died_at_shijin": 0, "event_id": "death-event"},
        hp=0,
    )
    state = GameState.model_validate({
        **state.model_dump(),
        "npcs": [
            CharacterRecord(character_id="npc", name="NPC", location="장안"),
            CharacterRecord(character_id="npc2", name="다른 NPC", location="낙양"),
            dead_npc,
        ],
        "events": [
            EventRecord(
                event_id="death-event",
                occurred_at=format_world_datetime(0),
                location="장안",
                related_entities=["dead-npc"],
                event_type="사망",
                result="기록된 사망",
            ),
        ],
        "deaths": [
            DeathRecord(
                death_id="death-dead-npc",
                character_id="dead-npc",
                cause="기록된 사망",
                occurred_at_shijin=0,
                event_id="death-event",
            ),
        ],
        "records_and_codex": {
            "public_npc_profiles": {
                "npc": {
                    "alias": "백의객",
                    "public_profile": "플레이어가 확인한 공개 인물 소개",
                    "hidden_stats": {"STR": 999},
                    "private_schedule": "비공개 일정",
                },
                "npc2": {
                    "alias": "낙양객",
                    "public_profile": "다른 지역에 있는 공개 인물",
                },
                "dead-npc": {
                    "alias": "고인",
                    "public_profile": "사망한 인물의 공개 기록",
                },
                "unknown-hidden-npc": {
                    "alias": "미확인",
                    "public_profile": "실제 NPC 명부에 없는 인물",
                },
            }
        },
    })

    nearby = get_player_read_model(state)["nearby_known_npcs"]
    assert [item["character_id"] for item in nearby] == ["npc"]
    assert nearby[0]["name"] == "NPC"
    assert nearby[0]["alias"] == "백의객"
    assert "hidden_stats" not in str(nearby)
    assert "private_schedule" not in str(nearby)
    assert "다른 NPC" not in str(nearby)
    assert "사망한 인물" not in str(nearby)
    assert "unknown-hidden-npc" not in str(nearby)
