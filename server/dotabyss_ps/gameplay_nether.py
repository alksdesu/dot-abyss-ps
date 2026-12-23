from __future__ import annotations

import copy

from .gameplay_access import require_feature
from .gameplay_battle_session import battle_state
from .gameplay_catalog import GameplayError, number
from .gameplay_delivery import deliver_for_display
from .gameplay_economy import consume
from .gameplay_records import find, put
from .gameplay_routes import route
from .gameplay_stamina import settle_stamina
from .gameplay_statistics import record as statistic
from .gameplay_nether_bags import open_bags, take_stored_bags
from .gameplay_nether_battle import clear_battle, close_battle, depth_material, holds_battle, start_battle
from .gameplay_nether_codes import active_effects, code_rows, fix_code, offer_codes, reload_code
from .gameplay_nether_configuration import capture_configuration, frozen_nether, requested_nether
from .gameplay_nether_events import erosion, resolve_floor, shop_history, update_event, update_shop, upgrade_sphere
from .gameplay_nether_map import MAP_VERSION, generate_map, shift_floors
from .gameplay_nether_mileage import convert_mileage, read_novel
from .gameplay_nether_missions import mission_list, mission_receive, record_return
from .gameplay_nether_party import snapshot_party
from .gameplay_nether_state import (FIRST_NETHER, FLOOR_EROSION, POINT_FIELDS, add_item, clear_items, day, difficulty, ensure, ensure_all,
                                    entry_multiplier, floor_key, held_items, hp_view, meets, milestones, nether_type, optional_rows,
                                    point_view, record, restrictions, reveal_routes, run, scope, selected_floor, shared_state, state, unlock_feature)

CODE_CATEGORIES = {1: "Skill", 2: "Attack", 3: "ErosionResist", 4: "ErosionUp"}


def all_nethers(game, body):
    ensure_all(game)
    return {}


@requested_nether
def listing(game, body):
    record(game, body["m_nether_id"], body["m_nether_map_id"])
    data = state(game)
    if data["run"] is None or data["run"]["settled"]:
        require_feature(game, 5)
    expedition = data["run"]
    shift_floors(game)
    reveal_routes(game)
    stamina = settle_stamina(game.state, game.catalog, game.user_id, game.now)
    return {"t_nether_map_floors": copy.deepcopy(expedition["floors"]) if expedition else [],
            "t_nether_sphere_levels": copy.deepcopy(data["spheres"]), "t_nether_codes": copy.deepcopy(code_rows(game)),
            "party_detail": copy.deepcopy(expedition["party"]) if expedition else None,
            "t_nether_point": point_view(game), "t_nether_characters": hp_view(game),
            "stamina_max": stamina["capacity"], "stamina": stamina["amount"], "shop_histories": shop_history(game)}


@frozen_nether
def pay_entry(game, count):
    count = number(count, 0, 100)
    data, current = state(game), ensure(game)
    today = day(game)
    stacked = scope(game)[0].get("free_max_stack", 0)
    if stacked:
        count = max(1, count)
        covered = min(count, data["free_stack"])
        data["free_stack"] -= covered
        tickets = count - covered
    elif count:
        tickets = count
    else:
        tickets, used = 0, data["free_entries"].get(today, 0)
        if used >= game.rules["nether_free_entries_per_day"]:
            raise GameplayError("No free Nether entries remain today")
        data["free_entries"] = {today: used + 1}
    if tickets:
        consume(game, [{"content_type": 30, "content_id": 200002, "amount": tickets}])
        statistic(game.progress, game.now, 120018, tickets)
    current["used_ticket_day"] += count
    return count


@frozen_nether
def starting_level(game, requested):
    current, selected = ensure(game), scope(game)[1]
    starting = number(requested, 0, selected["max_floor_num"])
    starting = max(1, starting + 1 if starting % 10 == 0 else starting)
    if starting > 1 and (starting - 1 > current["max_cleared_floor_level"]
                         or starting - 1 > point_view(game)["recovery_floor_level"] or (starting - 1) % 10):
        raise GameplayError("Requested Nether starting floor is not unlocked")
    return starting


