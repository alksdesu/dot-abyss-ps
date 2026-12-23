from __future__ import annotations

import copy
import random

from .gameplay_catalog import GameplayError, number
from .gameplay_nether_codes import HAPPENING_CODE, active_effects, add_code, category_levels, discard, offer_codes, owned_levels, random_code
from .gameplay_nether_configuration import frozen_nether, requested_nether
from .gameplay_nether_map import erosion_limit, goods_near
from .gameplay_economy import consume
from .gameplay_statistics import record as statistic
from .gameplay_nether_state import (FIRST_NETHER, POINT_FIELDS, add_item, ensure, floor_key, hp_view, milestones, nether_type, optional_rows, point_view,
                                    record, reveal_routes, run, selected_floor, state, unlock_feature)

ROULETTE = 15
HIDDEN_CHEST = 11
EQUIPMENT_BAG = 91


@frozen_nether
def grant_local(game, kind, identifier, amount):
    number(amount, 0, 2 ** 31 - 1)
    current, data = ensure(game), run(game)
    if not amount or kind == 0:
        return None
    if kind in (30, 31):
        add_item(game, identifier, amount)
    elif kind == 160:
        if amount != 1:
            raise GameplayError("Nether event code amount is unsupported", 503, 5036)
        return add_code(game, identifier) if identifier else random_code(game)
    elif kind in (165, 166):
        key = "nether_gold" if kind == 165 else "treasure_key"
        current[key] = number(current[key] + amount, 0, 2 ** 31 - 1)
    elif 161 <= kind <= 164:
        key = POINT_FIELDS[kind - 161]
        state(game)["points"][key] = number(state(game)["points"][key] + amount, 0, 2 ** 31 - 1)
    else:
        data["rewards"].append({"content_type": kind, "content_id": identifier, "amount": amount})
    return None


@frozen_nether
def erosion(game, amount):
    current, levels = ensure(game), category_levels(game)
    effects = active_effects(game) + [row for row in game.catalog.rows("m_nether_code_category_skills")
                                      if row["m_nether_id"] == current["m_nether_id"] and levels.get(row["category"], 0) >= row["counter"]]
    modifier = sum(row["effect_parameter_1"] * {6: 1, 7: -1}[row["effect_type"]] for row in effects if row["effect_type"] in (6, 7))
    current["erosion_point"] = min(erosion_limit(game), max(0, current["erosion_point"] + amount + modifier))
    current["max_erosion_point"] = max(current["max_erosion_point"], current["erosion_point"])


@frozen_nether
def apply_event_effect(game, kind, amount):
    data, current = run(game), ensure(game)
    if kind == 0:
        return
    if kind in (1, 2):
        sign = 1 if kind == 1 else -1
        data["hp"] = {key: min(1000, max(0, value + sign * amount)) for key, value in data["hp"].items()}
    elif kind in (3, 4):
        erosion(game, amount * (1 if kind == 3 else -1))
    elif kind in (5, 6):
        key = "nether_gold" if kind == 5 else "treasure_key"
        if current[key] < amount:
            raise GameplayError("Insufficient Nether event resources")
        current[key] -= amount
    elif kind == 7:
        return
    elif kind == 8:
        data["event_battle"] = amount
    elif kind == 9:
        offer_codes(game, amount, happening=True)
    elif kind == 11:
        current["nether_gold"] -= current["nether_gold"] * number(amount, 0, 1000) // 1000
    else:
        raise GameplayError("Nether event effect is not supported", 503, 5036)


def option_available(game, part):
    current, kind, required = ensure(game), part["condition_type"], part["condition_parameter"]
    if kind == 0:
        return True
    if kind in (2, 3):
        held = [game.catalog.get("m_nether_codes", identifier)["type"] == HAPPENING_CODE for identifier in owned_levels(game)]
        return held.count(kind == 2) >= required
    if kind not in (1, 4):
        raise GameplayError("Nether event condition is not supported", 503, 5036)
    return current["nether_gold" if kind == 1 else "treasure_key"] >= required


