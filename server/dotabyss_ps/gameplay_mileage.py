from __future__ import annotations

from .gameplay_catalog import GameplayError, available, identifiers, number, parse_timestamp
from .gameplay_delivery import convert_expired, deliver
from .gameplay_records import find, put, rows

MAX_MILEAGE = 2 ** 31 - 1


def ensure_equipment_mileage(game):
    record = find(game.state, "t_equipment_mileages", user_id=game.user_id)
    if record is None:
        record = put(game.state, "t_equipment_mileages", {}, {field: 0 for field in (
            "weapon_mileage", "armor_mileage", "accessory_mileage", "loop_weapon_mileage", "loop_armor_mileage", "loop_accessory_mileage")}, game.user_id)
    return record


def group_rewards(game, group):
    numbers = {r["reward_no"] for r in game.catalog.rows("m_mileage_reward_groups") if r["group_no"] == group}
    rewards = [{key: r[key] for key in ("content_type", "content_id", "amount")} for r in game.catalog.rows("m_mileage_rewards") if r["reward_no"] in numbers]
    if not rewards:
        raise GameplayError("Equipment mileage rewards are missing", 503, 5036)
    return rewards


def add_equipment_mileage(game, amounts):
    record = ensure_equipment_mileage(game)
    rewards = []
    for singular, amount in amounts.items():
        number(amount, 0)
        normal = sorted(game.catalog.rows(f"m_{singular}_mileage_rewards"), key=lambda r: r["mileage"])
        loops = sorted(game.catalog.rows(f"m_loop_{singular}_mileage_rewards"), key=lambda r: r["mileage"])
        if not normal or not loops or loops[-1]["mileage"] <= 0:
            raise GameplayError("Equipment mileage thresholds are missing", 503, 5036)
        field, loop_field = singular + "_mileage", "loop_" + singular + "_mileage"
        old = record[field]
        target = min(normal[-1]["mileage"], old + amount)
        for step in normal:
            if old < step["mileage"] <= target:
                rewards.extend(group_rewards(game, step["group_no"]))
        remainder = max(0, old + amount - normal[-1]["mileage"])
        record[field] = target
        if remainder:
            old_loop = record[loop_field]
            loop_target = old_loop + remainder
            period = loops[-1]["mileage"]
            cycles = loop_target // period
            for step in loops:
                claims = max(0, (loop_target - step["mileage"]) // period + 1) - int(old_loop >= step["mileage"])
                if claims:
                    rewards.extend({**r, "amount": number(r["amount"] * claims, 1, 2 ** 31 - 1)} for r in group_rewards(game, step["group_no"]))
            record[loop_field] = loop_target - cycles * period
    return deliver(game, rewards)


def gacha_mileage_rewards(game, group):
    rewards = sorted((row for row in game.catalog.rows("m_gacha_mileage_rewards") if row["m_gacha_mileage_group_no"] == group),
                     key=lambda row: (row["mileage"], row["display_order"], row["id"]))
    if not rewards:
        raise GameplayError("Gacha mileage rewards are missing", 503, 5036)
    return rewards


def gacha_mileage_periods(game):
    periods = {}
    for row in game.catalog.rows("m_gacha_mileages"):
        if periods.setdefault(row["m_gacha_mileage_group_no"], row) is not row:
            raise GameplayError("Gacha mileage group has more than one period", 503, 5036)
    return periods


def gacha_mileage_record(game, group):
    record = find(game.state, "t_gacha_mileages", m_gacha_mileage_group_no=group)
    if record is None:
        record = put(game.state, "t_gacha_mileages", {"m_gacha_mileage_group_no": group}, {"mileage": 0, "is_expired_received": 0})
    return record


def add_gacha_mileage(game, group, draws):
    if not group:
        return
    gacha_mileage_rewards(game, group)
    period = gacha_mileage_periods(game).get(group)
    if period is None:
        raise GameplayError("Gacha mileage period is missing", 503, 5036)
    if not available(period, game.now, "begin_at", "end_at"):
        return
    record = gacha_mileage_record(game, group)
    record["mileage"] = min(MAX_MILEAGE, record["mileage"] + number(draws))


def claim_gacha_mileage(game, group, rewards):
    contents = convert_expired(game, [{key: reward[key] for key in ("content_type", "content_id", "amount")} for reward in rewards])
    deliver(game, contents)
    for reward in rewards:
        put(game.state, "t_gacha_mileage_rewards", {"m_gacha_mileage_reward_id": reward["id"]}, {"m_gacha_mileage_group_no": group})
    return contents


def claimed_gacha_mileage(game):
    return {row["m_gacha_mileage_reward_id"] for row in rows(game.state, "t_gacha_mileage_rewards")}


def receive_gacha_mileage(game, body):
    group = number(body["m_gacha_mileage_group_no"], 1, 2 ** 31 - 1)
    requested = identifiers(body["m_gacha_mileage_reward_ids"], 100)
    period = gacha_mileage_periods(game).get(group)
    if period is None:
        raise GameplayError("Unknown gacha mileage group", 400, 4007)
    rewards = {row["id"]: row for row in gacha_mileage_rewards(game, group)}
    if not requested or set(requested) - rewards.keys():
        raise GameplayError("Gacha mileage reward is outside this group", 400, 4007)
    if not available(period, game.now, "begin_at", "end_at"):
        raise GameplayError("Gacha mileage period is closed")
    record = find(game.state, "t_gacha_mileages", m_gacha_mileage_group_no=group)
    mileage = record["mileage"] if record else 0
    if claimed_gacha_mileage(game).intersection(requested) or any(rewards[identifier]["mileage"] > mileage for identifier in requested):
        raise GameplayError("Gacha mileage reward is not available")
    claim_gacha_mileage(game, group, [rewards[identifier] for identifier in requested])
    return {"m_gacha_mileage_group_no": group, "m_gacha_mileage_reward_ids": requested}


def settle_expired_gacha_mileages(game):
    if "m_gacha_mileages" not in game.catalog.tables:
        return []
    periods = gacha_mileage_periods(game)
    claimed = claimed_gacha_mileage(game)
    totals = {}
    for record in rows(game.state, "t_gacha_mileages"):
        group = record["m_gacha_mileage_group_no"]
        period = periods.get(group)
        if record["is_expired_received"] or period is None or not period["end_at"] or game.now <= parse_timestamp(period["end_at"]):
            continue
        pending = [reward for reward in gacha_mileage_rewards(game, group)
                   if reward["mileage"] <= record["mileage"] and reward["id"] not in claimed]
        for content in claim_gacha_mileage(game, group, pending):
            key = content["content_type"], content["content_id"]
            totals[key] = totals.get(key, 0) + content["amount"]
        record["is_expired_received"] = 1
    return [{"content_type": kind, "content_id": identifier, "amount": amount} for (kind, identifier), amount in totals.items()]
