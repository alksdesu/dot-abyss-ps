from collections import Counter
from datetime import timedelta

import pytest

from dotabyss_ps.admin_actions import apply_action
from dotabyss_ps.admin_validation import event_states
from dotabyss_ps.gameplay import Gameplay
from dotabyss_ps.gameplay_catalog import GameplayCatalog, GameplayError, parse_timestamp
from dotabyss_ps.gameplay_delivery import deliver
from dotabyss_ps.gameplay_event_world import (
    DROP, PERSONAL, RAID, SERVER, collected, currency, drop_top, level_groups, raid_quests, raid_top, rewards, world_data,
)
from dotabyss_ps.gameplay_events import join
from dotabyss_ps.gameplay_presents import presents
from dotabyss_ps.gameplay_records import find, put
from dotabyss_ps.gameplay_rules import load_rules
from dotabyss_ps.gameplay_stamina import settle_stamina, spend_stamina
from dotabyss_ps.newgame import build_initial_state
from client_protocol import field_names
from test_gameplay import gameplay_master


def world_game(master, kind, *, unlocked=True):
    schema, tables = master
    catalog = GameplayCatalog(tables, schema)
    event = next(row for row in catalog.rows("m_events") if row["type"] == kind.event_type)
    state = build_initial_state(tables, schema, 7, "World event", "2026-10-31 00:00:00", start_tutorial=False)
    game = Gameplay(state, {}, catalog, 7, parse_timestamp(event["open_at"]) + timedelta(days=1), load_rules())
    game.prepare()
    if unlocked:
        put(game.state, "t_feature_locks", {"m_feature_lock_id": 1000 + kind.event_type}, {"is_unlocked": True})
        join(game, {"m_event_id": event["id"]})
    return game, event


def coins(game, event, amount):
    deliver(game, [{"content_type": 54, "content_id": currency(game, event), "amount": amount}])


def mailed(game, event):
    return [entry for entry in presents(game) if entry["title"] == event["name"]]


def test_stamina_spent_while_the_event_runs_turns_into_coins(gameplay_master):
    game, event = world_game(gameplay_master, DROP)
    settle_stamina(game.state, game.catalog, game.user_id, game.now)["amount"] = 500
    spend_stamina(game, 12)
    assert collected(game, event) == 12
    game.rules = {**game.rules, "world_drop_coins_per_stamina": 3}
    spend_stamina(game, 5)
    spend_stamina(game, 0)
    assert collected(game, event) == 27
    with pytest.raises(GameplayError, match="Insufficient stamina"):
        spend_stamina(game, 990)
    assert collected(game, event) == 27 and settle_stamina(game.state, game.catalog, game.user_id, game.now)["amount"] == 483
    game.rules = {**game.rules, "event_open_all": 0}
    game.now = parse_timestamp(event["end_at"]) + timedelta(seconds=1)
    spend_stamina(game, 5)
    assert collected(game, event) == 27


def test_coins_wait_until_the_event_is_unlocked(gameplay_master):
    game, event = world_game(gameplay_master, DROP, unlocked=False)
    settle_stamina(game.state, game.catalog, game.user_id, game.now)["amount"] = 500
    spend_stamina(game, 12)
    assert collected(game, event) == 0


def test_top_grants_each_personal_reward_once_and_mails_the_server_wide_ones(gameplay_master):
    game, event = world_game(gameplay_master, DROP)
    personal = [row for row in rewards(game, event) if row["reward_type"] == PERSONAL]
    shared = [row for row in rewards(game, event) if row["reward_type"] == SERVER]
    first = drop_top(game, {"m_event_id": event["id"]})
    assert set(first) == field_names("Project.Api.EventWorldDropTopResponseEntity")
    assert first == {"m_event_currency_id": currency(game, event), "personal_total_count": 0,
                     "global_total_count": max(row["required_count"] for row in shared), "received_personal_rewards": []}
    assert len(mailed(game, event)) == len(shared) > 0
    coins(game, event, personal[2]["required_count"])
    second = drop_top(game, {"m_event_id": event["id"]})
    assert second["personal_total_count"] == personal[2]["required_count"]
    assert [row["m_event_world_drop_reward_id"] for row in second["received_personal_rewards"]] == [row["id"] for row in personal[:3]]
    for row in second["received_personal_rewards"]:
        assert set(row) == field_names("Project.Api.EventWorldDropRewardEntity")
        assert row["contents"] and all(set(content) == field_names("Project.Api.ContentEntity") for content in row["contents"])
    assert drop_top(game, {"m_event_id": event["id"]})["received_personal_rewards"] == []
    assert len(mailed(game, event)) == len(shared)


def test_reaching_every_goal_hands_out_the_tickets_the_rewards_list(gameplay_master):
    game, event = world_game(gameplay_master, DROP)
    personal = [row for row in rewards(game, event) if row["reward_type"] == PERSONAL]
    coins(game, event, personal[-1]["required_count"])
    granted = drop_top(game, {"m_event_id": event["id"]})["received_personal_rewards"]
    assert len(granted) == len(personal)
    tickets = Counter()
    for row in granted:
        for content in row["contents"]:
            if content["content_type"] == 56:
                tickets[content["content_id"]] += content["amount"]
    assert tickets
    for identifier, amount in tickets.items():
        assert find(game.state, "t_event_boss_tickets", m_event_boss_ticket_id=identifier)["amount"] == amount


def test_world_progress_is_checked_when_a_save_is_imported(gameplay_master):
    game, event = world_game(gameplay_master, DROP)
    drop_top(game, {"m_event_id": event["id"]})
    features = game.progress["features"]
    event_states(game, features)
    data = world_data(game, event)
    data["received"].append(max(row["id"] for row in rewards(game, event)) + 1)
    with pytest.raises(GameplayError):
        event_states(game, features)
    data["received"].pop()
    data["collected"] = 5
    with pytest.raises(GameplayError):
        event_states(game, features)
    other = next(row for row in game.catalog.rows("m_events") if row["type"] == 5)
    put(game.state, "t_events", {"m_event_id": other["id"]}, {})
    features["events"]["data"]["instances"][str(other["id"])] = {"epoch": 1, "world": {"received": []}}
    data.pop("collected")
    with pytest.raises(GameplayError, match="different event type"):
        event_states(game, features)


def test_raid_progress_is_checked_when_a_save_is_imported(gameplay_master):
    game, event = world_game(gameplay_master, RAID)
    raid_top(game, {"m_event_id": event["id"]})
    features = game.progress["features"]
    event_states(game, features)
    data = world_data(game, event)
    assert set(data) == {"received", "announced"} and data["announced"]
    data["announced"].append(max(row["id"] for row in level_groups(game, event)) + 1)
    with pytest.raises(GameplayError):
        event_states(game, features)
    data["announced"].pop()
    del data["announced"]
    with pytest.raises(GameplayError):
        event_states(game, features)


def test_the_console_completes_the_raid_quests_without_a_record_table(gameplay_master):
    game, event = world_game(gameplay_master, RAID)
    apply_action(game, "event.complete", {"event_id": event["id"]})
    view = raid_top(game, {"m_event_id": event["id"]})
    quests = sorted(row["id"] for row in raid_quests(game, event))
    assert sorted(view["cleared_quest_ids"]) == sorted(view["received_quest_first_rewards"]) == quests != []
    assert view["released_level_group_ids"] == [row["id"] for row in level_groups(game, event)] != []