def bundle_rewards(game, bundle, count, floor):
    # The client is never told what a numbered bundle holds, so it follows what shops sell at the same depth.
    equipment = [row for row in game.catalog.rows("m_items") if row["type"] == EQUIPMENT_BAG]
    sold = goods_near(game, floor["floor_level"])
    pool = [row for row in equipment if row["id"] in sold]
    if not pool:
        raise GameplayError("Nether event bundle has no matching goods", 503, 5036)
    if bundle > 1:
        best = max(row["rarity"] for row in pool)
        series = pool[0]["id"] // 100
        finer = [row for row in equipment if row["id"] // 100 == series and row["rarity"] == best + 1]
        pool = bundle == HIDDEN_CHEST and finer or [row for row in pool if row["rarity"] == best]
    rng = random.Random(f"nether-bundle:{run(game)['id']}:{floor_key(floor)}:{bundle}")
    return [{"content_type": 31, "content_id": rng.choice(pool)["id"], "amount": 1} for _ in range(number(count, 1, 100))]


@frozen_nether
def spin_roulette(game, part, floor):
    table = {row["id"]: row for row in optional_rows(game, "m_nether_floor_event_roulettes")}
    definition = next((table.get(part[f"select_parameter_{index}"]) for index in range(1, 4) if part[f"target_type_{index}"] == ROULETTE), None)
    if definition is None:
        raise GameplayError("Nether roulette is missing", 503, 5036)
    current = ensure(game)

    def ratio():
        return max(definition["min_ratio"], definition["initial_ratio"] - current["roulette_success_count"] * definition["sub_ratio"])

    rng = random.Random(f"nether-roulette:{run(game)['id']}:{floor_key(floor)}:{current['roulette_success_count']}")
    success = rng.randrange(1000) < ratio()
    outcome = game.catalog.get("m_nether_floor_event_parts", part["success_event_part_id" if success else "failure_event_part_id"])
    if success:
        current["roulette_success_count"] += 1
    return outcome, {"is_success": success, "success_count": current["roulette_success_count"], "next_ratio": ratio()}


@frozen_nether
def resolve_floor(game, floor):
    current, data = ensure(game), run(game)
    identity = floor_key(floor)
    if identity not in data["resolved"]:
        data["resolved"].append(identity)
        data["cleared_count"] += 1
        score = game.rules["nether_score_per_floor"]
        data["base_score"] = number(data["base_score"] + score, 0, 2 ** 31 - 1)
        data["bonus_score"] = number(data["bonus_score"] + score * (data["score_multiplier"] - 1), 0, 2 ** 31 - 1)
    current["max_cleared_floor_level"] = max(current["max_cleared_floor_level"], floor["floor_level"])
    current["max_floor_level"] = max(current["max_floor_level"], floor["floor_level"])
    maximum = game.catalog.get("m_nether_maps", current["m_nether_map_id"])["max_floor_num"]
    if floor["floor_level"] >= maximum:
        current["max_cleared_difficulty_level"] = max(current["max_cleared_difficulty_level"], current["difficulty_level"])
    current["status"] = 8 if floor["floor_level"] >= maximum else 3 if floor["floor_level"] % 10 == 0 else 2
    if floor["floor_level"] % 10 == 0:
        current["continuance_floor_level"] = floor["floor_level"]
    statistic(game.progress, game.now, 210000, current["max_cleared_floor_level"], current["m_nether_id"], mode="max")
    if nether_type(game) == FIRST_NETHER:
        statistic(game.progress, game.now, 120000, current["max_cleared_floor_level"], mode="max")
    if not any(data["hp"].values()):
        current["status"] = 7


def replace_with_battle(game, floor, target_id):
    current, data = ensure(game), run(game)
    target = game.catalog.get("m_nether_map_floors", target_id)
    candidates = [row for row in game.catalog.rows("m_nether_floor_battles") if row["m_nether_map_floor_id"] == target["id"]]
    if not candidates:
        raise GameplayError("Nether event battle floor has no battle binding", 503, 5036)
    previous_id = floor["m_nether_map_floor_id"]
    for following in data["floors"]:
        if following["floor_level"] == floor["floor_level"] + 1:
            following["m_nether_map_floor_prev_ids"] = [target["id"] if identifier == previous_id else identifier
                                                      for identifier in following["m_nether_map_floor_prev_ids"]]
    floor.update(m_nether_map_floor_id=target["id"], extend_id=min(candidates, key=lambda row: row["id"])["id"])
    current["m_nether_map_floor_id"] = target["id"]
    data["event_battle"] = 0


@requested_nether
def update_event(game, body):
    current, data, floor = selected_floor(game, body)
    if (current["floor_level"], current["floor_index"]) != (floor["floor_level"], floor["floor_index"]):
        raise GameplayError("Enter the Nether event floor before selecting an option")
    response = {"t_nether_map_floor": None, "t_nether_code": None, "grant_contents": [], "roulette": None}
    if floor_key(floor) in data["resolved"]:
        return {"t_nether_characters": hp_view(game), **response}
    definition = game.catalog.get("m_nether_map_floors", floor["m_nether_map_floor_id"])
    if definition["type"] not in (4, 5, 7):
        raise GameplayError("Selected Nether floor is not an event")
    event = game.catalog.get("m_nether_floor_events", floor["extend_id"])
    choice = number(body["select_number"], 1, 4)
    part_id = event[f"m_nether_floor_event_part_id_{choice}"]
    if not part_id:
        raise GameplayError("Nether event option does not exist")
    part = game.catalog.get("m_nether_floor_event_parts", part_id)
    if not option_available(game, part):
        raise GameplayError("Nether event option requirements are not met")
    if current["m_nether_code_ids"]:
        raise GameplayError("Choose the pending Nether code before selecting an option")
    if any(part[f"target_type_{index}"] == ROULETTE for index in range(1, 4)):
        part, response["roulette"] = spin_roulette(game, part, floor)
    code_id = number(body["m_nether_code_id"], 0)
    replacing = any(part[f"target_type_{index}"] == 7 for index in range(1, 4))
    if replacing or part["content_type"] == 160 and code_id > 0:
        discard(game, code_id)
    elif code_id:
        raise GameplayError("This Nether event does not transform a code", 400, 4007)
    for index in range(1, 4):
        apply_event_effect(game, part[f"target_type_{index}"], part[f"select_parameter_{index}"])
    code = grant_local(game, part["content_type"], part["content_id"], part["amount"])
    if part.get("m_nether_floor_event_part_content_id"):
        response["grant_contents"] = bundle_rewards(game, part["m_nether_floor_event_part_content_id"], part["m_nether_floor_event_part_amount"], floor)
        for reward in response["grant_contents"]:
            grant_local(game, reward["content_type"], reward["content_id"], reward["amount"])
    if replacing:
        code = random_code(game, code_id)
    if data.get("event_battle"):
        current["latest_event_number"] = choice
        replace_with_battle(game, floor, data["event_battle"])
    elif not (response["roulette"] and response["roulette"]["is_success"]):
        current["latest_event_number"] = choice
        resolve_floor(game, floor)
    response.update(t_nether_map_floor=reveal_routes(game), t_nether_code=copy.deepcopy(code))
    return {"t_nether_characters": hp_view(game), **response}


@requested_nether
def update_shop(game, body):
    current, data = record(game, body["m_nether_id"], body["m_nether_map_id"]), run(game)
    floor = next((row for row in data["floors"] if row["floor_level"] == current["floor_level"] and row["floor_index"] == current["floor_index"]), None)
    if floor is None or game.catalog.get("m_nether_map_floors", floor["m_nether_map_floor_id"])["type"] != 6:
        raise GameplayError("No Nether shop is open")
    requested = body["shop_item_amount"]
    if not isinstance(requested, list) or not 1 <= len(requested) <= 100:
        raise GameplayError("Invalid Nether shop basket", 400, 4007)
    seen = set()
    for selected in requested:
        if not isinstance(selected, dict) or set(selected) != {"m_nether_floor_shop_content_id", "amount"}:
            raise GameplayError("Invalid Nether shop item", 400, 4007)
        identifier, amount = number(selected["m_nether_floor_shop_content_id"]), number(selected["amount"], 1, 100)
        if identifier in seen:
            raise GameplayError("Duplicate Nether shop item", 400, 4007)
        seen.add(identifier)
        item = game.catalog.get("m_nether_floor_shop_contents", identifier)
        if item["m_nether_floor_shop_id"] != floor["extend_id"]:
            raise GameplayError("Item does not belong to the current Nether shop")
        key = f"{floor_key(floor)}:{identifier}"
        bought = data["shop_purchases"].get(key, 0)
        if bought + amount > 1:
            raise GameplayError("Nether shop item has already been purchased")
        currency = {165: "nether_gold", 166: "treasure_key"}.get(item["consume_content_type"])
        if currency is None:
            raise GameplayError("Unsupported Nether shop currency", 503, 5036)
        cost = item["consume_amount"] * amount
        if current[currency] < cost:
            raise GameplayError("Insufficient Nether shop currency")
        current[currency] -= cost
        grant_local(game, item["content_type"], item["content_id"], item["amount"] * amount)
        data["shop_purchases"][key] = bought + amount
    return {"shop_histories": shop_history(game)}


@frozen_nether
def shop_history(game):
    data = state(game)["run"]
    if not data:
        return []
    current = ensure(game)
    prefix = f"{current['floor_level']}:{current['floor_index']}:"
    return [{"m_nether_floor_shop_content_id": int(key.rsplit(":", 1)[1]), "amount": amount}
            for key, amount in data["shop_purchases"].items() if key.startswith(prefix)]


@requested_nether
def upgrade_sphere(game, body):
    from .gameplay_access import require_feature

    require_feature(game, unlock_feature(game))
    current = record(game, body["m_nether_id"], body["m_nether_map_id"])
    if milestones(game):
        raise GameplayError("This Nether has no research board")
    definition = game.catalog.get("m_nether_spheres", number(body["m_nether_sphere_id"]))
    board_id = number(body["m_nether_sphere_board_id"])
    board = game.catalog.get("m_nether_sphere_boards", board_id)
    if definition["m_nether_sphere_board_id"] != board_id:
        raise GameplayError("Nether sphere belongs to another board")
    data = state(game)
    existing = next((row for row in data["spheres"] if row["m_nether_sphere_board_id"] == board_id and row["type"] == definition["type"]), None)
    level = existing["level"] if existing else 0
    if number(body["current_level"], 0) != level or definition["level"] != level + 1:
        raise GameplayError("Nether sphere level changed or cannot be skipped")
    acquired = {(row["m_nether_sphere_board_id"], row["type"]): row["level"] for row in data["spheres"]}
    if definition["type"] == 10:
        branches = [row for row in game.catalog.rows("m_nether_spheres")
                    if row["m_nether_sphere_board_id"] == board_id and row["type"] != 10]
        if any(acquired.get((board_id, row["type"]), 0) < row["level"] for row in branches):
            raise GameplayError("Complete the Nether sphere board before unlocking its center")
    elif level == 0:
        previous = [row for row in game.catalog.rows("m_nether_sphere_boards")
                    if row["display_order"] < board["display_order"]]
        if previous and not acquired.get((max(previous, key=lambda row: row["display_order"])["id"], 10), 0):
            raise GameplayError("Unlock the previous Nether sphere board center first")
    costs = [row for row in game.catalog.rows("m_nether_sphere_costs") if row["m_nether_sphere_id"] == definition["id"]]
    ordinary = []
    for cost in costs:
        kind, amount = cost["content_type"], cost["require_amount"]
        if 161 <= kind <= 164:
            field = POINT_FIELDS[kind - 161]
            if data["points"][field] < amount:
                raise GameplayError("Insufficient Nether research points")
            data["points"][field] -= amount
        else:
            ordinary.append({"content_type": kind, "content_id": cost["content_id"], "amount": amount})
    consume(game, ordinary)
    if existing is None:
        existing = {"id": max((row["id"] for row in data["spheres"]), default=0) + 1, "user_id": game.user_id,
                    "m_nether_id": current["m_nether_id"], "m_nether_sphere_board_id": board_id,
                    "type": definition["type"], "created_at": game.now.isoformat()}
        data["spheres"].append(existing)
    existing.update(level=definition["level"], updated_at=game.now.isoformat())
    return {"t_nether_sphere_level": copy.deepcopy(existing), "t_nether_point": point_view(game)}