@frozen_nether
def chosen_difficulty(game, requested):
    requested, current = number(requested, 0, 1000), ensure(game)
    offered = {row["difficulty"] for row in optional_rows(game, "m_nether_map_difficulties") if row["m_nether_map_id"] == current["m_nether_map_id"]}
    if not offered:
        return 0
    if requested not in offered or requested > current["max_cleared_difficulty_level"] + 1:
        raise GameplayError("Requested Nether difficulty is not unlocked")
    return requested


@frozen_nether
def begin(game, body, tickets):
    require_feature(game, unlock_feature(game))
    definition, selected = scope(game, body["m_nether_id"], body["m_nether_map_id"], active=True)
    current, data = ensure(game), state(game)
    if data["run"] and not data["run"]["settled"]:
        raise GameplayError("Finish the current Nether expedition before starting again")
    if battle_state(game)["active"] is not None:
        raise GameplayError("Another battle is already active")
    party_no = number(body["party_no"], 1, 10)
    level = chosen_difficulty(game, body["difficulty_level"])
    party = snapshot_party(game, party_no)
    starting = starting_level(game, body["start_floor_level"])
    paid = pay_entry(game, tickets)
    shared = shared_state(game)
    identifier = shared["next_run_id"]
    floors = generate_map(game, selected["id"], identifier)
    shared["next_run_id"] += 1
    data["run"] = {"id": identifier, "map_id": selected["id"], "map_version": MAP_VERSION, "party_no": party_no, "party": party,
                   "hp": {str(row["m_character_id"]): 1000 for row in party["characters"]}, "floors": floors,
                   "visited": [], "resolved": [], "rewards": [], "code_draws": 0, "code_roll": 0,
                   "shop_purchases": {}, "cleared_count": 0, "event_battle": 0, "last_battle": None,
                   "last_continue": None, "settled": False, "base_score": 0, "bonus_score": 0,
                   "score_multiplier": entry_multiplier(game, paid), "configuration": capture_configuration(game)}
    data["last_result"] = None
    clear_items(game)
    for code in code_rows(game):
        code["amount"] = 0
    current.update(status=2, m_nether_id=definition["id"], m_nether_map_id=selected["id"], difficulty_level=level,
                   m_nether_map_floor_id=0, floor_level=starting - 1, floor_index=2, code_reload=0,
                   erosion_point=0, max_erosion_point=0, m_nether_code_ids=[], last_code_lotte_rarity_type=0,
                   last_code_lotte_category_type=0, roulette_success_count=0,
                   treasure_key=1, hidden_count=0, strong_enemy_count=0, used_ticket=paid, latest_event_number=0)
    current["nether_gold"] = point_view(game)["start_nether_gold"]
    if "t_nether_last_parties" in game.state["records"]:
        put(game.state, "t_nether_last_parties", {"m_nether_type": definition["type"]}, {"party_no": party_no})
    return floors


@requested_nether
def start(game, body):
    floors = begin(game, body, body["use_ticket"])
    reveal_routes(game)
    return {"t_nether_map_floors": copy.deepcopy(floors), "t_nether_characters": hp_view(game)}


