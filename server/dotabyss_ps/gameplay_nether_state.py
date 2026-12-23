from __future__ import annotations

import copy
from datetime import date, timedelta

from .gameplay_catalog import GameplayError, available, number
from .gameplay_nether_configuration import frozen_nether, select_nether, selected_nether
from .gameplay_receipts import feature_data
from .gameplay_records import find, put, rows

POINT_FIELDS = ("sphere_skill_point", "sphere_attack_point", "sphere_erosion_resist_point", "sphere_erosion_up_point")
ACTIVE_STATUSES = (2, 3, 5, 6)
FIRST_NETHER, SECOND_NETHER = 1, 2
UNLOCK_FEATURES = {FIRST_NETHER: 5, SECOND_NETHER: 1012}
CODE_LIMIT, FLOOR_EROSION = 4, 5
NETHER_PROGRESS_FIELDS = ("difficulty_level", "max_cleared_difficulty_level", "last_code_lotte_rarity_type",
                          "last_code_lotte_category_type", "roulette_success_count")
SHARED_FIELDS = {"next_run_id", "ticket_claims", "ticket_day", "nethers"}
ENTRY_FIELDS = {"run", "points", "total_score", "spheres", "free_entries", "last_result",
                "mileage_point", "received_mileage_point", "free_stack", "free_stack_day"}
POINT_EFFECTS = {1: "max_nether_code", 2: "extra_drop_ratio", 3: "sphere_point_ratio", 4: "start_nether_gold",
                 10: "lock_reward", 11: "max_code_reload", 20: "recovery_floor_level"}


def shared_state(game):
    data = feature_data(game, "nether")
    data.setdefault("next_run_id", 1)
    data.setdefault("ticket_claims", {})
    data.setdefault("ticket_day", day(game))
    if "nethers" not in data:
        entry = {key: data.pop(key) for key in ENTRY_FIELDS if key in data}
        owner = next((row["m_nether_id"] for row in rows(game.state, "t_nethers")), selected_nether(game))
        data["nethers"] = {str(owner): entry} if entry else {}
    if set(data) != SHARED_FIELDS or not isinstance(data["nethers"], dict):
        raise GameplayError("Stored Nether progress is invalid")
    if data["ticket_day"] != day(game):
        for record in rows(game.state, "t_nethers"):
            record["used_ticket_day"] = 0
        data["ticket_day"] = day(game)
    number(data["next_run_id"], 1, 2 ** 31 - 1)
    if not isinstance(data["ticket_claims"], dict):
        raise GameplayError("Stored Nether ticket claims are invalid")
    for amount in data["ticket_claims"].values():
        number(amount, 0, 2 ** 31 - 1)
    return data


def state(game):
    nethers, identifier = shared_state(game)["nethers"], selected_nether(game)
    if identifier is None:
        raise GameplayError("Nether is not currently available")
    entry = nethers.setdefault(str(identifier), {})
    for key, value in {"run": None, "points": {key: 0 for key in POINT_FIELDS}, "total_score": 0, "spheres": [], "free_entries": {},
                       "last_result": None, "mileage_point": 0, "received_mileage_point": 0, "free_stack": 0, "free_stack_day": ""}.items():
        entry.setdefault(key, value)
    if set(entry) != ENTRY_FIELDS:
        raise GameplayError("Stored Nether progress is invalid")
    number(entry["total_score"], 0)
    if not isinstance(entry["points"], dict) or set(entry["points"]) != set(POINT_FIELDS):
        raise GameplayError("Stored Nether research points are invalid")
    for amount in (*entry["points"].values(), entry["mileage_point"], entry["received_mileage_point"], entry["free_stack"]):
        number(amount, 0, 2 ** 31 - 1)
    if not isinstance(entry["spheres"], list) or len(entry["spheres"]) > 1000 or not isinstance(entry["free_entries"], dict):
        raise GameplayError("Stored Nether research progress is invalid")
    settle_free_stack(game, entry)
    return entry


@frozen_nether
def settle_free_stack(game, entry):
    definition = game.catalog.get("m_nethers", selected_nether(game))
    today, daily = day(game), definition.get("free_add_stack", 0)
    if not daily or entry["free_stack_day"] == today:
        return
    previous = entry["free_stack_day"]
    days = max(0, (date.fromisoformat(today) - date.fromisoformat(previous)).days) if previous else 1
    # Entries granted above the ceiling survive the daily refill.
    entry["free_stack"] = max(entry["free_stack"], min(definition["free_max_stack"], entry["free_stack"] + days * daily))
    entry["free_stack_day"] = today


