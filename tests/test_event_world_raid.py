import json
from datetime import timedelta

import pytest

from dotabyss_ps.gameplay_catalog import parse_timestamp
from dotabyss_ps.gameplay_event_quest_state import QUEST_KINDS
from dotabyss_ps.gameplay_event_world import PERSONAL, RAID, SERVER
from dotabyss_ps.gameplay_records import put
from dotabyss_ps.gameplay_rules import DEFAULT_RULES
from client_protocol import field_names
from test_gameplay import call, gameplay_master, setup_gameplay, snapshot
from test_training_encounter_modes import active, clock, edit, prepare, records, table, victory

KIND = QUEST_KINDS["world_raid"]
ROUTE = "api/event/world-raid/"
FORMATION = "api/party/disaster/edit/all"
ENVELOPE = {"records", "notifies"}
FUEL = 130001


def enter(context, monkeypatch, *, reopened=True, when=None):
    monkeypatch.setitem(DEFAULT_RULES, "event_open_all", int(reopened))
    event = next(row for row in table(context, "m_events") if row["type"] == RAID.event_type)
    if when is not None:
        clock(monkeypatch, when(event))
    prepare(context, chapters=True)
    call(context, "api/event/join", {"m_event_id": event["id"]})
    return event


@pytest.fixture
def raid(setup_gameplay, monkeypatch):
    return setup_gameplay, enter(setup_gameplay, monkeypatch)


def levels(context, event):
    return {row["level"]: row for row in table(context, KIND.nodes) if row["m_event_id"] == event["id"]}


def groups(context, event):
    return sorted((row for row in table(context, "m_event_world_raid_level_groups") if row["m_event_id"] == event["id"]),
                  key=lambda row: (row["max_level"], row["id"]))


def goals(context, event, kind):
    return sorted((row for row in table(context, RAID.rewards) if row["m_event_id"] == event["id"] and row["reward_type"] == kind),
                  key=lambda row: row["required_point"])


def top(context, event):
    return call(context, ROUTE + "top", {"m_event_id": event["id"]})


def held(context, name, field, identifier):
    return next((row["amount"] for row in records(context)[name]["up"] if row[field] == identifier), 0)


def tickets(context, quest):
    return held(context, "t_event_boss_tickets", "m_event_boss_ticket_id", quest["cost_content_id"])


def give_tickets(context, quest, amount):
    edit(context, lambda state, _: put(state, "t_event_boss_tickets", {"m_event_boss_ticket_id": quest["cost_content_id"]}, {"amount": amount}))


def currency(context, event):
    return next(row["m_event_currency_id"] for row in table(context, "m_event_currency_relations") if row["m_event_id"] == event["id"])


def points(context, event):
    return held(context, "t_event_currencies", "m_event_currency_id", currency(context, event))


def start(context, quest, **options):
    return call(context, ROUTE + "start-quest", {KIND.field: quest["id"], "party_no": 1}, **options)


def clear(context, quest):
    start(context, quest)
    return call(context, ROUTE + "clear-quest", victory(context))


def payout(context, quest, *, first):
    return sorted((row["content_type"], row["content_id"], row["amount"]) for row in table(context, KIND.rewards)
                  if row[KIND.field] == quest["id"] and bool(row["is_first_reward"]) == first)


def shown(rewards):
    return sorted((row["content_type"], row["content_id"], row["amount"]) for row in rewards)


def mailed(context, event):
    entries = json.loads(snapshot(context)[1])["features"]["presents"]["data"]["entries"]
    return [entry for entry in entries if entry["title"] == event["name"]]


def fortify(context, quest):
    leveled = {row["m_defensive_unit_id"] for row in table(context, "m_defensive_unit_levels") if row["level"] == 1}
    unit = next(row for row in table(context, "m_defensive_units")
                if row["require_cost"] > 0 and row["type"] not in (100, 900) and row["placeable_count"] > 0 and row["id"] in leveled)

    def supply(state, _):
        put(state, "t_defensive_units", {"m_defensive_unit_id": unit["id"]}, {"level": 1}, context.identity["user_id"])
        put(state, "t_items", {"m_item_id": FUEL}, {"amount": unit["require_cost"]})

    edit(context, supply)
    owned = next(row for row in records(context)["t_defensive_units"]["up"] if row["m_defensive_unit_id"] == unit["id"])
    party = records(context)["t_exploration_parties"]["up"][0]
    return unit, {"disaster_type": 5, "m_disaster_quest_id": quest["ref_m_disaster_quest_id"], "t_exploration_party_id": party["id"],
                  "t_disaster_party_defensive_units": [{"placement_line": 1, "placement_index": 1, "t_defensive_unit_id": owned["id"]}]}


