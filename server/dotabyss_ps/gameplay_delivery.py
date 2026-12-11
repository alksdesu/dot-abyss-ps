from __future__ import annotations

from .gameplay_content import EQUIPMENT, equipment_vacancy
from .gameplay_catalog import GameplayError, number
from .gameplay_presents import enqueue
from .gameplay_records import find, grant, rows
from .gameplay_wallet import timestamp

UNLIMITED = 2 ** 31 - 1


def acceptable(game, reward):
    kind, identifier, amount = reward["content_type"], reward["content_id"], reward["amount"]
    number(kind, 1, UNLIMITED)
    number(identifier, 0)
    number(amount, 1, UNLIMITED)
    if kind in EQUIPMENT:
        return min(amount, equipment_vacancy(game.state))
    if kind == 30:
        limit = game.catalog.get("m_items", identifier).get("possession_limit", UNLIMITED) or UNLIMITED
        item = find(game.state, "t_items", m_item_id=identifier)
        return min(amount, max(0, limit - (item["amount"] if item else 0)))
    if kind == 33:
        limit = game.catalog.get("m_limited_items", identifier)["possession_limit"] or UNLIMITED
        held = sum(r["amount"] for r in rows(game.state, "t_limited_items") if r["m_limited_item_id"] == identifier and timestamp(r["expire_at"]) > game.now)
        return min(amount, max(0, limit - held))
    return amount


def limited_item_conversion(game, identifier, amount):
    group = game.catalog.get("m_limited_items", identifier)["m_limited_item_convert_content_group_id"]
    return [{"content_type": row["content_type"], "content_id": row["content_id"], "amount": row["amount"] * amount}
            for row in game.catalog.rows("m_limited_item_convert_contents") if row["group_id"] == group]


def convert_expired(game, rewards):
    converted = []
    for reward in rewards:
        expire_at = game.catalog.get("m_limited_items", reward["content_id"])["expire_at"] if reward["content_type"] == 33 else ""
        if expire_at and timestamp(expire_at) <= game.now:
            converted.extend(limited_item_conversion(game, reward["content_id"], reward["amount"]))
        else:
            converted.append(reward)
    return converted


def deliver(game, rewards):
    received, mailed = [], []
    for reward in rewards:
        amount = reward["amount"]
        accepted = acceptable(game, reward)
        if accepted:
            received.extend(grant(game.state, [{**reward, "amount": accepted}], game.catalog, game.user_id, game.now, game.progress))
        if accepted < amount:
            overflow = {**reward, "amount": amount - accepted}
            enqueue(game, [overflow])
            mailed.append(overflow)
    return received, mailed


def deliver_for_display(game, rewards, *, include_mailed=True):
    displayed = []
    for reward in rewards:
        kind = reward["content_type"]
        table = "t_" + EQUIPMENT[kind][1] if kind in EQUIPMENT else None
        before = {row["id"] for row in rows(game.state, table)} if table else set()
        content = {key: reward[key] for key in ("content_type", "content_id", "amount")}
        received, mailed = deliver(game, [content])
        created = sorted(row["id"] for row in rows(game.state, table) if row["id"] not in before) if table else []
        if table and len(created) != sum(row["amount"] for row in received):
            raise GameplayError("Granted equipment does not match its display records", 503, 5036)
        entries = [(row, True) for row in received]
        if include_mailed:
            # Equipment animations require an inventory instance, which mailed equipment does not have.
            entries.extend((row, False) for row in mailed if row["content_type"] not in EQUIPMENT)
        for granted, is_received in entries:
            content = {key: granted[key] for key in ("content_type", "content_id", "amount")}
            extras = {"bonus_type": reward.get("bonus_type", 0), "is_rare_drop": reward.get("is_rare_drop", 0)}
            if table and is_received:
                for _ in range(granted["amount"]):
                    displayed.append({**content, "amount": 1, **extras,
                                      "additional_info": {"t_" + EQUIPMENT[kind][0] + "_id": created.pop(0)}})
            else:
                displayed.append({**content, **extras, "additional_info": None})
            if (content["content_type"], content["content_id"]) != (reward["content_type"], reward["content_id"]):
                displayed[-1]["origin_content"] = {key: reward[key] for key in ("content_type", "content_id", "amount")}
    return displayed


def replay_display_rewards(game, rewards, records):
    missing, used, candidates = {}, {}, {}
    for reward in rewards:
        kind = reward["content_type"]
        if kind not in EQUIPMENT:
            continue
        identity = kind, reward["content_id"]
        field = "t_" + EQUIPMENT[kind][0] + "_id"
        info = reward.get("additional_info")
        if info is None:
            missing[identity] = missing.get(identity, 0) + number(reward["amount"], 1, 100)
        elif isinstance(info, dict) and reward["amount"] == 1:
            used.setdefault(identity, set()).add(number(info.get(field)))
        else:
            raise GameplayError("Stored equipment reward display is invalid")
    for (kind, identifier), amount in missing.items():
        singular, plural = EQUIPMENT[kind]
        ids = {row["id"] for row in records.get("t_" + plural, {}).get("up", []) if row.get("m_" + singular + "_id") == identifier}
        ids -= used.get((kind, identifier), set())
        if len(ids) != amount:
            raise GameplayError("Stored equipment reward instances cannot be recovered", 409, 4092)
        candidates[kind, identifier] = sorted(ids)
    owned = {kind: {row["id"]: row["m_" + singular + "_id"] for row in rows(game.state, "t_" + plural)}
             for kind, (singular, plural) in EQUIPMENT.items()}
    displayed = []
    for reward in rewards:
        kind, identifier = reward["content_type"], reward["content_id"]
        if kind not in EQUIPMENT:
            displayed.append(dict(reward))
            continue
        field = "t_" + EQUIPMENT[kind][0] + "_id"
        info = reward.get("additional_info")
        ids = [info[field]] if info is not None else [candidates[kind, identifier].pop(0) for _ in range(reward["amount"])]
        for instance in ids:
            if owned[kind].get(instance) == identifier:
                displayed.append({**reward, "amount": 1, "additional_info": {field: instance}})
    return displayed
