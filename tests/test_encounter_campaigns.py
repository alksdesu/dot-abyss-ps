import json
from datetime import datetime, timedelta

from types import SimpleNamespace

import pytest

from dotabyss_ps.gameplay_catalog import GameplayCatalog, JST
from dotabyss_ps.gameplay_encounter import tier_options
from dotabyss_ps.gameplay_encounter_campaign import bonus_appearances, campaign_encounters
from test_gameplay import NOW, call, gameplay_master, setup_gameplay, snapshot
from test_training_encounter_modes import clock, edit, prepare, records, supply, victory


def start_campaign(context, chapters=True):
    prepare(context, chapters=chapters)
    call(context, "api/idle-exploration/campaign/join", {"m_encounter_campaign_id": 10000})
    call(context, "api/party/idle-exploration/edit", {"party_no": 1, "characters": [{"position_no": 1, "t_character_id": 1, "t_weapon_id": 0}]})
    call(context, "api/party/idle-exploration/assign", {"party_no": 1, "assign_to": 701})


def campaign_encounter(context, kind=10):
    return next(row for row in records(context)["t_idle_exploration_encounters"]["up"] if row["encount_type"] == kind)


def campaign_progress(context):
    return json.loads(snapshot(context)[1])["features"]["encounter"]["data"]["campaigns"]


def test_campaign_encounters_stay_available_beyond_their_last_level_tier(gameplay_master):
    schema, tables = gameplay_master
    game = SimpleNamespace(catalog=GameplayCatalog(tables, schema))
    highest = max(row["enemy_level"] for row in game.catalog.rows("m_idle_exploration_levels"))
    for campaign in game.catalog.rows("m_encounter_campaigns"):
        assert tier_options(campaign_encounters(game, campaign), highest), campaign["id"]


def test_every_campaign_meets_only_its_own_quests_at_every_level(gameplay_master):
    schema, tables = gameplay_master
    game = SimpleNamespace(catalog=GameplayCatalog(tables, schema))
    levels = sorted({row["enemy_level"] for row in game.catalog.rows("m_idle_exploration_levels")})
    for campaign in game.catalog.rows("m_encounter_campaigns"):
        quests = [row["m_encounter_quest_id"] for row in sorted(game.catalog.rows("m_encounter_campaign_quests"), key=lambda row: row["id"])
                  if row["group_id"] == campaign["m_encounter_campaign_quest_group_id"]]
        met = [tier_options(campaign_encounters(game, campaign), level) for level in levels]
        assert all(len(options) == 1 for options in met), campaign["id"]
        order = [quests.index(options[0]["m_encounter_quest_id"]) for options in met]
        assert order == sorted(order) and order[0] == 0, campaign["id"]


def test_bonus_appearances_follow_the_appearance_table():
    columns = {
        "m_encounter_campaign_quests": ("id", "group_id", "exploration_level", "m_encounter_quest_id"),
        "m_encounter_campaign_bonus_quests": ("id", "group_id", "m_encounter_quest_id", "bonus_quest_time_limit",
                                              "m_encounter_campaign_bonus_quest_appear_group_id"),
        "m_encounter_campaign_bonus_quest_appears": ("id", "group_id", "m_encounter_quest_id"),
    }
    tables = {
        "m_encounter_campaign_quests": [[1, 5, 20, 102], [2, 5, 10, 101], [3, 6, 10, 109]],
        "m_encounter_campaign_bonus_quests": [[1, 5, 201, 60, 71], [2, 5, 202, 60, 72], [3, 6, 209, 60, 71]],
        "m_encounter_campaign_bonus_quest_appears": [[1, 71, 102], [2, 71, 101], [3, 71, 109], [4, 72, 102], [5, 73, 101]],
    }
    schema = {"tables": {name: [{"name": key} for key in fields] for name, fields in columns.items()}}
    game = SimpleNamespace(catalog=GameplayCatalog(tables, schema))
    definition = {"m_encounter_campaign_quest_group_id": 5, "m_encounter_campaign_bonus_quest_group_id": 5}
    assert bonus_appearances(game, definition) == [
        {"m_encounter_quest_id": 101, "m_encounter_quest_id_bonus": 201, "exploration_level": 10},
        {"m_encounter_quest_id": 102, "m_encounter_quest_id_bonus": 201, "exploration_level": 20},
        {"m_encounter_quest_id": 102, "m_encounter_quest_id_bonus": 202, "exploration_level": 20}]