@requested_nether
def update(game, body):
    current, data, floor = selected_floor(game, body)
    if current["status"] not in (2, 3):
        raise GameplayError("Nether expedition cannot move in its current state")
    same = (current["floor_level"], current["floor_index"]) == (floor["floor_level"], floor["floor_index"])
    if not same:
        if current["status"] == 3 and current["floor_level"] % 10 == 0:
            raise GameplayError("Confirm Nether continuation before leaving the checkpoint")
        if current["m_nether_code_ids"]:
            raise GameplayError("Choose the pending Nether code before moving")
        previous_key = f"{current['floor_level']}:{current['floor_index']}"
        if current["m_nether_map_floor_id"] and previous_key not in data["resolved"]:
            raise GameplayError("Complete the current Nether floor before moving")
        if floor["floor_level"] != current["floor_level"] + 1:
            raise GameplayError("Nether floors cannot be skipped or rewound")
        if current["m_nether_map_floor_id"] and current["m_nether_map_floor_id"] not in floor["m_nether_map_floor_prev_ids"]:
            raise GameplayError("Nether floor is not connected to the previous floor")
        conditions = restrictions(game, floor)
        if not all(meets(game, restriction) for restriction in conditions):
            raise GameplayError("Nether secret floor requirement is not met")
        current.update(m_nether_map_floor_id=floor["m_nether_map_floor_id"], floor_level=floor["floor_level"], floor_index=floor["floor_index"], latest_event_number=0, roulette_success_count=0)
        data["visited"].append(floor_key(floor))
        if conditions:
            current["hidden_count"] += 1
            floor["is_hidden"] = 0
        erosion(game, difficulty(game, FLOOR_EROSION, 1))
        kind = game.catalog.get("m_nether_map_floors", floor["m_nether_map_floor_id"])["type"]
        if kind in (6, 8):
            resolve_floor(game, floor)
    opened = reveal_routes(game)
    return {"t_nether_map_floors": copy.deepcopy(data["floors"]), "t_nether_map_floor": opened}


@frozen_nether
def secure_items(game, selections):
    if not isinstance(selections, list) or len(selections) > point_view(game)["lock_reward"]:
        raise GameplayError("Nether protected-item selection exceeds the unlocked capacity")
    seen = set()
    protected = {row["m_item_id"] for row in held_items(game, True) if row["amount"]}
    for selection in selections:
        if not isinstance(selection, dict) or set(selection) != {"m_item_id", "amount"}:
            raise GameplayError("Invalid protected Nether item", 400, 4007)
        identifier, amount = number(selection["m_item_id"]), number(selection["amount"])
        item = find(game.state, "t_nether_items", m_item_id=identifier, m_nether_id=ensure(game)["m_nether_id"])
        if identifier in seen or item is None or item["amount"] < amount:
            raise GameplayError("Protected Nether item is not available")
        seen.add(identifier)
        protected.add(identifier)
        if len(protected) > point_view(game)["lock_reward"]:
            raise GameplayError("Nether protected inventory is at capacity")
        item["amount"] -= amount
        add_item(game, identifier, amount, locked=True)


@requested_nether
def continue_run(game, body):
    from .gameplay_receipts import operation_digest

    current = record(game, body["m_nether_id"], body["m_nether_map_id"])
    data = run(game, active=False)
    target = number(body["floor_level"], 0, scope(game)[1]["max_floor_num"])
    if target not in (current["floor_level"], current["floor_level"] + 1, current["continuance_floor_level"]):
        raise GameplayError("Nether continuation floor does not match the saved expedition")
    digest = operation_digest("api/nether/continue", "POST", body)
    if current["status"] == 2:
        if data.get("last_continue") == digest:
            return {}
        raise GameplayError("Nether expedition is already in progress")
    if current["status"] not in (3, 6, 7) or data["settled"]:
        raise GameplayError("Nether expedition cannot be continued")
    if battle_state(game)["active"] is not None:
        raise GameplayError("Another battle is still active")
    secure_items(game, body["lock_items"])
    paid = pay_entry(game, body["use_ticket"])
    data["score_multiplier"] = entry_multiplier(game, paid)
    current["used_ticket"] += paid
    if current["status"] == 7:
        data["hp"] = {key: 1000 for key in data["hp"]}
    current["status"] = 2
    data["last_continue"] = digest
    return {}


@requested_nether
def cancel(game, body):
    data, current = state(game), record(game, body["m_nether_id"], body["m_nether_map_id"])
    if holds_battle(game):
        battle_state(game)["active"] = None
    data["run"] = None
    current.update(status=1, floor_level=0, floor_index=2, m_nether_map_floor_id=0, m_nether_code_ids=[])
    clear_items(game)
    for code in code_rows(game):
        code["amount"] = 0
    return {}