@frozen_nether
def scope(game, nether_id=None, map_id=None, *, active=False):
    if nether_id is None:
        nether_id = selected_nether(game)
        if nether_id is None:
            raise GameplayError("Nether is not currently available")
    definition = game.catalog.get("m_nethers", number(nether_id))
    if active and not available(definition, game.now, "open_at", "close_at"):
        raise GameplayError("Nether is not currently available")
    if map_id is None:
        maps = [row for row in game.catalog.rows("m_nether_maps") if row["m_nether_id"] == definition["id"]]
        if not maps:
            raise GameplayError("Nether map master is missing", 503, 5036)
        selected = min(maps, key=lambda row: row["id"])
    else:
        selected = game.catalog.get("m_nether_maps", number(map_id))
        if selected["m_nether_id"] != definition["id"]:
            raise GameplayError("Nether map belongs to a different season", 400, 4007)
    return definition, selected


@frozen_nether
def ensure(game):
    definition, selected = scope(game)
    existing = find(game.state, "t_nethers", m_nether_id=definition["id"])
    if existing is not None:
        return existing
    values = {key: 0 for key in ("m_nether_map_floor_id", "floor_level", "max_floor_level", "max_cleared_floor_level",
              "continuance_floor_level", "code_reload", "erosion_point", "nether_gold", "treasure_key",
              "hidden_count", "strong_enemy_count", "used_ticket_day", "latest_event_number", *NETHER_PROGRESS_FIELDS)}
    values.update(status=1, max_erosion_point=0, m_nether_map_id=selected["id"], floor_index=2, used_ticket=1, m_nether_code_ids=[])
    return put(game.state, "t_nethers", {"m_nether_id": definition["id"]}, values, game.user_id)


def available_nethers(game):
    return [select_nether(game, row["id"]) for row in sorted(game.catalog.rows("m_nethers"), key=lambda row: row["id"])
            if available(row, game.now, "open_at", "close_at")]


def ensure_all(game):
    for view in available_nethers(game):
        ensure(view)


@frozen_nether
def nether_type(game):
    return scope(game)[0]["type"]


def unlock_feature(game):
    kind = nether_type(game)
    if kind not in UNLOCK_FEATURES:
        raise GameplayError("This kind of Nether is not supported", 503, 5036)
    return UNLOCK_FEATURES[kind]


@frozen_nether
def record(game, nether_id=None, map_id=None):
    definition, selected = scope(game, nether_id, map_id)
    current = ensure(game)
    if current["m_nether_id"] != definition["id"] or current["m_nether_map_id"] != selected["id"]:
        raise GameplayError("Requested Nether run does not match the current map")
    return current


@frozen_nether
def run(game, *, active=True):
    data = state(game)["run"]
    current = ensure(game)
    if not isinstance(data, dict) or active and (data.get("settled") or current["status"] not in (*ACTIVE_STATUSES, 8)):
        raise GameplayError("No active Nether expedition")
    data.setdefault("base_score", data["cleared_count"] * game.rules["nether_score_per_floor"])
    data.setdefault("bonus_score", 0)
    data.setdefault("score_multiplier", 1)
    repair_event_connection(game, data, current)
    return data


@frozen_nether
def repair_event_connection(game, expedition, current):
    identifier, level = current["m_nether_map_floor_id"], current["floor_level"]
    if not identifier:
        return
    actual = {row["m_nether_map_floor_id"] for row in expedition["floors"] if row["floor_level"] == level}
    following = [row for row in expedition["floors"] if row["floor_level"] == level + 1]
    stale = {value for row in following for value in row["m_nether_map_floor_prev_ids"]} - actual
    if len(stale) != 1 or identifier not in actual:
        return
    previous = next(iter(stale))
    parts = {row[f"m_nether_floor_event_part_id_{index}"] for row in game.catalog.rows("m_nether_floor_events")
             if row["m_nether_map_floor_id"] == previous for index in range(1, 5)} - {0}
    proven = any(part[f"target_type_{index}"] == 8 and part[f"select_parameter_{index}"] == identifier
                 for part in (game.catalog.get("m_nether_floor_event_parts", key) for key in parts)
                 for index in range(1, 4))
    if proven:
        for row in following:
            row["m_nether_map_floor_prev_ids"] = [identifier if value == previous else value
                                                for value in row["m_nether_map_floor_prev_ids"]]


@frozen_nether
def entry_multiplier(game, tickets):
    return 1 + max(0, tickets - 1) * game.rules["nether_score_multiplier_per_extra_ticket"]


@frozen_nether
def restrictions(game, floor):
    return [row for row in game.catalog.rows("m_nether_floor_restricts")
            if row["m_nether_map_floor_id"] == floor["m_nether_map_floor_id"]]


@frozen_nether
def meets(game, restriction):
    current, kind = ensure(game), restriction["restrict_type"]
    if kind == 4:
        value = sum(not ratio for ratio in run(game, active=False)["hp"].values())
    elif kind in (1, 2, 3):
        value = current[{1: "erosion_point", 2: "treasure_key", 3: "nether_gold"}[kind]]
    else:
        raise GameplayError("Nether floor restriction is not supported", 503, 5036)
    return restriction["restrict_param_1"] <= value <= restriction["restrict_param_2"]


