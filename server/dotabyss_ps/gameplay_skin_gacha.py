from __future__ import annotations

import secrets

from .gameplay_catalog import GameplayError, available, number
from .gameplay_delivery import deliver_for_display
from .gameplay_economy import consume
from .gameplay_gacha import gacha_state
from .gameplay_records import rows
from .gameplay_routes import route
from .gameplay_wallet import timestamp


def stocked(game, identifier):
    return sorted((row for row in game.catalog.rows("m_skin_gacha_contents") if row["m_skin_gacha_id"] == identifier), key=lambda row: row["id"])


def validate_drawn(contents, drawn):
    known = {str(row["id"]): row for row in contents}
    if not isinstance(drawn, dict) or set(drawn) - set(known):
        raise GameplayError("Stored skin gacha inventory does not match its master")
    for key, count in drawn.items():
        number(count, 1, known[key]["slot_count"])


def skin_gacha(game, identifier):
    definition = game.catalog.get("m_skin_gachas", number(identifier))
    if not available(definition, game.now, "begin_at", "end_at"):
        raise GameplayError("Skin gacha is outside its available period")
    contents = stocked(game, definition["id"])
    costs = {row["draw_no"]: row["ticket_amount"] for row in game.catalog.rows("m_skin_gacha_costs")
             if row["m_skin_gacha_id"] == definition["id"]}
    slots = sum(row["slot_count"] for row in contents)
    if not contents or set(costs) != set(range(1, slots + 1)):
        raise GameplayError("Skin gacha settings are incomplete", 503, 5036)
    drawn = gacha_state(game).setdefault("skin", {}).setdefault(str(definition["id"]), {})
    validate_drawn(contents, drawn)
    return definition, contents, costs, drawn


def remaining(content, drawn):
    return content["slot_count"] - drawn.get(str(content["id"]), 0)


def candidates(contents, drawn):
    draw_no = sum(drawn.values()) + 1
    return [row for row in contents if remaining(row, drawn) and row["unlock_draw_no"] <= draw_no]


def state_view(costs, drawn):
    total = sum(drawn.values())
    return {"total_draw_count": total, "next_draw_no": total + 1 if total + 1 in costs else None,
            "next_ticket_amount": costs.get(total + 1), "is_completed": int(total == len(costs))}


def content_view(content, drawn):
    return {"m_skin_gacha_content_id": content["id"], "drawn_count": drawn.get(str(content["id"]), 0)}


def held_tickets(game, definition):
    kind, identifier = definition["ticket_content_type"], definition["ticket_content_id"]
    if kind == 33:
        return sum(row["amount"] for row in rows(game.state, "t_limited_items")
                   if row["m_limited_item_id"] == identifier and timestamp(row["expire_at"]) > game.now)
    if kind == 30:
        return sum(row["amount"] for row in rows(game.state, "t_items") if row["m_item_id"] == identifier)
    raise GameplayError("Unsupported skin gacha ticket", 503, 5036)


def status(game, body):
    _, contents, costs, drawn = skin_gacha(game, body["m_skin_gacha_id"])
    return {"t_skin_gacha_contents": [content_view(row, drawn) for row in contents], "state": state_view(costs, drawn)}


def execute(game, body):
    definition, contents, costs, drawn = skin_gacha(game, body["m_skin_gacha_id"])
    draw_no = sum(drawn.values()) + 1
    if draw_no not in costs:
        raise GameplayError("Skin gacha has no prizes left")
    pool = candidates(contents, drawn)
    if not pool:
        raise GameplayError("Skin gacha has no prize unlocked for this draw", 503, 5036)
    price = costs[draw_no]
    consume(game, [{"content_type": definition["ticket_content_type"], "content_id": definition["ticket_content_id"], "amount": price}])
    prize = secrets.SystemRandom().choices(pool, weights=[row["weight"] * remaining(row, drawn) for row in pool], k=1)[0]
    drawn[str(prize["id"])] = drawn.get(str(prize["id"]), 0) + 1
    received = deliver_for_display(game, [{key: prize[key] for key in ("content_type", "content_id", "amount")}])[0]
    return {"m_skin_gacha_content_id": prize["id"], "grade": prize["grade"], "consumed_ticket_amount": price,
            "received_content": {"content_type": received["content_type"], "content_id": received["content_id"], "amount": received["amount"],
                                 "additional_info": received["additional_info"], "origin_content": received.get("origin_content")},
            "t_skin_gacha_content": content_view(prize, drawn), "state": state_view(costs, drawn)}


def rates(game, body):
    _, contents, _, drawn = skin_gacha(game, body["m_skin_gacha_id"])
    pool = {row["id"] for row in candidates(contents, drawn)}
    base = sum(row["weight"] * row["slot_count"] for row in contents)
    current = sum(row["weight"] * remaining(row, drawn) for row in contents if row["id"] in pool)
    return {"rates": [{"m_skin_gacha_content_id": row["id"], "base_rate": row["weight"] * row["slot_count"] * 100 / base,
                       "current_rate": row["weight"] * remaining(row, drawn) * 100 / current if row["id"] in pool else 0.0}
                      for row in contents]}


def ticket_lineups(game):
    if "m_skin_gacha_ticket_lineups" not in game.catalog.tables:
        return set()
    return {row["m_payment_lineup_id"] for row in game.catalog.rows("m_skin_gacha_ticket_lineups")}


def ticket_shop(game, body):
    from .gameplay_shop import count_entry, lineup_allowed, lineup_payment

    definition, _, costs, drawn = skin_gacha(game, body["m_skin_gacha_id"])
    owned = held_tickets(game, definition)
    required = sum(amount for draw_no, amount in costs.items() if draw_no > sum(drawn.values()))
    lineups = []
    for binding in sorted(game.catalog.rows("m_skin_gacha_ticket_lineups"), key=lambda row: row["id"]):
        if binding["m_skin_gacha_id"] != definition["id"]:
            continue
        lineup = game.catalog.get("m_payment_lineups", binding["m_payment_lineup_id"])
        payment = lineup_payment(game, lineup) if lineup_allowed(game, lineup["id"]) and available(lineup, game.now) else None
        count = count_entry(game, payment, lineup["available_type"])["count"] if payment else 0
        lineups.append({"m_payment_lineup_id": lineup["id"], "payment_count": count,
                        "is_purchasable": int(payment is not None and not (lineup["available_type"] and count >= lineup["available_count"]))})
    return {"m_skin_gacha_id": definition["id"], "owned_ticket_amount": owned, "remaining_required_amount": required,
            "shortage_amount": max(0, required - owned), "lineups": lineups}


SKIN_GACHA_ROUTES = {
    "api/skin-gacha/status": route("POST", "m_skin_gacha_id", status),
    "api/skin-gacha/exec": route("POST", "m_skin_gacha_id", execute),
    "api/skin-gacha/rates/{0}": route("GET", "m_skin_gacha_id", rates, "m_skin_gacha_id"),
    "api/skin-gacha/ticket-shop/lineup/{0}": route("GET", "m_skin_gacha_id", ticket_shop, "m_skin_gacha_id"),
}
