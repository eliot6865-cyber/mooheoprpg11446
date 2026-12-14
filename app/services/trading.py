"""Atomic full-stack item trade settlement using explicit negotiated prices."""

from app.domain.models import EventRecord, GameState, TradeOfferRecord, TradeRecord
from app.services.currency import transfer_currency
from app.services.inventory import record_item_transfer


def _location_id(value) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        location_id = value.get("location_id")
        if isinstance(location_id, str):
            return location_id.strip() or None
    return None


def _trade_parties_can_act(state: GameState, *characters) -> bool:
    character_ids = {character.character_id for character in characters}
    if any(character.hp is not None and character.hp <= 0 for character in characters):
        return False
    for character in characters:
        if any(
            (injury.get("incapacitated") if isinstance(injury, dict) else getattr(injury, "incapacitated", False)) is True
            and (injury.get("status") if isinstance(injury, dict) else getattr(injury, "status", None)) != "회복"
            for injury in character.injuries
        ):
            return False
    if any(
        encounter.status == "진행중"
        and character_ids.intersection(encounter.participant_ids)
        for encounter in state.combat_encounters
    ):
        return False
    moving_ids = {
        travel.npc_id for travel in state.npc_travels if travel.status == "이동중"
    } | {
        travel.player_id for travel in state.player_travels if travel.status == "이동중"
    }
    return not character_ids.intersection(moving_ids)


def settle_item_trade(
    state: GameState,
    *,
    trade_id: str,
    buyer_id: str,
    seller_id: str,
    item_id: str,
    amount_wen: int,
    trade_location_id: str,
    buyer_agreed: bool,
    seller_agreed: bool,
    currency_transaction_id: str,
    currency_event_id: str,
    item_event_id: str,
    occurred_at: str,
    current_shijin: int,
) -> GameState:
    """Settle one explicitly agreed full-stack trade as a single state change.

    Price and consent are supplied by the parties/caller. This function does
    not infer market value, negotiate, split stacks, or charge taxes.
    """
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("trade time must match the current world clock")
    if isinstance(amount_wen, bool) or not isinstance(amount_wen, int) or amount_wen <= 0:
        raise ValueError("trade amount must be a positive integer number of wen")
    if buyer_agreed is not True or seller_agreed is not True:
        raise ValueError("both buyer and seller must explicitly agree to the trade")
    if not isinstance(trade_location_id, str) or not trade_location_id.strip():
        raise ValueError("trade location must be a non-empty location ID")
    if not occurred_at.strip():
        raise ValueError("trade occurrence timestamp must be non-empty")
    if any(trade.trade_id == trade_id for trade in state.trades):
        raise ValueError("trade ID already exists")
    matching_offer = next((offer for offer in state.trade_offers if offer.offer_id == trade_id), None)
    if matching_offer is not None:
        raise ValueError("agreed trade offers must be settled by their scheduled NPC action")

    characters = ([state.player] if state.player is not None else []) + state.npcs
    by_id = {character.character_id: character for character in characters}
    buyer = by_id.get(buyer_id)
    seller = by_id.get(seller_id)
    if buyer is None or seller is None:
        raise ValueError("trade references an unknown buyer or seller")
    if not _trade_parties_can_act(state, buyer, seller):
        raise ValueError("trade participants must be present and able to act")
    if buyer_id == seller_id:
        raise ValueError("trade buyer and seller must differ")
    item = next((entry for entry in state.items if entry.item_id == item_id), None)
    if item is None:
        raise ValueError("unknown item")
    if any(
        offer.status == "대기" and offer.item_id == item_id
        for offer in state.trade_offers
    ):
        raise ValueError("item is reserved by a pending trade offer")
    if item.owner_id != seller_id or item.holder_id != seller_id:
        raise ValueError("seller must own and currently hold the entire item stack")
    location = trade_location_id.strip()
    if (
        _location_id(buyer.location) != location
        or _location_id(seller.location) != location
        or _location_id(item.current_location) != location
    ):
        raise ValueError("buyer, seller, and item must be at the same trade location")

    payment_event = EventRecord(
        event_id=currency_event_id,
        occurred_at=occurred_at,
        cause="거래 대금 지급",
        related_entities=[trade_id, buyer_id, seller_id],
        event_type="화폐 이동",
        result=f"{amount_wen}문 지급",
    )
    paid = transfer_currency(
        state,
        transaction_id=currency_transaction_id,
        from_character_id=buyer_id,
        to_character_id=seller_id,
        amount_wen=amount_wen,
        transaction_type="거래",
        event=payment_event,
        current_shijin=current_shijin,
    )
    item_event = EventRecord(
        event_id=item_event_id,
        occurred_at=occurred_at,
        location=location,
        cause="거래에 따른 물품 소유·보유권 이전",
        related_entities=[trade_id, item_id, seller_id, buyer_id],
        event_type="물품 소유·보유 상태 변경",
        result="거래로 소유권 및 보유권 이전",
    )
    transferred = record_item_transfer(
        paid,
        item_id=item_id,
        event=item_event,
        transfer_kind="거래",
        new_owner_id=buyer_id,
        new_holder_id=buyer_id,
        new_location=location,
    )
    trade = TradeRecord(
        trade_id=trade_id,
        buyer_id=buyer_id,
        seller_id=seller_id,
        item_id=item_id,
        quantity=item.quantity,
        amount_wen=amount_wen,
        location_id=location,
        occurred_at_shijin=current_shijin,
        currency_transaction_id=currency_transaction_id,
        currency_event_id=currency_event_id,
        item_event_id=item_event_id,
    )
    updated_offers = [
        offer.model_copy(update={"status": "체결"}) if offer.offer_id == trade_id else offer
        for offer in transferred.trade_offers
    ]
    return GameState.model_validate({
        **transferred.model_dump(),
        "trades": [*transferred.trades, trade.model_dump()],
        "trade_offers": [offer.model_dump() for offer in updated_offers],
    })