def test_top_starts_with_the_first_group_open_and_the_server_wide_rewards_mailed(raid):
    context, event = raid
    shared = goals(context, event, SERVER)
    view = top(context, event)
    assert set(view) - ENVELOPE == field_names("Project.Api.EventWorldRaidTopResponseEntity")
    assert {key: view[key] for key in set(view) - ENVELOPE} == {
        "personal_total_point": 0, "global_total_point": shared[-1]["required_point"],
        "released_level_group_ids": [groups(context, event)[0]["id"]], "cleared_quest_ids": [], "received_quest_first_rewards": [],
        "newly_released_level_group_ids": [], "received_personal_rewards": []}
    contents = [row for row in table(context, RAID.groups) if row["reward_group_id"] in {goal["reward_group_id"] for goal in shared}]
    assert len(mailed(context, event)) == len(contents) > 0
    top(context, event)
    assert len(mailed(context, event)) == len(contents)
    assert set(call(context, ROUTE + "check-quest", {"m_event_id": event["id"]})) == ENVELOPE


def test_a_group_opens_once_the_top_level_of_the_one_before_is_cleared(raid):
    context, event = raid
    first, second = groups(context, event)[:2]
    quests = levels(context, event)
    give_tickets(context, quests[1], 3)
    top(context, event)
    before = snapshot(context)
    start(context, quests[first["max_level"] + 1], expected=409)
    assert snapshot(context) == before
    clear(context, quests[first["max_level"]])
    view = top(context, event)
    assert view["released_level_group_ids"] == [first["id"], second["id"]] and view["newly_released_level_group_ids"] == [second["id"]]
    assert view["cleared_quest_ids"] == view["received_quest_first_rewards"] == [quests[first["max_level"]]["id"]]
    assert top(context, event)["newly_released_level_group_ids"] == []
    start(context, quests[first["max_level"] + 1])
    call(context, ROUTE + "close-quest", {"play_time": 1})
    start(context, quests[second["max_level"] + 1], expected=409)


def test_a_group_also_waits_for_its_opening_date(setup_gameplay, monkeypatch):
    context = setup_gameplay

    def opening(event):
        return parse_timestamp(event["open_at"]) + timedelta(hours=1)

    event = enter(context, monkeypatch, reopened=False, when=opening)
    first, second = groups(context, event)[:2]
    assert parse_timestamp(second["open_at"]) > opening(event)
    quests = levels(context, event)
    give_tickets(context, quests[1], 2)
    top(context, event)
    clear(context, quests[first["max_level"]])
    view = top(context, event)
    assert view["released_level_group_ids"] == [first["id"]] and view["newly_released_level_group_ids"] == []
    start(context, quests[first["max_level"] + 1], expected=409)
    clock(monkeypatch, parse_timestamp(second["open_at"]) + timedelta(minutes=1))
    assert top(context, event)["newly_released_level_group_ids"] == [second["id"]]
    start(context, quests[first["max_level"] + 1])


def test_a_challenge_spends_a_ticket_and_the_fuel_of_its_formation(raid):
    context, event = raid
    quest = levels(context, event)[1]
    unit, formation = fortify(context, quest)
    call(context, FORMATION, formation)
    before = snapshot(context)
    start(context, quest, expected=409)
    assert snapshot(context) == before
    give_tickets(context, quest, 2)
    started = start(context, quest)
    assert set(started) - ENVELOPE == field_names("Project.Api.BattleSessionStatusResponseEntity")
    assert (started["quest_type"], started["quest_id"], started["stage_type"]) == (108, quest["id"], 2)
    stage = json.loads(started["stage_detail"])
    master = next(row for row in table(context, "m_defend_stages") if row["id"] == quest["stage_id"])
    listed = {row["m_enemy_id"]: row["is_boss"] for row in table(context, "m_event_world_raid_quest_view_enemies") if row[KIND.field] == quest["id"]}
    assert stage["boss_enemy"]["m_enemy_id"] == master["m_enemy_id"]
    assert listed.pop(master["m_enemy_id"]) == 1
    assert sorted(row["m_enemy_id"] for row in stage["enemies"]) == sorted(listed) != []
    assert [row["m_defensive_unit_id"] for row in stage["defensive_units"]] == [unit["id"]]
    assert tickets(context, quest) == 1 and held(context, "t_items", "m_item_id", FUEL) == 0
    before = snapshot(context)
    start(context, quest)
    assert snapshot(context) == before
    call(context, ROUTE + "surrender-quest", {"play_time": 5})
    assert active(context) is None and tickets(context, quest) == 1
    before = snapshot(context)
    start(context, quest, expected=409)
    assert snapshot(context) == before


def test_clearing_grants_the_first_reward_once_and_points_every_time(raid):
    context, event = raid
    quest = levels(context, event)[1]
    give_tickets(context, quest, 2)
    start(context, quest)
    result = victory(context)
    won = call(context, ROUTE + "clear-quest", result)
    assert set(won) - ENVELOPE == field_names("Project.Api.EventWorldRaidClearQuestResponseEntity")
    gain = sum(amount for kind, identifier, amount in payout(context, quest, first=False) if identifier == currency(context, event))
    assert shown(won["first_rewards"]) == payout(context, quest, first=True) != []
    assert shown(won["clear_rewards"]) == payout(context, quest, first=False)
    assert won["personal_total_point"] == points(context, event) == gain > 0 and won["release_novel_event_ids"] == []
    before = snapshot(context)
    assert call(context, ROUTE + "clear-quest", result)["first_rewards"] == won["first_rewards"]
    assert snapshot(context) == before
    again = clear(context, quest)
    assert again["first_rewards"] == [] and again["personal_total_point"] == points(context, event) == 2 * gain


