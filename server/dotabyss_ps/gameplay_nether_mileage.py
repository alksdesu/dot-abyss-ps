from __future__ import annotations

from .gameplay_access import require_feature
from .gameplay_catalog import GameplayError, number
from .gameplay_delivery import deliver_for_display
from .gameplay_nether_bags import open_bags
from .gameplay_nether_configuration import requested_nether
from .gameplay_nether_state import milestones, point_view, state, unlock_feature
from .gameplay_library import read_receipts, sync_novels
from .gameplay_records import put

LOOPING = 1


def passed_milestones(game, received, reached):
    once = [row for row in milestones(game) if row["loop_type"] != LOOPING]
    looping = [row for row in milestones(game) if row["loop_type"] == LOOPING]
    result = [(row, 1) for row in once if received < row["point"] <= reached]
    threshold, period = max((row["point"] for row in once), default=0), sum(row["point"] for row in looping)
    for row in looping:
        threshold += row["point"]
        times = [max(0, (value - threshold) // period + 1) for value in (received, reached)]
        if times[1] > times[0]:
            result.append((row, times[1] - times[0]))
    return result


@requested_nether
def convert_mileage(game, body):
    require_feature(game, unlock_feature(game))
    number(body["current_mileage"], 0, 2 ** 31 - 1)
    if not milestones(game):
        raise GameplayError("This Nether has no mileage rewards", 400, 4007)
    data, before = state(game), point_view(game)
    passed = passed_milestones(game, data["received_mileage_point"], data["mileage_point"])
    data["received_mileage_point"] = max(data["received_mileage_point"], data["mileage_point"])
    contents = [{"content_type": row["content_type"], "content_id": row["content_id"], "amount": number(row["amount"] * times, 1, 2 ** 31 - 1)}
                for row, times in passed if row["content_type"]]
    return {"before_t_nether_point": before, "after_t_nether_point": point_view(game),
            "granted_contents": deliver_for_display(game, open_bags(game, contents)), "received_reward_ids": [row["id"] for row, _ in passed],
            "granted_mileage_point_by_convert": 0}


def read_novel(game, body):
    identifier = number(body["m_novel_other_id"])
    if not any(row.get("m_novel_other_id") == identifier for row in game.catalog.rows("m_nethers")):
        raise GameplayError("Story does not belong to Nether", 400, 4007)
    game.catalog.get("m_novel_others", identifier)
    sync_novels(game)
    read_receipts(game)[f"7:{identifier}"] = True
    put(game.state, "t_novel_others", {"m_novel_other_id": identifier}, {"is_unread": 0})
    return {}
