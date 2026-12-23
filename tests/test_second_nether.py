import copy
import json
from collections import Counter
from datetime import timedelta

import pytest

from dotabyss_ps.admin_actions import apply_action
from dotabyss_ps.gameplay import Gameplay
from dotabyss_ps.gameplay_battle_session import battle_state
from dotabyss_ps.gameplay_catalog import GameplayError
from dotabyss_ps.gameplay_missions import Missions
from dotabyss_ps.gameplay_nether_bags import EQUIPMENT_BAG, open_bags, weapon_pools
from dotabyss_ps.gameplay_nether_codes import add_code, category_levels, code_rows, level_limits, offer_codes, owned_levels
from dotabyss_ps.gameplay_nether_configuration import select_nether
from dotabyss_ps.gameplay_nether_events import apply_event_effect, erosion
from dotabyss_ps.gameplay_nether_map import FloorContents, generate_map
from dotabyss_ps.gameplay_nether_mileage import passed_milestones
from dotabyss_ps.gameplay_nether_state import add_item, ensure, held_items, meets, point_view, run, shared_state, state
from dotabyss_ps.gameplay_records import find, put, rows
from test_battle_rewards import reward_game, reward_master
from test_nether_campaign import coordinates, execute
from test_nether_growth import game_with_party

SECOND = {"m_nether_id": 2, "m_nether_map_id": 2}
FIRST = {"m_nether_id": 1, "m_nether_map_id": 1}


@pytest.fixture
def game(reward_game):
    game = game_with_party(reward_game)
    put(game.state, "t_feature_locks", {"m_feature_lock_id": 1012}, {"is_unlocked": True})
    for item in (200002, 200007, 200008):
        put(game.state, "t_items", {"m_item_id": item}, {"amount": 100})
    return game


def depart(game, nether=SECOND, tickets=1, **changes):
    execute(game, "nether/start", {**nether, "party_no": 1, "use_ticket": tickets, "start_floor_level": 0,
                                   "difficulty_level": int(nether is SECOND), **changes})
    return select_nether(game, nether["m_nether_id"])


def tickets(game):
    return find(game.state, "t_items", m_item_id=200002)["amount"]


def reload(game):
    restored = json.loads(json.dumps([game.state, game.progress]))
    return Gameplay(*restored, game.catalog, game.user_id, game.now, game.rules)


def place(view, part_id, *, kind=4):
    """Put the party on a floor whose event offers the given option, and return the request selecting it."""
    parts = [f"m_nether_floor_event_part_id_{index}" for index in range(1, 5)]
    event = next(row for row in view.catalog.rows("m_nether_floor_events") if part_id in [row[key] for key in parts])
    template = next(row["id"] for row in view.catalog.rows("m_nether_map_floors") if row["m_nether_map_id"] == 2 and row["type"] == kind)
    floor = next(row for row in run(view)["floors"] if row["floor_level"] == 1)
    floor.update(m_nether_map_floor_id=template, extend_id=event["id"])
    ensure(view).update(floor_level=1, floor_index=floor["floor_index"], m_nether_map_floor_id=template, status=2)
    return {**coordinates(floor), "select_number": [event[key] for key in parts].index(part_id) + 1, "m_nether_code_id": 0}


def settle_codes(game, view):
    while ensure(view)["m_nether_code_ids"]:
        offered, owned = ensure(view)["m_nether_code_ids"][0], owned_levels(view)
        full = offered not in owned and len(owned) >= point_view(view)["max_nether_code"]
        execute(game, "nether/fix-code", {**SECOND, "m_nether_code_id": offered, "remove_m_nether_code_id": next(iter(owned)) if full else 0})
    while len(owned_levels(view)) > point_view(view)["max_nether_code"]:
        execute(game, "nether/fix-code", {**SECOND, "m_nether_code_id": 0, "remove_m_nether_code_id": next(iter(owned_levels(view)))})


def fight(game, view, floor):
    execute(game, "nether/start-battle", coordinates(floor))
    session = battle_state(game)["active"]
    assert session["quest_type"] == 111
    stage = session["stage_detail"]
    execute(game, "nether/clear-battle", {**coordinates(floor),
            "character_hps": [{"m_character_id": int(key), "current_hp_ratio": 1000} for key in run(view)["hp"]],
            "stage_results": {"play_time": 1, "destroyed_enemies": [row["sid"] for row in stage["enemies"]],
                              "drop_items": [row["sid"] for row in stage["drops"]], "mana_gem_count": 0, "top_fc_damage": 100,
                              "average_fps": 60, "character_damages": [], "total_damage": 1000,
                              "passed_floor_parts": [row["sid"] for row in stage["floor_parts"]], "clear_rank": 0}})