def test_campaign_listing_offers_every_bonus_quest_the_quest_met_at_each_level(setup_gameplay):
    c = setup_gameplay
    prepare(c, chapters=True)
    catalog = GameplayCatalog(c.tables, c.schema)
    campaign = catalog.get("m_encounter_campaigns", 10000)
    levels = {row["m_encounter_quest_id"]: row["exploration_level"] for row in catalog.rows("m_encounter_campaign_quests")
              if row["group_id"] == campaign["m_encounter_campaign_quest_group_id"]}
    bonuses = {row["m_encounter_quest_id"] for row in catalog.rows("m_encounter_campaign_bonus_quests")
               if row["group_id"] == campaign["m_encounter_campaign_bonus_quest_group_id"]}
    spans = {row["m_encounter_quest_id"]: range(row["border_enemy_level_low"], row["border_enemy_level_high"] + 1)
             for row in catalog.rows("m_idle_exploration_encounters") if row["group_id"] == campaign["m_idle_exploration_encount_group_id"]}
    encounters = call(c, "api/idle-exploration/campaign/10000", method="GET")["encounters"]
    assert all(entry["exploration_level"] == levels[entry["m_encounter_quest_id"]] for entry in encounters)
    groups = {}
    for entry in encounters:
        groups.setdefault(entry["m_encounter_quest_id_bonus"], []).append(entry["m_encounter_quest_id"])
    assert set(groups) == bonuses and all(len(quests) == len(set(quests)) for quests in groups.values())
    met = {row["enemy_level"] for row in catalog.rows("m_idle_exploration_levels")} & {level for span in spans.values() for level in span}
    assert met
    for enemy_level in met:
        assert all(sum(enemy_level in spans[quest] for quest in quests) == 1 for quests in groups.values()), enemy_level


def test_campaign_join_supply_and_listing_are_idempotent(setup_gameplay):
    c = setup_gameplay
    prepare(c, chapters=True)
    assert supply(c, 4)["amount"] == 3
    view = call(c, "api/idle-exploration/campaign/10000", method="GET")
    assert view["extend_map_areas"] == [701] and view["encounters"]
    assert view["additional_encounter_supply"] == 3 and view["require_clear_count"] == 2
    call(c, "api/idle-exploration/campaign/join", {"m_encounter_campaign_id": 10000})
    assert supply(c, 4)["amount"] == supply(c, 4)["capacity"] == 6
    before = snapshot(c)
    call(c, "api/idle-exploration/campaign/join", {"m_encounter_campaign_id": 10000})
    assert snapshot(c) == before
    assert campaign_progress(c)["current_id"] == 10000
    assert any(row["m_idle_exploration_map_area_id"] == 701 for row in records(c)["t_idle_exploration_map_areas"]["up"])


def test_campaign_normal_clears_generate_bonus_and_bonus_does_not_recurse(setup_gameplay, monkeypatch):
    c = setup_gameplay
    start_campaign(c)
    for index in (1, 2):
        clock(monkeypatch, NOW + timedelta(seconds=index * 110))
        call(c, "api/idle-exploration", {"sequence": ""})
        row = campaign_encounter(c)
        call(c, "api/idle-exploration/encounter/start-quest", {"t_idle_exploration_encounter_id": row["id"], "party_no": 1})
        body = victory(c)
        call(c, "api/idle-exploration/encounter/clear-quest", body)
        before = snapshot(c)
        call(c, "api/idle-exploration/encounter/clear-quest", body)
        assert snapshot(c) == before
    bonus = campaign_encounter(c, 11)
    assert bonus["m_encounter_quest_id"] >= 20000000
    entry = campaign_progress(c)["entries"]["10000"]
    assert sum(entry["clear_counts"].values()) == 2 and entry["bonus_progress"] == 0
    call(c, "api/idle-exploration/encounter/start-quest", {"t_idle_exploration_encounter_id": bonus["id"], "party_no": 1})
    call(c, "api/idle-exploration/encounter/clear-quest", victory(c))
    entry = campaign_progress(c)["entries"]["10000"]
    assert sum(entry["clear_counts"].values()) == 3 and entry["bonus_progress"] == 0
    assert not any(row["encount_type"] == 11 for row in records(c)["t_idle_exploration_encounters"]["up"])
    assert supply(c, 4)["amount"] == 3


@pytest.mark.parametrize("level", [7, None])
def test_bonus_quest_shares_the_tier_of_the_cleared_quest_and_is_announced(setup_gameplay, monkeypatch, level):
    c = setup_gameplay
    catalog = GameplayCatalog(c.tables, c.schema)
    start_campaign(c, chapters=level is None)
    if level:
        point = next(row["require_point"] for row in catalog.rows("m_idle_exploration_levels") if row["level"] == level)
        edit(c, lambda state, _: state["records"]["t_idle_exploration_statuses"]["up"][0].update(point=point))
    cleared = []
    for index in (1, 2):
        clock(monkeypatch, NOW + timedelta(seconds=index * 110))
        call(c, "api/idle-exploration", {"sequence": ""})
        row = campaign_encounter(c)
        call(c, "api/idle-exploration/encounter/start-quest", {"t_idle_exploration_encounter_id": row["id"], "party_no": 1})
        cleared.append((row["m_encounter_quest_id"], call(c, "api/idle-exploration/encounter/clear-quest", victory(c))))
    campaign = catalog.get("m_encounter_campaigns", 10000)
    first = min(row["m_encounter_quest_id"] for row in catalog.rows("m_encounter_campaign_quests")
                if row["group_id"] == campaign["m_encounter_campaign_quest_group_id"])
    quest, bonus = (catalog.get("m_encounter_quests", identifier) for identifier in (cleared[1][0], campaign_encounter(c, 11)["m_encounter_quest_id"]))
    assert quest["id"] not in (first, bonus["id"])
    assert (bonus["stage_id"], bonus["recommended_power"]) == (quest["stage_id"], quest["recommended_power"])
    assert "bonus_encounter_quest_appear" not in (cleared[0][1]["notifies"] or {})
    assert cleared[1][1]["notifies"]["bonus_encounter_quest_appear"] == [{"m_encounter_quest_id": bonus["id"]}]