@frozen_nether
def settle_code_points(game):
    data, codes, effects, general = state(game), code_rows(game), active_effects(game), point_view(game)["sphere_point_ratio"]
    marked = bool(milestones(game))
    worth = game.rules["nether_mileage_per_code_level" if marked else "nether_points_per_code"]
    points = {}
    for category, name in CODE_CATEGORIES.items():
        base = sum(row["amount"] for row in codes if game.catalog.get("m_nether_codes", row["m_nether_code_id"])["category"] == category) * worth
        ratio = general + sum(row["effect_parameter_2"] for row in effects if row["effect_type"] == 12 and row["effect_parameter_1"] == category)
        points[name] = base + base * ratio // 1000
    if marked:
        mileage = sum(points.values())
        data["mileage_point"] = number(data["mileage_point"] + mileage, 0, 2 ** 31 - 1)
        return {**dict.fromkeys(points, 0), "Mileage": mileage}
    for field, amount in zip(POINT_FIELDS, points.values()):
        data["points"][field] += amount
    return {**points, "Mileage": 0}


def result_reward(reward):
    # The client reads a null additional_info as zero ids and then shows content 0, so plain items carry their own id there.
    info = reward["additional_info"] or {"t_weapon_id": reward["content_id"]}
    return {**{key: reward[key] for key in ("content_type", "content_id", "amount")}, "additional_info": info}


@requested_nether
def result(game, body):
    current = record(game, body["m_nether_id"], body["m_nether_map_id"])
    data = state(game)
    expedition = run(game, active=False)
    recover = number(body["use_item_flag"], 0, 1)
    if expedition["settled"]:
        return copy.deepcopy(data["last_result"])
    if current["m_nether_code_ids"] or expedition["code_draws"]:
        raise GameplayError("Choose the pending Nether codes before returning")
    if holds_battle(game):
        raise GameplayError("Finish the active battle before returning from Nether")
    lost = current["status"] == 7
    if lost and recover:
        consume(game, [{"content_type": 30, "content_id": 200001, "amount": 1}])
    rewards = [{"content_type": 30, "content_id": row["m_item_id"], "amount": row["amount"]}
               for row in held_items(game, True) if row["amount"]]
    if not lost or recover:
        rewards.extend({"content_type": 30, "content_id": row["m_item_id"], "amount": row["amount"]}
                       for row in held_items(game) if row["amount"])
        rewards.extend(expedition["rewards"])
    score = number(expedition["base_score"] + expedition["bonus_score"], 0, 2 ** 31 - 1)
    code_points = settle_code_points(game)
    data["total_score"] += score
    if nether_type(game) == FIRST_NETHER:
        statistic(game.progress, game.now, 120002, score)
    if not lost:
        record_return(game, expedition)
    displayed = deliver_for_display(game, open_bags(game, take_stored_bags(game) + rewards))
    clear_items(game)
    statistic(game.progress, game.now, 210001)
    statistic(game.progress, game.now, 210001, 1, current["m_nether_id"])
    expedition["settled"] = True
    current["status"] = 8 if not lost else 7
    levels = [row for row in game.catalog.rows("m_nether_result_reward_levels") if row["m_nether_id"] == current["m_nether_id"] and row["total_score"] <= score]
    response = {"result_score": score, "result_boost_score": expedition["bonus_score"], "result_score_bonus": 1,
                "result_rank": max((row["score_level"] for row in levels), default=0),
                "result_rewards": [result_reward(reward) for reward in displayed],
                "t_nether_point": point_view(game), "nether_code_points": code_points}
    data["last_result"] = copy.deepcopy(response)
    return response


