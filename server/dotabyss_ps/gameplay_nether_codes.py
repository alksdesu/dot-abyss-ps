from __future__ import annotations

import copy
import random

from .gameplay_catalog import GameplayError, number
from .gameplay_nether_configuration import frozen_nether, requested_nether
from .gameplay_nether_state import FIRST_NETHER, ensure, nether_type, optional_rows, point_view, record, run
from .gameplay_records import find, put, rows
from .gameplay_statistics import record as statistic

HAPPENING_CODE = 2
HAPPENING_LOTTERY = 10
OPPOSING_CATEGORIES = {1: 2, 2: 1, 3: 4, 4: 3}


@frozen_nether
def code_rows(game):
    identifier = ensure(game)["m_nether_id"]
    return [row for row in rows(game.state, "t_nether_codes") if row["m_nether_id"] == identifier]


@frozen_nether
def owned_levels(game):
    return {row["m_nether_code_id"]: row["amount"] for row in code_rows(game) if row["amount"]}


@frozen_nether
def level_limits(game):
    # The last effect row only previews the level after the highest one.
    limits = {}
    for row in optional_rows(game, "m_nether_code_level_effects"):
        limits[row["m_nether_code_id"]] = max(limits.get(row["m_nether_code_id"], 1), row["level"] - 1)
    return limits


@frozen_nether
def active_effects(game):
    owned = owned_levels(game)
    levels = {(row["m_nether_code_id"], row["level"]): row for row in optional_rows(game, "m_nether_code_level_effects")
              if row["m_nether_code_id"] in owned}
    return [levels.get((identifier, amount)) or game.catalog.get("m_nether_codes", identifier) for identifier, amount in owned.items()]


@frozen_nether
def category_levels(game):
    totals = dict.fromkeys(OPPOSING_CATEGORIES, 0)
    for identifier, amount in owned_levels(game).items():
        totals[game.catalog.get("m_nether_codes", identifier)["category"]] += amount
    return {category: max(0, amount - totals[OPPOSING_CATEGORIES[category]]) for category, amount in totals.items()}


@frozen_nether
def candidates(game, *, happening=False, excluded=0):
    identifier, owned, limits = ensure(game)["m_nether_id"], owned_levels(game), level_limits(game)
    return [row["id"] for row in game.catalog.rows("m_nether_codes") if row["m_nether_id"] == identifier and row["id"] != excluded
            and (row["type"] == HAPPENING_CODE) == happening and owned.get(row["id"], 0) < limits.get(row["id"], 1)]


@frozen_nether
def offer_codes(game, count=1, *, happening=False):
    data, current = run(game), ensure(game)
    data["code_draws"] += count
    if current["m_nether_code_ids"]:
        return
    pool = candidates(game, happening=happening)
    rng = random.Random(f"nether-code:{data['id']}:{data['code_roll']}")
    data["code_roll"] += 1
    current["m_nether_code_ids"] = rng.sample(pool, min(3, len(pool)))
    current["last_code_lotte_rarity_type"] = HAPPENING_LOTTERY if happening and pool else 0
    if not pool:
        data["code_draws"] = 0


@frozen_nether
def offer_pending(game, count=0):
    offer_codes(game, count, happening=ensure(game)["last_code_lotte_rarity_type"] == HAPPENING_LOTTERY)


@frozen_nether
def add_code(game, identifier):
    definition = game.catalog.get("m_nether_codes", number(identifier))
    current = ensure(game)
    if definition["m_nether_id"] != current["m_nether_id"]:
        raise GameplayError("Nether code belongs to another expedition")
    amount = owned_levels(game).get(identifier, 0)
    if amount >= level_limits(game).get(identifier, 1):
        raise GameplayError("Nether code is already at its highest level")
    result = put(game.state, "t_nether_codes", {"m_nether_code_id": identifier}, {
        "m_nether_id": current["m_nether_id"], "m_nether_map_id": current["m_nether_map_id"], "amount": amount + 1}, game.user_id)
    if nether_type(game) == FIRST_NETHER:
        statistic(game.progress, game.now, 120001, 1, definition["category"], identifier, mode="max")
    return result


@frozen_nether
def random_code(game, excluded=0):
    current, data = ensure(game), run(game)
    pool = candidates(game, excluded=excluded)
    if not pool:
        return None
    rng = random.Random(f"nether-event-code:{data['id']}:{current['floor_level']}:{current['floor_index']}:{current['roulette_success_count']}")
    return add_code(game, rng.choice(pool))


def discard(game, identifier):
    owned = find(game.state, "t_nether_codes", m_nether_code_id=identifier, m_nether_id=ensure(game)["m_nether_id"])
    if owned is None or owned["amount"] <= 0:
        raise GameplayError("Nether code to remove is not owned")
    owned["amount"] = 0
    return owned


@requested_nether
def fix_code(game, body):
    current = record(game, body["m_nether_id"], body["m_nether_map_id"])
    data = run(game)
    identifier, removed = number(body["m_nether_code_id"], 0), number(body["remove_m_nether_code_id"], 0)
    if not identifier and removed:
        if len(owned_levels(game)) <= point_view(game)["max_nether_code"]:
            raise GameplayError("Nether codes are within their capacity")
        return {"t_nether_code": None, "remove_t_nether_code": copy.deepcopy(discard(game, removed))}
    if not current["m_nether_code_ids"] or identifier and identifier not in current["m_nether_code_ids"]:
        raise GameplayError("Nether code was not offered")
    if not identifier and current["last_code_lotte_rarity_type"] == HAPPENING_LOTTERY:
        raise GameplayError("A chaos code cannot be declined")
    if removed == identifier and identifier:
        raise GameplayError("A Nether code cannot replace itself")
    if identifier and len({*owned_levels(game), identifier} - {removed}) > point_view(game)["max_nether_code"]:
        raise GameplayError("Nether code capacity is full")
    old = discard(game, removed) if removed else None
    result = add_code(game, identifier) if identifier else None
    current["m_nether_code_ids"] = []
    data["code_draws"] = max(0, data["code_draws"] - 1)
    if data["code_draws"]:
        offer_pending(game)
    else:
        current["last_code_lotte_rarity_type"] = 0
    return {"t_nether_code": copy.deepcopy(result), "remove_t_nether_code": copy.deepcopy(old)}


@requested_nether
def reload_code(game, body):
    current = record(game, body["m_nether_id"], body["m_nether_map_id"])
    run(game)
    if not current["m_nether_code_ids"] or current["code_reload"] >= point_view(game)["max_code_reload"]:
        raise GameplayError("No Nether code redraw is available")
    current["m_nether_code_ids"] = []
    current["code_reload"] += 1
    offer_pending(game)
    return {"t_nether_point": point_view(game)}
