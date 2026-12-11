import json
from datetime import datetime, time, timedelta

import pytest

from dotabyss_ps.gameplay import Gameplay
from dotabyss_ps.gameplay_catalog import GameplayCatalog, GameplayError, JST, parse_timestamp
from dotabyss_ps.gameplay_gacha import EXEC_RIGHT, execute, settle_exec_rights
from dotabyss_ps.gameplay_mileage import add_gacha_mileage, receive_gacha_mileage, settle_expired_gacha_mileages
from dotabyss_ps.gameplay_mission_calendar import reset_day
from dotabyss_ps.gameplay_records import find, rows
from dotabyss_ps.newgame import validate_saved_state
from test_gameplay import call, gameplay_master, setup_gameplay, snapshot


def game_at(context, now=None):
    call(context, "api/user")
    state, progress = map(json.loads, snapshot(context))
    game = Gameplay(state, progress, GameplayCatalog(context.tables, context.schema), context.identity["user_id"], now)
    game.prepare()
    return game


@pytest.fixture
def mileage(setup_gameplay):
    game = game_at(setup_gameplay)
    periods = game.catalog.rows("m_gacha_mileages")
    if not periods:
        pytest.skip("The active master has no gacha mileage period")
    period = periods[0]
    group = period["m_gacha_mileage_group_no"]
    rewards = sorted((row for row in game.catalog.rows("m_gacha_mileage_rewards") if row["m_gacha_mileage_group_no"] == group),
                     key=lambda row: row["mileage"])
    assert len(rewards) >= 4 and len({row["mileage"] for row in rewards}) == len(rewards)
    game.now = parse_timestamp(period["begin_at"]) + timedelta(days=1)
    return game, group, rewards, parse_timestamp(period["end_at"]) + timedelta(days=1)


def owned(game, content):
    if content["content_type"] == 33:
        return sum(row["amount"] for row in rows(game.state, "t_limited_items") if row["m_limited_item_id"] == content["content_id"])
    row = find(game.state, "t_items", m_item_id=content["content_id"])
    return row["amount"] if row else 0


def claim(game, group, *identifiers):
    return receive_gacha_mileage(game, {"m_gacha_mileage_group_no": group, "m_gacha_mileage_reward_ids": list(identifiers)})


def delivered_after(game, reward):
    expiry = game.catalog.get("m_limited_items", reward["content_id"])["expire_at"] if reward["content_type"] == 33 else ""
    if not expiry or parse_timestamp(expiry) > game.now:
        return [(reward["content_type"], reward["content_id"], reward["amount"])]
    convert = game.catalog.get("m_limited_items", reward["content_id"])["m_limited_item_convert_content_group_id"]
    return [(row["content_type"], row["content_id"], row["amount"] * reward["amount"])
            for row in game.catalog.rows("m_limited_item_convert_contents") if row["group_id"] == convert]


def test_draws_add_points_and_rewards_are_claimed_by_hand(mileage):
    game, group, (first, second, *_), _ = mileage
    assert first["content_type"] in (30, 33)
    before = owned(game, first)
    add_gacha_mileage(game, group, first["mileage"])
    record = find(game.state, "t_gacha_mileages", m_gacha_mileage_group_no=group)
    assert record == {"id": record["id"], "m_gacha_mileage_group_no": group, "mileage": first["mileage"], "is_expired_received": 0}
    assert rows(game.state, "t_gacha_mileage_rewards") == [] and owned(game, first) == before
    assert claim(game, group, first["id"]) == {"m_gacha_mileage_group_no": group, "m_gacha_mileage_reward_ids": [first["id"]]}
    assert owned(game, first) == before + first["amount"]
    assert [row["m_gacha_mileage_reward_id"] for row in rows(game.state, "t_gacha_mileage_rewards")] == [first["id"]]
    for identifier in (first["id"], second["id"]):
        with pytest.raises(GameplayError, match="not available"):
            claim(game, group, identifier)
    unknown_reward = max(row["id"] for row in game.catalog.rows("m_gacha_mileage_rewards")) + 1
    unknown_group = max(row["m_gacha_mileage_group_no"] for row in game.catalog.rows("m_gacha_mileages")) + 1
    for body in ({"m_gacha_mileage_group_no": group, "m_gacha_mileage_reward_ids": []},
                 {"m_gacha_mileage_group_no": group, "m_gacha_mileage_reward_ids": [unknown_reward]},
                 {"m_gacha_mileage_group_no": unknown_group, "m_gacha_mileage_reward_ids": [first["id"]]}):
        with pytest.raises(GameplayError) as error:
            receive_gacha_mileage(game, body)
        assert error.value.status == 400
    assert owned(game, first) == before + first["amount"]
    validate_saved_state(game.state)