def create_trade_offer(
    state: GameState,
    *,
    offer_id: str,
    buyer_id: str,
    seller_id: str,
    item_id: str,
    amount_wen: int,
    location_id: str,
    buyer_agreed: bool,
    seller_agreed: bool,
    offer_event_id: str,
    currency_transaction_id: str,
    currency_event_id: str,
    item_event_id: str,
    occurred_at: str,
    current_shijin: int,
) -> GameState:
    """Record a mutually agreed offer; settlement may occur on a later NPC tick."""
    if isinstance(current_shijin, bool) or not isinstance(current_shijin, int) or current_shijin != state.world_tick_shijin:
        raise ValueError("trade offer time must match the current world clock")
    if isinstance(amount_wen, bool) or not isinstance(amount_wen, int) or amount_wen <= 0:
        raise ValueError("trade offer amount must be a positive integer number of wen")
    if buyer_agreed is not True or seller_agreed is not True:
        raise ValueError("both buyer and seller must explicitly agree to the trade")
    if any(offer.offer_id == offer_id for offer in state.trade_offers):
        raise ValueError("trade offer ID already exists")
    if currency_transaction_id in {tx.transaction_id for tx in state.currency_transactions}:
        raise ValueError("trade offer currency transaction ID is already in use")
    reserved_events = {event.event_id for event in state.events}
    if currency_event_id in reserved_events or item_event_id in reserved_events:
        raise ValueError("trade offer settlement event ID is already in use")
    characters = ([state.player] if state.player is not None else []) + state.npcs
    by_id = {character.character_id: character for character in characters}
    buyer, seller = by_id.get(buyer_id), by_id.get(seller_id)
    if buyer is None or seller is None or buyer_id == seller_id:
        raise ValueError("trade offer references an invalid buyer or seller")
    if not _trade_parties_can_act(state, buyer, seller):
        raise ValueError("trade offer participants must be present and able to act")
    item = next((entry for entry in state.items if entry.item_id == item_id), None)
    if item is None:
        raise ValueError("unknown item")
    if item.owner_id != seller_id or item.holder_id != seller_id:
        raise ValueError("seller must own and currently hold the entire item stack")
    location = location_id.strip() if isinstance(location_id, str) else ""
    if not location or any(
        _location_id(value) != location
        for value in (buyer.location, seller.location, item.current_location)
    ):
        raise ValueError("buyer, seller, and item must be at the same trade location")
    if any(
        offer.status == "대기" and offer.item_id == item_id
        for offer in state.trade_offers
    ):
        raise ValueError("item already has a pending trade offer")
    event = EventRecord(
        event_id=offer_event_id,
        occurred_at=occurred_at,
        location=location,
        cause="쌍방 합의 거래 제안",
        related_entities=[offer_id, item_id, buyer_id, seller_id],
        event_type="거래 제안",
        result=f"{amount_wen}문 합의",
    )
    offer = TradeOfferRecord(
        offer_id=offer_id,
        buyer_id=buyer_id,
        seller_id=seller_id,
        item_id=item_id,
        amount_wen=amount_wen,
        location_id=location,
        created_at_shijin=current_shijin,
        buyer_agreed=True,
        seller_agreed=True,
        status="대기",
        offer_event_id=offer_event_id,
        currency_transaction_id=currency_transaction_id,
        currency_event_id=currency_event_id,
        item_event_id=item_event_id,
    )
    return GameState.model_validate({
        **state.model_dump(),
        "trade_offers": [*state.trade_offers, offer.model_dump()],
        "events": [*state.events, event.model_dump()],
    })



__all__ = ["settle_item_trade", "create_trade_offer"]