def visit(game, view, floor):
    kind = view.catalog.get("m_nether_map_floors", floor["m_nether_map_floor_id"])["type"]
    if kind in (4, 5, 7):
        event = view.catalog.get("m_nether_floor_events", floor["extend_id"])
        for choice in range(1, 5):
            part_id = event[f"m_nether_floor_event_part_id_{choice}"]
            part = part_id and view.catalog.get("m_nether_floor_event_parts", part_id)
            if part and not any(part[f"target_type_{index}"] in (7, 15) for index in (1, 2, 3)):
                execute(game, "nether/update-event", {**coordinates(floor), "select_number": choice, "m_nether_code_id": 0})
                settle_codes(game, view)
                break
        kind = view.catalog.get("m_nether_map_floors", floor["m_nether_map_floor_id"])["type"]
    if kind in (1, 2, 3):
        fight(game, view, floor)
        settle_codes(game, view)
    return kind


def test_all_thirty_floors_are_playable_and_pay_mileage(game):
    view = depart(game)
    kinds, bands = Counter(), set()
    for level in range(1, 31):
        ensure(view).update(nether_gold=100000, treasure_key=50)
        run(view)["hp"] = dict.fromkeys(run(view)["hp"], 1000)
        if ensure(view)["status"] == 3:
            execute(game, "nether/continue", {**SECOND, "floor_level": level - 1, "use_ticket": 1, "lock_items": []})
        listed = game.execute("api/nether", "GET", dict(SECOND))["t_nether_map_floors"]
        floor = next(row for row in listed if row["floor_level"] == level and not row["is_hidden"])
        template = view.catalog.get("m_nether_map_floors", floor["m_nether_map_floor_id"])
        assert template["min_erosion_point"] <= ensure(view)["erosion_point"] <= template["max_erosion_point"]
        bands.add(template["min_erosion_point"])
        before = ensure(view)["erosion_point"]
        execute(game, "nether/update", coordinates(floor))
        assert level > 1 or ensure(view)["erosion_point"] == before + 5
        kinds[visit(game, view, run(view)["floors"][listed.index(floor)])] += 1
        if level == 15:
            ensure(view).update(erosion_point=150)
        game = reload(game)
        view = select_nether(game, 2)
    assert ensure(view)["status"] == 8 and ensure(view)["max_cleared_difficulty_level"] == 1
    assert ensure(view)["max_erosion_point"] >= 150
    assert kinds[2] == 3 and kinds[1] > 0 and 0 < len(kinds) and 101 in bands
    levels = sum(owned_levels(view).values())
    result = execute(game, "nether/result", {**SECOND, "use_item_flag": 0})
    assert result["result_score"] == 3000 and result["result_rank"] == 30
    points = result["nether_code_points"]
    assert points["Mileage"] >= levels * game.rules["nether_mileage_per_code_level"] and not any(points[key] for key in points if key != "Mileage")
    assert result["t_nether_point"]["mileage_point"] == points["Mileage"]
    assert game.catalog.get("m_payment_recommends", 250018)["condition_value"] == 30
    reached = {"situation_type": 210000, "target_id": 2, "sub_target_id": 0, "mission_type": 1}
    evaluator = Missions(game.state, game.progress, game.catalog, game.now, game.user_id, game.rules)
    assert evaluator.value(reached) == 30 and evaluator.value({**reached, "target_id": 1}) == 0
    assert "120002:0:0" not in game.progress["features"]["statistics"]["data"]["totals"]


def test_both_expeditions_run_side_by_side(game):
    first, second = depart(game, FIRST), depart(game)
    assert (run(first)["id"], run(second)["id"]) == (1, 2)
    add_item(first, 200003, 4)
    add_item(second, 200003, 9)
    ensure(second)["nether_gold"] = 777
    assert [row["amount"] for row in held_items(first)] == [4]
    code = next(row["id"] for row in game.catalog.rows("m_nether_codes") if row["m_nether_id"] == 2)
    add_code(second, code)
    assert not code_rows(first) and ensure(first)["nether_gold"] != 777
    execute(game, "nether/cancel", FIRST)
    assert state(first)["run"] is None and run(second)["id"] == 2
    assert not held_items(first) and [row["amount"] for row in held_items(second)] == [9]
    assert owned_levels(second) == {code: 1}
    assert {row["m_nether_type"]: row["party_no"] for row in game.state["records"]["t_nether_last_parties"]["up"]} == {1: 1, 2: 1}


