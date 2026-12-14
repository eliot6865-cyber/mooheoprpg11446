"""Server-authoritative player travel over canonical route records."""
from decimal import Decimal, ROUND_CEILING
from uuid import uuid4

from app.domain.calendar import format_world_datetime
from app.domain.models import EventRecord, GameState
from app.domain.npc_models import PlayerTravelRecord, TravelRouteRecord, TravelSegmentRecord
from app.services.encumbrance import calculate_encumbrance
from app.services.npc_autonomy import _character_is_unable_to_act, _shortest_route_path
from app.services.session import GameSession
from app.services.quest_evidence import attach_quest_evidence_context


def _location_id(location) -> str | None:
    if isinstance(location, str):
        return location
    if isinstance(location, dict):
        value = location.get("location_id")
        if isinstance(value, str):
            return value
        place = location.get("place")
        return place if isinstance(place, str) else None
    return None


def _with_player_location(player, location_id: str):
    if isinstance(player.location, dict):
        return player.model_copy(update={
            "location": {**player.location, "place": location_id, "location_id": location_id}
        })
    return player.model_copy(update={"location": location_id})


class PlayerTravelActions:
    """Player selects a destination; server chooses route and computes travel time."""

    def __init__(self, session: GameSession) -> None:
        if not isinstance(session, GameSession):
            raise TypeError("session must be a trusted GameSession")
        self._session = session

    def start_travel(self, destination_location_id: str, *, quest_id: str | None = None, expected_world_tick: int | None = None) -> GameState:
        if not isinstance(destination_location_id, str) or not destination_location_id.strip():
            raise ValueError("destination location ID is required")

        def transition(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            player = state.player
            origin = _location_id(player.location)
            if origin is None:
                raise ValueError("player current location is not resolved")
            if origin == destination_location_id:
                raise ValueError("player is already at the requested destination")
            if any(item.status == "이동중" for item in state.player_travels):
                raise ValueError("player is already traveling")
            if any(encounter.status == "진행중" and player.character_id in encounter.participant_ids for encounter in state.combat_encounters):
                raise ValueError("player cannot start travel during active combat")
            if _character_is_unable_to_act(state, player):
                raise ValueError("incapacitated player cannot start travel")

            encumbrance = calculate_encumbrance(player, state.items)
            if encumbrance.get("status") != "확정" or encumbrance.get("movement_speed_multiplier") is None:
                raise ValueError("player carried weight is indeterminate; resolve unknown item weights before travel")
            multiplier = Decimal(str(encumbrance["movement_speed_multiplier"]))
            if not multiplier.is_finite() or multiplier <= 0:
                raise ValueError("player movement speed multiplier is invalid")

            adjusted_routes = []
            for route in state.travel_routes:
                adjusted_segments = [
                    segment.model_copy(update={
                        "travel_time_shijin": max(
                            1,
                            int((Decimal(segment.travel_time_shijin) / multiplier).to_integral_value(rounding=ROUND_CEILING)),
                        )
                    })
                    for segment in route.segments
                ]
                adjusted_routes.append(route.model_copy(update={"segments": adjusted_segments}))
            adjacency: dict[str, list[TravelRouteRecord]] = {}
            for route in adjusted_routes:
                adjacency.setdefault(route.origin_location_id, []).append(route)
            for routes in adjacency.values():
                routes.sort(key=lambda item: item.route_id)
            path = _shortest_route_path(adjacency, origin, destination_location_id)
            if path is None:
                raise ValueError("no canonical travel route connects the requested destination")
            route_map = {route.route_id: route for route in adjusted_routes}
            selected_routes = [route_map[route_id] for route_id in path]
            segments = [segment for route in selected_routes for segment in route.segments]
            if not segments:
                raise ValueError("selected travel path has no route segments")

            travel_id = f"player-travel:{uuid4()}"
            travel = PlayerTravelRecord(
                travel_id=travel_id,
                player_id=player.character_id,
                route_ids=list(path),
                origin_location_id=origin,
                destination_location_id=destination_location_id,
                segments=segments,
                started_at_shijin=state.world_tick_shijin,
                elapsed_shijin=0,
                current_location_id=origin,
                distance_traveled_li=Decimal("0"),
                speed_multiplier=multiplier,
                status="이동중",
            )
            event_id = f"player-travel-start:{uuid4()}"
            event = EventRecord(
                event_id=event_id,
                occurred_at=format_world_datetime(state.world_tick_shijin),
                location=origin,
                cause="플레이어의 경로 이동 시작",
                related_entities=[player.character_id, travel_id, *path, destination_location_id],
                event_type="플레이어 이동 시작",
                conditions=[{
                    "origin_location_id": origin,
                    "destination_location_id": destination_location_id,
                    "route_ids": list(path),
                    "distance_li": str(sum((segment.distance_li for segment in segments), Decimal("0"))),
                    "estimated_travel_shijin": sum(segment.travel_time_shijin for segment in segments),
                    "movement_speed_multiplier": str(multiplier),
                }],
                result="이동중",
            )
            updated = GameState.model_validate({
                **state.model_dump(),
                "player": _with_player_location(player, origin).model_dump(),
                "player_travels": [*state.player_travels, travel.model_dump()],
                "events": [*state.events, event.model_dump()],
            })
            return attach_quest_evidence_context(updated, event_ids=[event_id], quest_id=quest_id, actor_id=player.character_id) if quest_id else updated

        return self._session.apply(transition, expected_world_tick=expected_world_tick)

    def stop_travel(self, *, expected_world_tick: int | None = None) -> GameState:
        def transition(state: GameState) -> GameState:
            if state.player is None:
                raise ValueError("player character has not been created")
            index = next((i for i in range(len(state.player_travels) - 1, -1, -1) if state.player_travels[i].status == "이동중"), None)
            if index is None:
                raise ValueError("player has no active travel to stop")
            travel = state.player_travels[index]
            stopped = travel.model_copy(update={"status": "중단"})
            travels = list(state.player_travels)
            travels[index] = stopped
            event = EventRecord(
                event_id=f"player-travel-stop:{uuid4()}",
                occurred_at=format_world_datetime(state.world_tick_shijin),
                location=travel.current_location_id,
                cause="플레이어의 이동 중단",
                related_entities=[state.player.character_id, travel.travel_id],
                event_type="플레이어 이동 중단",
                result="중단",
            )
            return GameState.model_validate({
                **state.model_dump(),
                "player_travels": [item.model_dump() for item in travels],
                "events": [*state.events, event.model_dump()],
            })
        return self._session.apply(transition, expected_world_tick=expected_world_tick)


__all__ = ["PlayerTravelActions"]