@requested_nether
def skip(game, body):
    current, data = record(game, body["m_nether_id"], body["m_nether_map_id"]), state(game)["run"]
    if data is None or data["settled"]:
        begin(game, body, 1)
        return skip(game, {**body, "start_floor_level": current["floor_level"]})
    data = run(game)
    maximum = scope(game)[1]["max_floor_num"]
    starting = number(body["start_floor_level"], 0, maximum)
    number(body["difficulty_level"], 0, 1000)
    if starting not in (current["floor_level"], current["floor_level"] + 1):
        raise GameplayError("Nether skip start does not match the current floor")
    if current["status"] not in (2, 3) or battle_state(game)["active"] is not None or current["m_nether_code_ids"]:
        raise GameplayError("Current Nether floor cannot be skipped")
    if number(body["party_no"], 1, 10) != data["party_no"]:
        raise GameplayError("Nether skip party differs from the frozen expedition party")
    rare = number(body["is_rare"], 0, 1)
    secure_items(game, body["lock_items"])
    if current["status"] == 3:
        paid = pay_entry(game, 1)
        data["score_multiplier"] = entry_multiplier(game, paid)
        current["used_ticket"] += paid
    consume(game, [{"content_type": 30, "content_id": 200008 if rare else 200007, "amount": 1}])
    target = min(maximum, current["floor_level"] + 10)
    for level in range(current["floor_level"] + 1, target + 1):
        floor = next(row for row in data["floors"] if row["floor_level"] == level)
        current.update(floor_level=level, floor_index=floor["floor_index"], m_nether_map_floor_id=floor["m_nether_map_floor_id"])
        data["visited"].append(floor_key(floor))
        resolve_floor(game, floor)
    offer_codes(game, 6 if rare else 3)
    drops = []
    if rare:
        identifier = depth_material(game, target)
        add_item(game, identifier, 10)
        drops = [{"content_type": 31, "content_id": identifier, "amount": 10, "bonus_type": 0, "is_rare_drop": 0, "additional_info": None}]
    reveal_routes(game)
    return {"t_nether_map_floors": copy.deepcopy(data["floors"]), "t_nether_characters": hp_view(game),
            "party_detail": copy.deepcopy(data["party"]), "drops": drops}


NETHER_ROUTES = {
    "api/nether/all": route("GET", "", all_nethers),
    "api/nether": route("GET", "m_nether_id m_nether_map_id", listing),
    "api/nether/start": route("POST", "m_nether_id m_nether_map_id party_no use_ticket start_floor_level difficulty_level", start),
    "api/nether/update": route("POST", "m_nether_id m_nether_map_id floor_level floor_index", update),
    "api/nether/start-battle": route("POST", "m_nether_id m_nether_map_id floor_level floor_index", start_battle),
    "api/nether/clear-battle": route("POST", "m_nether_id m_nether_map_id floor_level floor_index character_hps stage_results", clear_battle),
    "api/nether/close-battle": route("POST", "m_nether_id m_nether_map_id floor_level floor_index", close_battle),
    "api/nether/update-event": route("POST", "m_nether_id m_nether_map_id floor_level floor_index select_number m_nether_code_id", update_event),
    "api/nether/update-shop": route("POST", "m_nether_id m_nether_map_id shop_item_amount", update_shop),
    "api/nether/fix-code": route("POST", "m_nether_id m_nether_map_id m_nether_code_id remove_m_nether_code_id", fix_code),
    "api/nether/reload-code": route("POST", "m_nether_id m_nether_map_id", reload_code),
    "api/nether/upgrade-sphere": route("POST", "m_nether_id m_nether_map_id m_nether_sphere_board_id m_nether_sphere_id current_level", upgrade_sphere),
    "api/nether/continue": route("POST", "m_nether_id m_nether_map_id floor_level use_ticket lock_items", continue_run),
    "api/nether/result": route("POST", "m_nether_id m_nether_map_id use_item_flag", result),
    "api/nether/cancel": route("POST", "m_nether_id m_nether_map_id", cancel),
    "api/nether/skip": route("POST", "m_nether_id m_nether_map_id start_floor_level is_rare party_no lock_items difficulty_level", skip),
    "api/nether/convert-mileage": route("POST", "m_nether_id current_mileage", convert_mileage),
    "api/nether/read-novel": route("POST", "m_novel_other_id", read_novel),
    "api/nether-mission/list": route("GET", "", mission_list),
    "api/nether-mission/reward/receive": route("POST", "m_mission_ids", mission_receive),
}