def test_progress_saved_for_a_single_nether_belongs_to_the_first(game):
    view = depart(game, FIRST)
    entry = shared_state(game)["nethers"].pop("1")
    flat = game.progress["features"]["nether"]["data"]
    del flat["nethers"]
    flat.update({key: entry[key] for key in ("run", "points", "total_score", "spheres", "free_entries", "last_result")})
    game = reload(game)
    assert run(game)["id"] == 1 and state(select_nether(game, 2))["run"] is None
    assert set(shared_state(game)["nethers"]) == {"1", "2"}
    assert view is not None


def test_free_entries_stack_for_three_days_and_go_before_tickets(game):
    view = select_nether(game, 2)
    assert point_view(view)["free_stack"] == 3
    depart(game, tickets=5)
    assert point_view(view)["free_stack"] == 0 and tickets(game) == 98
    assert run(view)["score_multiplier"] == 5
    execute(game, "nether/cancel", SECOND)
    game.now += timedelta(days=9)
    assert point_view(select_nether(game, 2))["free_stack"] == 3
    depart(game)
    assert tickets(game) == 98 and point_view(select_nether(game, 2))["free_stack"] == 2


def test_the_second_nether_checks_its_own_unlock_and_difficulty(game):
    find(game.state, "t_feature_locks", m_feature_lock_id=1012)["is_unlocked"] = False
    with pytest.raises(GameplayError, match="unlock"):
        depart(game)
    find(game.state, "t_feature_locks", m_feature_lock_id=1012)["is_unlocked"] = True
    for level in (0, 2):
        with pytest.raises(GameplayError, match="difficulty"):
            depart(game, difficulty_level=level)


def test_codes_level_up_to_their_limit_and_use_the_effect_of_the_level(game):
    view = depart(game)
    limits = level_limits(view)
    assert {limits[row["id"]] for row in game.catalog.rows("m_nether_codes") if row["m_nether_id"] == 1} == {1}
    for level in range(1, 4):
        assert add_code(view, 130024)["amount"] == level
    with pytest.raises(GameplayError, match="highest level"):
        add_code(view, 130024)
    ensure(view)["erosion_point"] = 50
    erosion(view, 10)
    assert ensure(view)["erosion_point"] == 55
    assert category_levels(view)[3] == 3
    add_code(view, 140024)
    assert category_levels(view)[3] == 2 and category_levels(view)[4] == 0


def test_offers_can_be_declined_but_chaos_codes_cannot(game):
    view = depart(game)
    offer_codes(view, 2)
    decline = {**SECOND, "m_nether_code_id": 0, "remove_m_nether_code_id": 0}
    assert execute(game, "nether/fix-code", decline)["t_nether_code"] is None
    assert ensure(view)["m_nether_code_ids"] and not owned_levels(view)
    execute(game, "nether/fix-code", decline)
    assert not ensure(view)["m_nether_code_ids"]
    apply_event_effect(view, 9, 1)
    offered = ensure(view)["m_nether_code_ids"]
    assert ensure(view)["last_code_lotte_rarity_type"] == 10
    assert {game.catalog.get("m_nether_codes", identifier)["type"] for identifier in offered} == {2}
    with pytest.raises(GameplayError, match="cannot be declined"):
        execute(game, "nether/fix-code", decline)
    execute(game, "nether/fix-code", {**decline, "m_nether_code_id": offered[0]})
    assert owned_levels(view) == {offered[0]: 1} and ensure(view)["last_code_lotte_rarity_type"] == 0


def test_codes_granted_over_capacity_wait_for_a_replacement(game):
    view = depart(game)
    capacity = point_view(view)["max_nether_code"]
    assert capacity == 10
    ordinary = [row["id"] for row in game.catalog.rows("m_nether_codes") if row["m_nether_id"] == 2 and row["type"] == 1]
    for identifier in ordinary[:capacity]:
        add_code(view, identifier)
    removal = {**SECOND, "m_nether_code_id": 0, "remove_m_nether_code_id": ordinary[0]}
    with pytest.raises(GameplayError):
        execute(game, "nether/fix-code", removal)
    add_code(view, ordinary[capacity])
    assert execute(game, "nether/fix-code", removal)["remove_t_nether_code"]["amount"] == 0
    assert len(owned_levels(view)) == capacity
    ensure(view)["m_nether_code_ids"] = [ordinary[0]]
    with pytest.raises(GameplayError, match="capacity"):
        execute(game, "nether/fix-code", {**removal, "m_nether_code_id": ordinary[0], "remove_m_nether_code_id": 0})
    ensure(view)["m_nether_code_ids"] = [ordinary[1]]
    execute(game, "nether/fix-code", {**removal, "m_nether_code_id": ordinary[1], "remove_m_nether_code_id": 0})
    assert owned_levels(view)[ordinary[1]] == 2


