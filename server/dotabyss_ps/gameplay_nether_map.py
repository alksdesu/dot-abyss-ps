from __future__ import annotations

import random
from collections import defaultdict

from .gameplay_catalog import GameplayError
from .gameplay_nether_configuration import frozen_nether
from .gameplay_nether_state import ensure, floor_key, state

BATTLE_FLOORS, SHOP_FLOOR, ENTRANCE_FLOOR = (1, 2, 3), 6, 8
SHOPS = ("m_nether_floor_shops", "m_nether_floor_shop_relations", "m_nether_floor_shop_id")
EVENTS = ("m_nether_floor_events", "m_nether_floor_event_relations", "m_nether_floor_event_id")
MAP_VERSION = 2
SHAPE = ("type", "size", "element_type", "min_order", "max_order", "used_count")


class FloorContents:
    def __init__(self, game):
        self.game, self.pools = game, {}

    def pool(self, table, relation, field):
        if table not in self.pools:
            pool, known = defaultdict(list), self.game.catalog.tables[table]
            for row in self.game.catalog.rows(relation) if relation in self.game.catalog.tables else []:
                if row[field] in known:
                    pool[row["m_nether_map_floor_id"]].append((row[field], row["weight"]))
            for row in self.game.catalog.rows(table) if not pool else []:
                pool[row["m_nether_map_floor_id"]].append((row["id"], max(0, row.get("weight", 1))))
            self.pools[table] = pool
        return self.pools[table]

    def draw(self, definition, seed, level, index):
        kind = definition["type"]
        source = (("m_nether_floor_battles", "", "") if kind in BATTLE_FLOORS
                  else SHOPS if kind == SHOP_FLOOR else EVENTS)
        candidates = self.pool(*source)[definition["id"]]
        if not candidates:
            raise GameplayError("Nether floor template has no content", 503, 5036)
        rng = random.Random(f"nether-floor:{seed}:{level}:{index}:{definition['id']}")
        return rng.choices([key for key, _ in candidates], weights=[weight for _, weight in candidates], k=1)[0]


def templates(game, map_id):
    return sorted((row for row in game.catalog.rows("m_nether_map_floors") if row["m_nether_map_id"] == map_id), key=lambda row: row["id"])


def in_band(definition, erosion):
    return definition["min_erosion_point"] <= erosion <= definition["max_erosion_point"]


@frozen_nether
def erosion_limit(game):
    return max(row["max_erosion_point"] for row in templates(game, ensure(game)["m_nether_map_id"]))


@frozen_nether
def goods_near(game, level):
    pool = FloorContents(game).pool(*SHOPS)
    shelves = defaultdict(set)
    for row in game.catalog.rows("m_nether_floor_shop_contents"):
        if row["content_type"] == 31:
            shelves[row["m_nether_floor_shop_id"]].add(row["content_id"])
    shops = [row for row in templates(game, ensure(game)["m_nether_map_id"]) if row["type"] == SHOP_FLOOR]
    distance = min((abs(row["min_order"] - level) for row in shops), default=0)
    return {item for row in shops if abs(row["min_order"] - level) == distance
            for identifier, _ in pool[row["id"]] for item in shelves[identifier]}


@frozen_nether
def generate_map(game, map_id, seed):
    selected = game.catalog.get("m_nether_maps", map_id)
    definitions, contents = templates(game, map_id), FloorContents(game)
    rng = random.Random(f"nether-map:{seed}")
    result, previous, used = [], [], {}
    restricted = {row["m_nether_map_floor_id"] for row in game.catalog.rows("m_nether_floor_restricts")}
    for level in range(1, selected["max_floor_num"] + 1):
        eligible = [row for row in definitions if row["min_order"] <= level <= row["max_order"] and in_band(row, 0)
                    and row["type"] != ENTRANCE_FLOOR and (not row["used_count"] or used.get(row["id"], 0) < row["used_count"])]
        bosses = [row for row in eligible if row["type"] == 2]
        singles = [row for row in eligible if row["size"] == 1]
        if bosses:
            chosen = [rng.choice(bosses)]
        elif singles:
            chosen = rng.sample(singles, min(3, len(singles)))
        elif eligible:
            chosen = [rng.choice(eligible)]
        else:
            raise GameplayError("Nether map has no eligible floor template", 503, 5036)
        generated = []
        for position, definition in enumerate(chosen, 1):
            index = 2 if len(chosen) == 1 else position
            generated.append({"m_nether_id": selected["m_nether_id"], "m_nether_map_id": map_id,
                              "m_nether_map_floor_id": definition["id"], "floor_level": level, "floor_index": index,
                              "m_nether_map_floor_prev_ids": [entry["m_nether_map_floor_id"] for entry in previous],
                              "is_hidden": int(definition["id"] in restricted), "extend_id": contents.draw(definition, seed, level, index)})
            used[definition["id"]] = used.get(definition["id"], 0) + 1
        result.extend(generated)
        previous = generated
    return result


@frozen_nether
def shift_floors(game):
    # The client replaces its whole map only when it reopens the map screen, never on a single move.
    expedition, current = state(game)["run"], ensure(game)
    if not expedition or expedition["settled"] or expedition.get("map_version") != MAP_VERSION:
        return
    definitions = {row["id"]: row for row in templates(game, expedition["map_id"])}
    erosion = current["erosion_point"]
    stale = [row for row in expedition["floors"] if row["floor_level"] > current["floor_level"] and floor_key(row) not in expedition["visited"]
             and not in_band(definitions[row["m_nether_map_floor_id"]], erosion)]
    if not stale:
        return
    groups = defaultdict(list)
    for row in definitions.values():
        groups[*(row[key] for key in SHAPE), row["min_erosion_point"]].append(row)
    contents, renamed = FloorContents(game), {}
    for floor in stale:
        before = definitions[floor["m_nether_map_floor_id"]]
        shape = tuple(before[key] for key in SHAPE)
        position = groups[*shape, before["min_erosion_point"]].index(before)
        twins = next((rows for key, rows in groups.items() if key[:-1] == shape and in_band(rows[0], erosion)), None)
        if twins is None or position >= len(twins):
            continue
        after = twins[position]
        renamed[floor["floor_level"], before["id"]] = after["id"]
        floor.update(m_nether_map_floor_id=after["id"],
                     extend_id=contents.draw(after, expedition["id"], floor["floor_level"], floor["floor_index"]))
    for floor in expedition["floors"]:
        floor["m_nether_map_floor_prev_ids"] = [renamed.get((floor["floor_level"] - 1, key), key) for key in floor["m_nether_map_floor_prev_ids"]]
