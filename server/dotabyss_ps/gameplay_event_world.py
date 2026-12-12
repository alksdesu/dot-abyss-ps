"""Events built on a currency every player gathers, with rewards at personal and server-wide totals."""
from __future__ import annotations

from dataclasses import dataclass

from .gameplay_catalog import GameplayError, identifiers
from .gameplay_delivery import deliver
from .gameplay_event_quest_state import QUEST_KINDS, cleared, saved_node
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
    leveled: bool = False

    @property
    def rewards(self):
        return f"m_event_world_{self.name}_rewards"

    @property
    def groups(self):
        return f"m_event_world_{self.name}_reward_groups"

    @property
    def field(self):
        return f"m_event_world_{self.name}_reward_id"

    @property
    def progress(self):
        return ("received", "announced") if self.leveled else ("received",)


DROP = WorldEvent("drop", 10, "required_count")
RAID = WorldEvent("raid", 11, "required_point", leveled=True)
WORLD_EVENTS = {kind.event_type: kind for kind in (DROP, RAID)}
RAID_QUESTS = QUEST_KINDS["world_raid"]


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
    kind = WORLD_EVENTS[event["type"]]
    data = event_data(game, event["id"]).setdefault("world", {field: [] for field in kind.progress})
    if not isinstance(data, dict) or set(data) != set(kind.progress):
        raise GameplayError("Stored world event progress is invalid")
    if set(identifiers(data["received"], 10000)) - {row["id"] for row in rewards(game, event)}:
        raise GameplayError("Stored world event rewards do not match their master")
    if kind.leveled and set(identifiers(data["announced"], 1000)) - {row["id"] for row in level_groups(game, event)}:
        raise GameplayError("Stored world event level groups do not match their master")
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


def raid_quests(game, event):
    return [row for row in game.catalog.rows(RAID_QUESTS.nodes) if row["m_event_id"] == event["id"]]


def level_groups(game, event):
    return sorted((row for row in game.catalog.rows("m_event_world_raid_level_groups") if row["m_event_id"] == event["id"]),
                  key=lambda row: (row["max_level"], row["id"]))


def level_cleared(game, quests, level):
    return any(cleared(game, RAID_QUESTS, quest) for quest in quests if quest["level"] == level)


def released_groups(game, event):
    quests, opened = raid_quests(game, event), []
    # The client opens a group once its date has come and the top level of the group before it is cleared.
    for group in level_groups(game, event):
        if not event_available(game, event["id"], group) or opened and not level_cleared(game, quests, opened[-1]["max_level"]):
            break
        opened.append(group)
    return opened


def level_released(game, quest):
    opened = released_groups(game, game.catalog.get("m_events", quest["m_event_id"]))
    return bool(opened) and quest["level"] <= opened[-1]["max_level"]


def announce_groups(game, event):
    data, opened = world_data(game, event), [group["id"] for group in released_groups(game, event)]
    # The first visit has nothing to announce; later ones name the groups opened since the visit before.
    fresh = [identifier for identifier in opened if identifier not in data["announced"]] if data["announced"] else []
    data["announced"] = opened
    return opened, fresh


def formation_lines(game, disaster_quest_id):
    # Every quest of a raid fights with the formation saved for the disaster quest it refers to.
    stages = [quest["stage_id"] for event in game.catalog.rows("m_events")
              if event["type"] == RAID.event_type and event_available(game, event["id"], event)
              and find(game.state, "t_events", m_event_id=event["id"]) is not None
              for quest in raid_quests(game, event) if quest["ref_m_disaster_quest_id"] == disaster_quest_id]
    if not stages:
        raise GameplayError("No joined raid fights with this defensive formation", 400, 4007)
    return max(game.catalog.get("m_defend_stages", stage)["available_defence_line"] for stage in stages)


def raid_top(game, body):
    event = require_event(game, body["m_event_id"], RAID.event_type, allow_closed=True)
    granted = settle(game, event)
    opened, fresh = announce_groups(game, event)
    entries = {quest["id"]: saved_node(game, RAID_QUESTS, quest) for quest in raid_quests(game, event)}
    return {"personal_total_point": collected(game, event), "global_total_point": server_total(game, event),
            "released_level_group_ids": opened,
            "cleared_quest_ids": [identifier for identifier, entry in entries.items() if entry["clears"]],
            "received_quest_first_rewards": [identifier for identifier, entry in entries.items() if entry["first_claimed"]],
            "newly_released_level_group_ids": fresh, "received_personal_rewards": granted}


WORLD_ROUTES = {"api/event/world-drop/top": route("POST", "m_event_id", drop_top),
                "api/event/world-raid/top": route("POST", "m_event_id", raid_top)}