def test_the_roulette_gets_harder_until_it_ends_with_a_chaos_code(game):
    view = depart(game)
    request = place(view, 80001)
    ratios, won = [], 0
    for _ in range(100):
        response = execute(game, "nether/update-event", request)
        ratios.append(response["roulette"]["next_ratio"])
        assert response["roulette"]["success_count"] == ensure(view)["roulette_success_count"]
        if not response["roulette"]["is_success"]:
            break
        won += 1
        assert response["t_nether_code"]["amount"] >= 1 and not run(view)["resolved"]
    assert ratios == [max(100, 800 - 200 * min(count, won)) for count in range(1, won + 2)]
    assert run(view)["resolved"] == [f"1:{request['floor_index']}"]
    assert ensure(view)["last_code_lotte_rarity_type"] == 10 and sum(owned_levels(view).values()) == won


def test_the_altar_takes_the_coins_it_is_offered(game):
    view = depart(game)
    request = place(view, 80011)
    ensure(view)["nether_gold"] = 0
    with pytest.raises(GameplayError, match="requirements"):
        execute(game, "nether/update-event", request)
    ensure(view)["nether_gold"] = 301
    contents = execute(game, "nether/update-event", request)["grant_contents"]
    assert ensure(view)["nether_gold"] == 0 and len(contents) == 3
    assert sum(row["amount"] for row in held_items(view)) == 3
    ensure(view)["nether_gold"] = 301
    apply_event_effect(view, 11, 500)
    assert ensure(view)["nether_gold"] == 151


@pytest.mark.parametrize("part,extra", [(1000, 0), (2000, 1)])
def test_treasure_floors_give_bags_of_their_depth(game, part, extra):
    view = depart(game)
    contents = execute(game, "nether/update-event", place(view, part, kind=7))["grant_contents"]
    definition = game.catalog.get("m_items", contents[0]["content_id"])
    assert len(contents) == 1 and definition["type"] == 91 and definition["id"] // 100 == 2104
    assert definition["rarity"] == 2 + extra


def test_events_and_shops_follow_the_official_weights(game):
    contents = FloorContents(game)
    for table, relation, field in (("m_nether_floor_events", "m_nether_floor_event_relations", "m_nether_floor_event_id"),
                                   ("m_nether_floor_shops", "m_nether_floor_shop_relations", "m_nether_floor_shop_id")):
        expected = {(row["m_nether_map_floor_id"], row[field]) for row in game.catalog.rows(relation)}
        assert {(floor, key) for floor, rows in contents.pool(table, relation, field).items() for key, _ in rows} == expected
        assert all(floor["extend_id"] in dict(contents.pool(table, relation, field)[floor["m_nether_map_floor_id"]])
                   for map_id in (1, 2) for floor in generate_map(select_nether(game, map_id), map_id, 7)
                   if (game.catalog.get("m_nether_map_floors", floor["m_nether_map_floor_id"])["type"] == 6) == ("shop" in table)
                   and game.catalog.get("m_nether_map_floors", floor["m_nether_map_floor_id"])["type"] in (4, 5, 6, 7))


@pytest.mark.parametrize("nether,limit", [(FIRST, 100), (SECOND, 10000000)])
def test_floors_ahead_follow_the_erosion_when_the_map_is_reopened(game, nether, limit):
    view = depart(game, nether)
    before = copy.deepcopy(run(view)["floors"])
    erosion(view, 1000)
    assert ensure(view)["erosion_point"] == ensure(view)["max_erosion_point"] == min(limit, 1000)
    after = game.execute("api/nether", "GET", dict(nether))["t_nether_map_floors"]
    assert after != before
    for floor in after:
        template = game.catalog.get("m_nether_map_floors", floor["m_nether_map_floor_id"])
        assert template["min_erosion_point"] <= ensure(view)["erosion_point"] <= template["max_erosion_point"]
        assert floor["m_nether_map_floor_prev_ids"] == [row["m_nether_map_floor_id"] for row in after if row["floor_level"] == floor["floor_level"] - 1]
    ensure(view)["erosion_point"] = 0
    assert game.execute("api/nether", "GET", dict(nether))["t_nether_map_floors"] == before