@frozen_nether
def reveal_routes(game):
    expedition = state(game)["run"]
    if not expedition or expedition["settled"]:
        return
    current = ensure(game)
    for floor in expedition["floors"]:
        if not floor["is_hidden"] or floor["floor_level"] != current["floor_level"] + 1:
            continue
        if current["m_nether_map_floor_id"] and current["m_nether_map_floor_id"] not in floor["m_nether_map_floor_prev_ids"]:
            continue
        conditions = restrictions(game, floor)
        if conditions and all(meets(game, row) for row in conditions):
            floor["is_hidden"] = 0
            return copy.deepcopy(floor)
    return None


def optional_rows(game, table):
    return game.catalog.rows(table) if table in game.catalog.tables else []


@frozen_nether
def difficulty(game, kind, default):
    current = ensure(game)
    level = max(1, current["difficulty_level"])
    return next((row["parameter_1"] for row in optional_rows(game, "m_nether_map_difficulties")
                 if row["m_nether_map_id"] == current["m_nether_map_id"] and row["difficulty"] == level and row["type"] == kind), default)


@frozen_nether
def milestones(game):
    identifier = selected_nether(game)
    return sorted((row for row in optional_rows(game, "m_nether_mileage_rewards") if row["m_nether_id"] == identifier),
                  key=lambda row: row["id"])


@frozen_nether
def point_view(game):
    data, current = state(game), ensure(game)
    result = {"user_id": game.user_id, "m_nether_id": current["m_nether_id"], **data["points"],
              "max_code_reload": game.rules["nether_initial_code_reloads"],
              "max_nether_code": difficulty(game, CODE_LIMIT, game.rules["nether_initial_code_limit"]),
              "extra_drop_ratio": 0, "sphere_point_ratio": 0, "start_nether_gold": game.rules["nether_starting_gold"],
              "lock_reward": 0, "recovery_floor_level": 0, "total_score": data["total_score"],
              **{key: data[key] for key in ("mileage_point", "received_mileage_point", "free_stack")}}
    effects = [row for row in milestones(game) if row["effect_type"] and row["loop_type"] == 0 and row["point"] <= data["received_mileage_point"]]
    for selected in data["spheres"]:
        effects.extend(row for row in game.catalog.rows("m_nether_spheres")
                       if row["m_nether_sphere_board_id"] == selected["m_nether_sphere_board_id"]
                       and row["type"] == selected["type"] and row["level"] <= selected["level"])
    for definition in effects:
        key = POINT_EFFECTS.get(definition["effect_type"])
        if key is None:
            raise GameplayError("Nether growth effect is not supported", 503, 5036)
        result[key] += definition["effect_parameter_1"]
    return result


@frozen_nether
def hp_view(game):
    data = state(game)["run"]
    if not data:
        return []
    return [{"id": index, "user_id": game.user_id, "m_character_id": int(identifier), "current_hp_ratio": amount}
            for index, (identifier, amount) in enumerate(data["hp"].items(), 1)]


@frozen_nether
def held_items(game, locked=False):
    identifier = selected_nether(game)
    return [row for row in rows(game.state, "t_nether_lock_items" if locked else "t_nether_items") if row["m_nether_id"] == identifier]


@frozen_nether
def add_item(game, item_id, amount, *, locked=False):
    number(amount, 0, 2 ** 31 - 1)
    if not amount:
        return
    game.catalog.get("m_items", number(item_id))
    current = ensure(game)
    table = "t_nether_lock_items" if locked else "t_nether_items"
    keys = {"m_item_id": item_id, "m_nether_id": current["m_nether_id"]}
    item = find(game.state, table, **keys)
    value = number((item["amount"] if item else 0) + amount, 0, 2 ** 31 - 1)
    put(game.state, table, keys, {"m_nether_map_id": current["m_nether_map_id"], "amount": value}, game.user_id)


@frozen_nether
def clear_items(game):
    identifier = selected_nether(game)
    for table in ("t_nether_items", "t_nether_lock_items"):
        held = rows(game.state, table)
        held[:] = [row for row in held if row["m_nether_id"] != identifier]


@frozen_nether
def selected_floor(game, body):
    current = record(game, body["m_nether_id"], body["m_nether_map_id"])
    data = run(game, active=False)
    level, index = number(body["floor_level"], 1, 1000), number(body["floor_index"], 1, 3)
    selected = next((row for row in data["floors"] if row["floor_level"] == level and row["floor_index"] == index), None)
    if selected is None:
        raise GameplayError("Nether floor was not generated for this expedition", 400, 4007)
    return current, data, selected


def floor_key(floor):
    return f"{floor['floor_level']}:{floor['floor_index']}"


def day(game):
    return (game.now - timedelta(hours=5)).date().isoformat()
