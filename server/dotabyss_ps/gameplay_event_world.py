"""Events built on a currency every player gathers, with rewards at personal and server-wide totals."""
from __future__ import annotations

from dataclasses import dataclass

from .gameplay_catalog import GameplayError, identifiers
from .gameplay_delivery import deliver
from .gameplay_events import event_available, event_data, participation_allowed, require_event
from .gameplay_presents import enqueue
from .gameplay_records import find
from .gameplay_routes import route

PERSONAL, SERVER = 1, 2
CURRENCY = 54
SERVER_REWARD_MESSAGE = "Reward for a goal all players reached together."


@dataclass(frozen=True)
class WorldEvent:
    name: str
    event_type: int
    goal: str

    @property
    def rewards(self):
        return f"m_event_world_{self.name}_rewards"

    @property
    def groups(self):
        return f"m_event_world_{self.name}_reward_groups"

    @property
    def field(self):
        return f"m_event_world_{self.name}_reward_id"


DROP = WorldEvent("drop", 10, "required_count")
WORLD_EVENTS = {kind.event_type: kind for kind in (DROP,)}


def currency(game, event):
    found = [row["m_event_currency_id"] for row in game.catalog.rows("m_event_currency_relations") if row["m_event_id"] == event["id"]]
    if len(found) != 1:
        raise GameplayError("World event does not name one currency", 503, 5036)
    return found[0]


def collected(game, event):
    # Nothing spends this currency, so the amount held is the amount gathered.
    held = find(game.state, "t_event_currencies", m_event_currency_id=currency(game, event))
    return held["amount"] if held else 0


def rewards(game, event):
    kind = WORLD_EVENTS[event["type"]]
    return sorted((row for row in game.catalog.rows(kind.rewards) if row["m_event_id"] == event["id"]), key=lambda row: (row[kind.goal], row["id"]))


def server_total(game, event):
    # No other players add to it here, so the server-wide total stands at its last goal from the start.
    kind = WORLD_EVENTS[event["type"]]
    return max((row[kind.goal] for row in rewards(game, event) if row["reward_type"] == SERVER), default=0)


def world_data(game, event):
    data = event_data(game, event["id"]).setdefault("world", {"received": []})
    if not isinstance(data, dict) or set(data) != {"received"}:
        raise GameplayError("Stored world event progress is invalid")
    if set(identifiers(data["received"], 10000)) - {row["id"] for row in rewards(game, event)}:
        raise GameplayError("Stored world event rewards do not match their master")
    return data


def settle(game, event):
    kind = WORLD_EVENTS[event["type"]]
    data, held, granted = world_data(game, event), collected(game, event), []
    for reward in rewards(game, event):
        if reward["id"] in data["received"]:
            continue
        contents = [{key: row[key] for key in ("content_type", "content_id", "amount")}
                    for row in game.catalog.rows(kind.groups) if row["reward_group_id"] == reward["reward_group_id"]]
        if reward["reward_type"] == SERVER:
            enqueue(game, contents, event["name"], SERVER_REWARD_MESSAGE)
        elif reward["reward_type"] != PERSONAL:
            raise GameplayError("Unsupported world event reward type", 503, 5036)
        elif reward[kind.goal] > held:
            continue
        else:
            deliver(game, contents)
            granted.append({kind.field: reward["id"], "contents": contents})
        data["received"].append(reward["id"])
    return granted


def collect_drops(game, stamina):
    if DROP.rewards not in game.catalog.tables:
        return
    amount = stamina * game.rules["world_drop_coins_per_stamina"]
    for event in game.catalog.rows("m_events"):
        if amount and event["type"] == DROP.event_type and event_available(game, event["id"], event) and participation_allowed(game, event):
            deliver(game, [{"content_type": CURRENCY, "content_id": currency(game, event), "amount": amount}])


def drop_top(game, body):
    event = require_event(game, body["m_event_id"], DROP.event_type, allow_closed=True)
    granted = settle(game, event)
    return {"m_event_currency_id": currency(game, event), "personal_total_count": collected(game, event),
            "global_total_count": server_total(game, event), "received_personal_rewards": granted}


WORLD_ROUTES = {"api/event/world-drop/top": route("POST", "m_event_id", drop_top)}