def test_expeditions_begun_before_the_floor_bands_keep_their_map(game):
    view = depart(game, FIRST)
    del run(view)["map_version"]
    ensure(view)["erosion_point"] = 90
    before = copy.deepcopy(run(view)["floors"])
    after = game.execute("api/nether", "GET", dict(FIRST))["t_nether_map_floors"]
    assert [{**row, "is_hidden": 0} for row in after] == [{**row, "is_hidden": 0} for row in before]


def test_secret_floors_open_by_keys_coins_and_healthy_parties(game):
    view = depart(game)
    current, hp = ensure(view), run(view)["hp"]
    rules = {row["restrict_type"]: row for row in view.catalog.rows("m_nether_floor_restricts")}
    current.update(treasure_key=0, nether_gold=99)
    hp[next(iter(hp))] = 0
    assert not any(meets(view, rules[kind]) for kind in (2, 3, 4))
    current.update(treasure_key=1, nether_gold=100)
    hp[next(iter(hp))] = 1
    assert all(meets(view, rules[kind]) for kind in (2, 3, 4))


@pytest.mark.parametrize("nether", [FIRST, SECOND])
def test_skipping_from_the_party_screen_begins_the_expedition(game, nether):
    body = {**nether, "start_floor_level": 0, "is_rare": 0, "party_no": 1, "lock_items": [], "difficulty_level": int(nether is SECOND)}
    response = execute(game, "nether/skip", body)
    view = select_nether(game, nether["m_nether_id"])
    assert response["party_detail"] and ensure(view)["floor_level"] == 10 and ensure(view)["status"] == 3
    paid = tickets(game), point_view(view)["free_stack"]
    assert paid == ((99, 0) if nether is FIRST else (100, 2))
    ensure(view)["m_nether_code_ids"] = []
    execute(game, "nether/skip", {**body, "start_floor_level": 10})
    assert (tickets(game), point_view(view)["free_stack"]) == ((98, 0) if nether is FIRST else (100, 1))
    assert ensure(view)["floor_level"] == 20


def test_mileage_rewards_arrive_once_and_raise_the_starting_bonuses(game):
    view = select_nether(game, 2)
    base = point_view(view)
    state(view)["mileage_point"] = 2000
    key = find(game.state, "t_items", m_item_id=200002)["amount"]
    response = execute(game, "nether/convert-mileage", {"m_nether_id": 2, "current_mileage": 2000})
    assert response["received_reward_ids"] == list(range(1, 9))
    assert response["before_t_nether_point"]["received_mileage_point"] == 0
    after = response["after_t_nether_point"]
    assert after["received_mileage_point"] == 2000 and after["max_code_reload"] == base["max_code_reload"] + 1
    assert after["start_nether_gold"] == base["start_nether_gold"] + 10 and after["sphere_point_ratio"] == 30
    assert find(game.state, "t_items", m_item_id=200002)["amount"] == key + 1
    again = execute(game, "nether/convert-mileage", {"m_nether_id": 2, "current_mileage": 2000})
    assert not again["received_reward_ids"] and not again["granted_contents"]


def test_looping_mileage_rewards_repeat_every_fifty_thousand(game):
    view = select_nether(game, 2)
    loop = [row["id"] for row in game.catalog.rows("m_nether_mileage_rewards") if row["loop_type"] == 1]
    assert [row["id"] for row, _ in passed_milestones(view, 20000, 25000)] == loop[:2]
    assert {times for _, times in passed_milestones(view, 20000, 170000)} == {3}
    whole = Counter()
    for start in range(0, 170000, 1700):
        whole.update({row["id"]: times for row, times in passed_milestones(view, start, start + 1700)})
    assert whole == Counter({row["id"]: times for row, times in passed_milestones(view, 0, 170000)})


def test_the_opening_story_is_marked_read(game):
    execute(game, "nether/read-novel", {"m_novel_other_id": 100007})
    assert find(game.state, "t_novel_others", m_novel_other_id=100007)["is_unread"] == 0
    with pytest.raises(GameplayError):
        execute(game, "nether/read-novel", {"m_novel_other_id": 1})


