from __future__ import annotations

import re
import secrets

from .gameplay_catalog import GameplayError
from .gameplay_records import rows

EQUIPMENT_BAG = 91
UNIQUE = 4
RANK = re.compile(r"(?:ランク|rank)\s*([1-9])", re.IGNORECASE)


def is_bag(game, reward):
    return reward["content_type"] == 30 and game.catalog.get("m_items", reward["content_id"])["type"] == EQUIPMENT_BAG


def dropped_weapons(game):
    return {row["content_id"] for name in game.catalog.tables if name.endswith("_view_drops")
            for row in game.catalog.rows(name) if row.get("content_type") == 70}


def weapon_pools(game, bag, dropped):
    """Each rank the bag can hold, best odds first, with the weapons it may give."""
    weapons = game.catalog.rows("m_weapons")
    kinds = {row["weapon_type"] for row in weapons}
    written = RANK.search(bag["name"])
    if bag["value"] in kinds:
        matching = [row for row in weapons if row["weapon_type"] == bag["value"] and row["rarity"] == bag["rarity"]]
    else:
        matching = [row for row in weapons if row["rarity"] == UNIQUE]
    chance = game.rules["nether_bag_rank_6_per_mille"]
    odds = {int(written.group(1)): 1000} if written else {5: 1000 - chance, 6: chance}
    pools = {}
    for rank in odds:
        ranked = [row["id"] for row in matching if row["rank"] == rank]
        pools[rank] = [identifier for identifier in ranked if identifier in dropped] or ranked
    pools = {rank: pool for rank, pool in pools.items() if pool}
    if not pools:
        raise GameplayError("Nether equipment bag matches no weapon", 503, 5036)
    return pools, odds


def open_bags(game, rewards):
    if not any(is_bag(game, reward) for reward in rewards):
        return rewards
    rng, dropped, opened = secrets.SystemRandom(), dropped_weapons(game), []
    for reward in rewards:
        if not is_bag(game, reward):
            opened.append(reward)
            continue
        pools, odds = weapon_pools(game, game.catalog.get("m_items", reward["content_id"]), dropped)
        ranks = list(pools)
        weights = [odds[rank] for rank in ranks] if any(odds[rank] for rank in ranks) else None
        for _ in range(reward["amount"]):
            rank = rng.choices(ranks, weights=weights)[0]
            opened.append({"content_type": 70, "content_id": rng.choice(pools[rank]), "amount": 1})
    return opened


def take_stored_bags(game):
    bags = {row["id"] for row in game.catalog.rows("m_items") if row["type"] == EQUIPMENT_BAG}
    taken = []
    for item in rows(game.state, "t_items"):
        if item["m_item_id"] in bags and item["amount"]:
            taken.append({"content_type": 30, "content_id": item["m_item_id"], "amount": item["amount"]})
            item["amount"] = 0
    return taken