def test_defeated_enemies_drop_what_the_quest_lists(raid, monkeypatch):
    context, event = raid
    monkeypatch.setitem(DEFAULT_RULES, "battle_drop_probability_per_mille", 1000)
    quest = levels(context, event)[1]
    listed = {(row["content_type"], row["content_id"]) for row in table(context, "m_event_world_raid_quest_view_drops") if row[KIND.field] == quest["id"]}
    give_tickets(context, quest, 2)
    won = clear(context, quest)
    assert won["drops"] and {(row["content_type"], row["content_id"]) for row in won["drops"]} <= listed
    skipped = call(context, ROUTE + "skip-quest", {KIND.field: quest["id"], "skip_count": 1})
    assert skipped["drops"] and {(row["content_type"], row["content_id"]) for row in skipped["drops"]} <= listed


def test_every_quest_lists_its_boss_and_enemies(raid):
    context, event = raid
    views = {}
    for row in table(context, "m_event_world_raid_quest_view_enemies"):
        views.setdefault(row[KIND.field], []).append(row)
    bosses = {row["id"]: row["m_enemy_id"] for row in table(context, "m_defend_stages")}
    for quest in levels(context, event).values():
        assert [row["m_enemy_id"] for row in views[quest["id"]] if row["is_boss"]] == [bosses[quest["stage_id"]]]
        assert any(not row["is_boss"] for row in views[quest["id"]])


def test_point_goals_are_granted_once_from_the_top_page(raid):
    context, event = raid
    personal = goals(context, event, PERSONAL)
    assert top(context, event)["received_personal_rewards"] == []
    edit(context, lambda state, _: put(state, "t_event_currencies", {"m_event_currency_id": currency(context, event)},
                                       {"amount": personal[1]["required_point"]}))
    view = top(context, event)
    assert view["personal_total_point"] == personal[1]["required_point"]
    assert [row["m_event_world_raid_reward_id"] for row in view["received_personal_rewards"]] == [row["id"] for row in personal[:2]]
    for row in view["received_personal_rewards"]:
        assert set(row) == field_names("Project.Api.EventWorldRaidRewardEntity")
        assert row["contents"] and all(set(content) == field_names("Project.Api.ContentEntity") for content in row["contents"])
    assert top(context, event)["received_personal_rewards"] == []


def test_skipping_needs_a_clear_and_a_ticket_for_every_run(raid):
    context, event = raid
    quest = levels(context, event)[1]
    give_tickets(context, quest, 4)
    skip = {KIND.field: quest["id"], "skip_count": 2}
    before = snapshot(context)
    call(context, ROUTE + "skip-quest", skip, expected=409)
    assert snapshot(context) == before
    gain = clear(context, quest)["personal_total_point"]
    skipped = call(context, ROUTE + "skip-quest", skip)
    assert set(skipped) - ENVELOPE == field_names("Project.Api.SkipQuestResponseContentsEntityBase")
    assert skipped["first_rewards"] == [] and sum(row["amount"] for row in skipped["clear_rewards"]) == 2 * gain
    assert tickets(context, quest) == 1 and points(context, event) == 3 * gain
    before = snapshot(context)
    call(context, ROUTE + "skip-quest", skip, expected=409)
    assert snapshot(context) == before


def test_the_formation_is_kept_for_the_boss_the_raid_refers_to(raid):
    context, event = raid
    quests = levels(context, event)
    unit, formation = fortify(context, quests[1])
    call(context, FORMATION, formation)
    reference = quests[1]["ref_m_disaster_quest_id"]
    boss = next(row["m_disaster_boss_id"] for name in ("m_disaster_boss_appears", "m_disaster_sp_boss_appears")
                for row in table(context, name) if row["m_disaster_quest_id"] == reference)
    saved = [row for row in records(context)["t_disaster_parties"]["up"] if row["disaster_type"] == 5]
    assert [(row["m_disaster_boss_id"], row["m_disaster_quest_id"]) for row in saved] == [(boss, reference)]
    before = snapshot(context)
    call(context, FORMATION, formation)
    assert snapshot(context) == before
    referred = {row["ref_m_disaster_quest_id"] for row in quests.values()}
    other = next(row["id"] for row in table(context, "m_disaster_quests") if row["id"] not in referred)
    for identifier in (other, 0):
        call(context, FORMATION, {**formation, "m_disaster_quest_id": identifier}, expected=400)
    assert snapshot(context) == before


def test_the_formation_cannot_be_saved_before_the_raid_is_joined(setup_gameplay, monkeypatch):
    context = setup_gameplay
    monkeypatch.setitem(DEFAULT_RULES, "event_open_all", 1)
    prepare(context, chapters=True)
    event = next(row for row in table(context, "m_events") if row["type"] == RAID.event_type)
    unit, formation = fortify(context, levels(context, event)[1])
    before = snapshot(context)
    call(context, FORMATION, formation, expected=400)
    assert snapshot(context) == before