def test_the_console_edits_the_chosen_nether(game):
    first, second = depart(game, FIRST), depart(game)
    apply_action(game, "nether.resources", {"nether_id": 2, "nether_gold": 4321, "erosion_point": 130})
    apply_action(game, "nether.points", {"nether_id": 2, "mileage_point": 500, "free_stack": 1})
    apply_action(game, "nether.hp", {"nether_id": 2, "ratio": 10})
    assert ensure(second)["nether_gold"] == 4321 and ensure(second)["max_erosion_point"] == 130
    assert ensure(first)["nether_gold"] != 4321 and set(run(first)["hp"].values()) == {1000}
    assert point_view(second)["mileage_point"] == 500 and point_view(first)["mileage_point"] == 0


def bag(game, **wanted):
    return next(row for row in game.catalog.rows("m_items") if row["type"] == EQUIPMENT_BAG
                and all(row[key] == value for key, value in wanted.items() if key != "text") and wanted.get("text", "") in row["name"])


def reward(item, amount=1):
    return {"content_type": 30, "content_id": item["id"], "amount": amount}


def test_every_bag_opens_into_the_weapon_it_names(game):
    bags = [row for row in game.catalog.rows("m_items") if row["type"] == EQUIPMENT_BAG]
    assert len(bags) > 100
    for item in bags:
        opened = open_bags(game, [reward(item, 2)])
        assert [row["amount"] for row in opened] == [1, 1]
        for row in opened:
            weapon = game.catalog.get("m_weapons", row["content_id"])
            if item["id"] == 190049:
                assert (weapon["rank"], weapon["rarity"]) == (6, 4)
                continue
            assert (weapon["weapon_type"], weapon["rarity"]) == (item["value"], item["rarity"])
            written = [rank for rank in range(1, 8) if f"ランク{rank}" in item["name"]]
            assert weapon["rank"] in (written or (5, 6))


@pytest.mark.parametrize("chance, ranks", [(0, {5}), (1000, {6})])
def test_the_rank_six_chance_decides_unmarked_bags(game, chance, ranks):
    game.rules["nether_bag_rank_6_per_mille"] = chance
    item = bag(game, text="ナゾの袋(片手剣)", rarity=3)
    opened = open_bags(game, [reward(item, 40)])
    assert {game.catalog.get("m_weapons", row["content_id"])["rank"] for row in opened} == ranks


def test_a_bag_without_a_rank_six_weapon_falls_back_to_rank_five(game):
    game.rules["nether_bag_rank_6_per_mille"] = 1000
    item = bag(game, text="ナゾの袋(", rarity=4, value=1080)
    assert set(weapon_pools(game, item, set())[0]) == {5}
    assert game.catalog.get("m_weapons", open_bags(game, [reward(item)])[0]["content_id"])["rank"] == 5


def test_returning_opens_carried_and_stored_bags(game):
    view = depart(game)
    carried, stored = bag(game, text="ナゾの袋(片手剣)", rarity=3), bag(game, text="ナゾの袋ランク4(", rarity=2)
    add_item(view, carried["id"], 2)
    add_item(view, 200003, 4)
    put(game.state, "t_items", {"m_item_id": stored["id"]}, {"amount": 1})
    ensure(view)["status"] = 8
    before = {row["id"] for row in rows(game.state, "t_weapons")}
    result = execute(game, "nether/result", {**SECOND, "use_item_flag": 0})
    created = {row["id"]: row["m_weapon_id"] for row in rows(game.state, "t_weapons") if row["id"] not in before}
    shown = [row for row in result["result_rewards"] if row["content_type"] == 70]
    assert {row["additional_info"]["t_weapon_id"]: row["content_id"] for row in shown} == created and len(created) == 3
    items = [row for row in result["result_rewards"] if row["content_type"] == 30]
    assert [row["additional_info"] for row in items] == [{"t_weapon_id": 200003}]
    for item in (carried, stored):
        kept = find(game.state, "t_items", m_item_id=item["id"])
        assert kept is None or kept["amount"] == 0
    assert execute(game, "nether/result", {**SECOND, "use_item_flag": 0})["result_rewards"] == result["result_rewards"]


def test_mileage_boxes_arrive_as_weapons(game):
    view = select_nether(game, 2)
    state(view)["mileage_point"] = 20000
    response = execute(game, "nether/convert-mileage", {"m_nether_id": 2, "current_mileage": 0})
    weapons = [row for row in response["granted_contents"] if row["content_type"] == 70]
    assert len(weapons) == 1 and game.catalog.get("m_weapons", weapons[0]["content_id"])["rank"] == 6
    assert find(game.state, "t_items", m_item_id=190049) is None