def test_points_and_claims_stop_when_the_period_ends(mileage):
    game, group, (first, *_), after = mileage
    add_gacha_mileage(game, group, first["mileage"])
    game.now = after
    add_gacha_mileage(game, group, first["mileage"])
    assert find(game.state, "t_gacha_mileages", m_gacha_mileage_group_no=group)["mileage"] == first["mileage"]
    with pytest.raises(GameplayError, match="closed"):
        claim(game, group, first["id"])


def test_unclaimed_rewards_are_delivered_once_after_the_period(mileage):
    game, group, (first, second, third, *_), after = mileage
    add_gacha_mileage(game, group, third["mileage"])
    claim(game, group, first["id"])
    assert settle_expired_gacha_mileages(game) == []
    game.now = after
    expected = {}
    for reward in (second, third):
        for kind, identifier, amount in delivered_after(game, reward):
            expected[kind, identifier] = expected.get((kind, identifier), 0) + amount
    delivered = settle_expired_gacha_mileages(game)
    assert {(row["content_type"], row["content_id"]): row["amount"] for row in delivered} == expected and len(delivered) == len(expected)
    assert {row["m_gacha_mileage_reward_id"] for row in rows(game.state, "t_gacha_mileage_rewards")} == {first["id"], second["id"], third["id"]}
    assert find(game.state, "t_gacha_mileages", m_gacha_mileage_group_no=group)["is_expired_received"] == 1
    assert settle_expired_gacha_mileages(game) == []
    validate_saved_state(game.state)


def test_gacha_listing_and_claim_route_follow_the_client_contract(setup_gameplay, mileage):
    _, group, (first, *_), _ = mileage
    context = setup_gameplay
    assert call(context, "api/gacha")["expired_mileage_reward_list"] == []
    call(context, "api/gacha/mileage/receive", {"m_gacha_mileage_group_no": group, "m_gacha_mileage_reward_ids": [first["id"]]}, expected=409)
    call(context, "api/gacha/mileage/receive", {"m_gacha_mileage_group_no": group}, expected=400)


@pytest.fixture
def free_draw(setup_gameplay):
    game = game_at(setup_gameplay)
    definition = next((row for row in game.catalog.rows("m_gachas") if row["type"] == EXEC_RIGHT), None)
    if definition is None:
        pytest.skip("The active master has no gacha paid with execution rights")
    group = game.catalog.get("m_gacha_groups", definition["m_gacha_group_id"])
    begin, end = parse_timestamp(group["begin_at"]), parse_timestamp(group["end_at"])
    first_day = reset_day(begin)

    def moment(day, hour, minute=0):
        return datetime.combine(first_day + timedelta(days=day), time(hour, minute), JST)

    assert moment(3, 5) < end
    return game, definition, begin, moment


def remaining(game, definition):
    record = find(game.state, "t_gacha_exec_rights", m_gacha_id=definition["id"])
    return record["remain_count"] if record else None


def test_execution_rights_accrue_daily_and_pay_for_free_draws(free_draw):
    game, definition, _, moment = free_draw
    game.now = moment(2, 6)
    settle_exec_rights(game)
    assert remaining(game, definition) == 3
    settle_exec_rights(game)
    assert remaining(game, definition) == 3
    body = {"m_gacha_id": definition["id"], "exec_count": 1, "use_gacha_ticket": 0}
    with pytest.raises(GameplayError, match="tickets"):
        execute(game, {**body, "use_gacha_ticket": 1})
    result = execute(game, body)
    assert len(result["received_content_list"]) == definition["lottery_num"] and result["mileage_list"] is None
    assert remaining(game, definition) == 2
    game.now = moment(3, 4, 59)
    settle_exec_rights(game)
    assert remaining(game, definition) == 2
    game.now = moment(3, 5)
    settle_exec_rights(game)
    assert remaining(game, definition) == 3
    with pytest.raises(GameplayError, match="execution right"):
        execute(game, {**body, "exec_count": 4})
    assert remaining(game, definition) == 3
    validate_saved_state(game.state)


def test_execution_rights_wait_for_the_gacha_period(free_draw):
    game, definition, begin, _ = free_draw
    game.now = begin - timedelta(minutes=1)
    settle_exec_rights(game)
    assert remaining(game, definition) is None
    with pytest.raises(GameplayError):
        execute(game, {"m_gacha_id": definition["id"], "exec_count": 1, "use_gacha_ticket": 0})
    game.now = begin
    settle_exec_rights(game)
    assert remaining(game, definition) == 1