def test_expired_campaign_preserves_started_battle_and_disallows_new_join(setup_gameplay, monkeypatch):
    c = setup_gameplay
    (c.settings.data_dir / "gameplay-rules.json").write_text('{"event_open_all":0}', encoding="utf-8")
    opened = datetime(2026, 6, 22, 23, 59, tzinfo=JST)
    clock(monkeypatch, opened)
    start_campaign(c)
    clock(monkeypatch, opened + timedelta(seconds=110))
    call(c, "api/idle-exploration", {"sequence": ""})
    row = campaign_encounter(c)
    call(c, "api/idle-exploration/encounter/start-quest", {"t_idle_exploration_encounter_id": row["id"], "party_no": 1})
    body = victory(c)
    clock(monkeypatch, datetime(2026, 6, 23, 6, tzinfo=JST))
    call(c, "api/idle-exploration/encounter/clear-quest", body)
    assert sum(campaign_progress(c)["entries"]["10000"]["clear_counts"].values()) == 1
    call(c, "api/idle-exploration/campaign/join", {"m_encounter_campaign_id": 10000}, expected=409)
    assert supply(c, 4)["capacity"] == 3
    call(c, "api/idle-exploration", {"sequence": ""})
    assert not records(c)["t_idle_exploration_encounters"]["up"]


def test_switching_campaign_stops_old_area_spawns_and_join_does_not_refill(setup_gameplay, monkeypatch):
    c = setup_gameplay
    start_campaign(c)
    call(c, "api/idle-exploration/campaign/join", {"m_encounter_campaign_id": 10001})
    clock(monkeypatch, NOW + timedelta(hours=1))
    call(c, "api/idle-exploration", {"sequence": ""})
    assert not records(c)["t_idle_exploration_encounters"]["up"]
    call(c, "api/party/idle-exploration/assign", {"party_no": 1, "assign_to": 702})
    clock(monkeypatch, NOW + timedelta(hours=1, seconds=110))
    call(c, "api/idle-exploration", {"sequence": ""})
    row = campaign_encounter(c)
    call(c, "api/idle-exploration/encounter/start-quest", {"t_idle_exploration_encounter_id": row["id"], "party_no": 1})
    call(c, "api/idle-exploration/encounter/surrender-quest", {"play_time": 0})
    assert supply(c, 4)["amount"] == 5
    call(c, "api/idle-exploration/campaign/join", {"m_encounter_campaign_id": 10001})
    assert supply(c, 4)["amount"] == 5
    assert campaign_progress(c)["origins"][str(row["id"])]["campaign_id"] == 10001


def test_campaign_interval_covers_every_area_and_logs_what_was_met(setup_gameplay, monkeypatch):
    c = setup_gameplay
    start_campaign(c)
    call(c, "api/party/idle-exploration/assign", {"party_no": 1, "assign_to": 101})
    clock(monkeypatch, NOW + timedelta(seconds=110))
    logs = call(c, "api/idle-exploration", {"sequence": ""})["log_messages"]
    row = campaign_encounter(c, 0)
    assert row["m_idle_exploration_map_area_id"] == 101
    assert [(log["bind"]["m_encounter_quest_id"], log["bind"]["m_idle_exploration_map_area_id"]) for log in logs
            if log["type"] == 200] == [(row["m_encounter_quest_id"], 101)]
    call(c, "api/idle-exploration/encounter/start-quest", {"t_idle_exploration_encounter_id": row["id"], "party_no": 1})
    call(c, "api/idle-exploration/encounter/clear-quest", victory(c))
    logs = call(c, "api/idle-exploration", {"sequence": logs[-1]["sequence"]})["log_messages"]
    assert [log["bind"]["m_encounter_quest_id"] for log in logs if log["type"] == 201] == [row["m_encounter_quest_id"]]
    area = next(item for item in records(c)["t_idle_exploration_map_areas"]["up"] if item["m_idle_exploration_map_area_id"] == 101)
    assert area["last_sortie_party_no"] == 1


def test_campaign_battles_remember_their_party_on_the_campaign(setup_gameplay, monkeypatch):
    c = setup_gameplay
    start_campaign(c)
    clock(monkeypatch, NOW + timedelta(seconds=110))
    call(c, "api/idle-exploration", {"sequence": ""})
    call(c, "api/idle-exploration/encounter/start-quest", {"t_idle_exploration_encounter_id": campaign_encounter(c)["id"], "party_no": 1})
    assert records(c)["t_encounter_campaigns"]["up"][0]["last_sortie_party_no"] == 1
    assert all(row["last_sortie_party_no"] == 0 for row in records(c)["t_idle_exploration_map_areas"]["up"])
