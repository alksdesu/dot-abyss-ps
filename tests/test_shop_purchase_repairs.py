import copy
import json
from datetime import datetime, timedelta

import pytest

from dotabyss_ps.gameplay import Gameplay
from dotabyss_ps.gameplay_catalog import GameplayCatalog, GameplayError, JST, available, identifiers, parse_timestamp
from dotabyss_ps.gameplay_login import collect_bonuses, subscription_rewards
from dotabyss_ps.gameplay_records import find, rows
from dotabyss_ps.gameplay_rules import load_rules
from dotabyss_ps.gameplay_shop import count_entry, ensure_vip_weekly_counters, listing, purchase, shop_data, validate_purchase
from dotabyss_ps.newgame import build_initial_state, validate_saved_state
from test_gameplay import NOW, call, gameplay_master, setup_gameplay, snapshot
from test_permanent_features import records, seed


def local_game(context, now=NOW):
    state, progress = map(json.loads, snapshot(context))
    return Gameplay(state, progress, GameplayCatalog(context.tables, context.schema), context.identity["user_id"], now)


def test_vip_counters_initialize_claim_once_and_recover_at_monday_five(setup_gameplay, monkeypatch):
    c = setup_gameplay
    seed(c, free_virtual_money=1000)
    first = records(c)["t_timed_parameters"]["up"]
    assert {r["type"]: r["amount"] for r in first if r["type"] in (12, 13)} == {12: 1, 13: 1}
    for kind in (1, 2):
        response = call(c, "api/vip/weekly-reward/exchange", {"m_vip_exchange_type": kind})
        assert response["acquire_contents"]
        assert next(r for r in response["records"]["t_timed_parameters"]["up"] if r["type"] == kind + 11)["amount"] == 0
        before = snapshot(c)
        assert call(c, "api/vip/weekly-reward/exchange", {"m_vip_exchange_type": kind})["acquire_contents"] == []
        assert snapshot(c) == before
    monkeypatch.setattr("test_gameplay.NOW", datetime(2026, 11, 2, 4, 59, 59, tzinfo=JST))
    assert call(c, "api/vip/weekly-reward/exchange", {"m_vip_exchange_type": 1})["acquire_contents"] == []
    monkeypatch.setattr("test_gameplay.NOW", datetime(2026, 11, 2, 5, tzinfo=JST))
    recovered = records(c)["t_timed_parameters"]["up"]
    assert all(r["amount"] == 1 and r["last_recovery_at"] == "2026-11-02T05:00:00+09:00" for r in recovered if r["type"] in (12, 13))
    assert call(c, "api/vip/weekly-reward/exchange", {"m_vip_exchange_type": 1})["acquire_contents"]


def test_vip_legacy_claims_and_captured_spent_counters_cannot_duplicate_rewards(setup_gameplay):
    c = setup_gameplay
    call(c, "api/user")
    game = local_game(c, datetime(2026, 11, 2, 4, tzinfo=JST))
    shop_data(game)["vip_claims"]["2026-W45:1"] = True
    counters = ensure_vip_weekly_counters(game)
    assert counters[1]["amount"] == 0 and counters[2]["amount"] == 1
    game.now += timedelta(hours=1)
    assert ensure_vip_weekly_counters(game)[1]["amount"] == 0
    counters = ensure_vip_weekly_counters(game)
    counters[2]["amount"] = 0
    assert ensure_vip_weekly_counters(game)[2]["amount"] == 0
    assert "2026-W45:1" in shop_data(game)["vip_claims"]
    game.now += timedelta(days=7)
    assert all(row["amount"] == 1 for row in ensure_vip_weekly_counters(game).values())


@pytest.mark.parametrize("kind,boundary", [(2, datetime(2026, 11, 1, 5, tzinfo=JST)), (3, datetime(2026, 11, 2, 5, tzinfo=JST)), (4, datetime(2026, 11, 1, 5, tzinfo=JST))])
def test_shop_period_limits_reset_at_five_not_midnight(setup_gameplay, kind, boundary):
    c = setup_gameplay
    call(c, "api/user")
    game = local_game(c, boundary - timedelta(hours=6))
    payment = {"id": 1}
    count_entry(game, payment, kind)["count"] = 1
    game.now = boundary - timedelta(seconds=1)
    assert count_entry(game, payment, kind)["count"] == 1
    game.now = boundary
    assert count_entry(game, payment, kind)["count"] == 0


def test_vip_failed_cost_is_atomic(setup_gameplay):
    c = setup_gameplay
    seed(c, free_virtual_money=0)
    before = snapshot(c)
    call(c, "api/vip/weekly-reward/exchange", {"m_vip_exchange_type": 2}, expected=409)
    assert snapshot(c) == before
    assert next(r for r in records(c)["t_timed_parameters"]["up"] if r["type"] == 13)["amount"] == 1


def test_purchased_login_bonus_awards_first_day_immediately_then_once_per_reset(setup_gameplay):
    c = setup_gameplay
    result = call(c, "api/payment/grant/free", {"m_payment_id": 110045})
    assert {r["content_type"] for r in result["received_items"]} >= {10, 20, 30, 186}
    game = local_game(c)
    entry = game.progress["features"]["login"]["data"]["bonuses"]["10045"]
    assert entry["index"] == 1
    assert not any(collect_bonuses(game, selected={10045}).values())
    game.now = datetime(2026, 11, 1, 4, 59, 59, tzinfo=JST)
    assert not any(collect_bonuses(game, selected={10045}).values())
    game.now += timedelta(seconds=1)
    assert collect_bonuses(game, selected={10045})["special_condition"]
    assert entry["index"] == 2
    before = snapshot(c)
    call(c, "api/payment/grant/free", {"m_payment_id": 110045}, expected=409)
    assert snapshot(c) == before


def test_subscription_purchase_grants_today_once_and_preserves_entitlement(setup_gameplay):
    c = setup_gameplay
    result = call(c, "api/payment/grant/free", {"m_payment_id": 20001})
    assert any(r["content_type"] == 10 and r["amount"] == 120 for r in result["received_items"])
    game = local_game(c)
    before = copy.deepcopy(game.state)
    subscription_rewards(game)
    assert game.state == before
    with pytest.raises(GameplayError, match="already active"):
        purchase(game, 20001)
    game.now += timedelta(days=31)
    second = purchase(game, 20001)
    assert any(r["content_id"] == 80004 for r in second["received_items"])
    assert find(game.state, "t_payment_subscription_benefits", m_payment_subscription_id=20001)["continue_count"] == 2


@pytest.mark.parametrize("payment_type", [1, 2, 4])
def test_every_current_dmm_product_grants_its_master_pack_and_paid_currency(setup_gameplay, payment_type, monkeypatch):
    c = setup_gameplay
    call(c, "api/user")
    base = local_game(c)
    catalog = base.catalog
    monkeypatch.setattr("dotabyss_ps.gameplay_shop.lineup_allowed", lambda *_: True)
    if payment_type == 2:
        monkeypatch.setattr("dotabyss_ps.gameplay_recommendations.eligible", lambda *_: True)
        monkeypatch.setattr("dotabyss_ps.gameplay_recommendations.active", lambda game, definition, _: available(definition, game.now))
    tested = []
    for payment in catalog.rows("m_payments"):
        if payment["payment_type"] != payment_type or not payment["m_payment_dmm_product_id"]:
            continue
        table = {1: "m_payment_lineups", 2: "m_payment_recommends", 4: "m_payment_subscriptions"}[payment_type]
        definition = catalog.tables[table].get(payment["master_id"])
        if definition is None or not available(definition, base.now):
            continue
        game = Gameplay(copy.deepcopy(base.state), copy.deepcopy(base.progress), catalog, base.user_id, base.now)
        if payment_type == 1 and definition["available_type"] == 6:
            step = next(r["step"] for r in catalog.rows("m_payment_lineup_steps") if r["m_payment_id"] == payment["id"])
            shop_data(game)["steps"][str(definition["id"])] = step
        if payment_type == 2:
            shop_data(game)["released"][str(definition["id"])] = (game.now + timedelta(minutes=1)).isoformat()
        result = purchase(game, payment["id"])
        product = catalog.get("m_payment_dmm_products", payment["m_payment_dmm_product_id"])
        paid = sum(r["rest_amount"] for r in rows(game.state, "t_payment_dmm_currencies"))
        assert paid == product["currency_amount"], payment["id"]
        expected_pack = [{k: r[k] for k in ("content_type", "content_id", "amount")} for r in catalog.rows("m_payment_packs") if r["pack_id"] == product["m_payment_pack_pack_id"]]
        for reward in expected_pack:
            assert reward in result["received_items"], payment["id"]
            if reward["content_type"] in (140, 141):
                table, key = ("t_character_skins", "m_character_skin_id") if reward["content_type"] == 140 else ("t_weapon_skins", "m_weapon_skin_id")
                assert find(game.state, table, **{key: reward["content_id"]})
            elif reward["content_type"] == 180:
                assert game.progress["features"]["mission_pass"]["data"]
        validate_saved_state(game.state)
        tested.append(payment["id"])
    assert tested
    if payment_type == 1:
        assert {90006, 110045, 80001, 10261} <= set(tested)


def test_step_lineup_follows_its_mapping_and_never_repeats_completed_steps(setup_gameplay):
    c = setup_gameplay
    call(c, "api/user")
    game = local_game(c, datetime(2026, 9, 22, 14, tzinfo=JST))
    for identifier in range(120001, 120010):
        assert purchase(game, identifier)["received_items"]
        with pytest.raises(GameplayError, match="current step"):
            purchase(game, identifier)
    assert shop_data(game)["steps"]["120001"] == 10
    shop = listing(game, {})
    offered = next(row for row in shop["categories"]["commons"] if row["m_payment_lineup_id"] == 120001)
    assert (offered["payment_count"], offered["is_new"]) == (1, 0)
    assert next(row["step"] for row in shop["t_payment_lineup_steps"] if row["m_payment_lineup_id"] == 120001) == 9


def test_legacy_purchase_after_midnight_is_not_granted_again_at_new_reset(setup_gameplay):
    c = setup_gameplay
    call(c, "api/user")
    game = local_game(c, datetime(2026, 11, 2, 4, tzinfo=JST))
    shop_data(game)["counts"]["1"] = {"period": "2026-W45", "count": 1}
    assert count_entry(game, {"id": 1}, 3)["count"] == 1
    game.now += timedelta(hours=1)
    assert count_entry(game, {"id": 1}, 3)["count"] == 1
    game.now += timedelta(days=7)
    assert count_entry(game, {"id": 1}, 3)["count"] == 0


def test_premium_pass_access_is_sold_while_its_pass_runs(gameplay_master):
    schema, tables = gameplay_master
    catalog = GameplayCatalog(tables, schema)
    state = build_initial_state(tables, schema, 7, "Pass sale", "2026-10-31 00:00:00", start_tutorial=False)
    for season in catalog.rows("m_mission_passes"):
        payment = next(row for row in catalog.rows("m_payments")
                       if row["payment_type"] == 1 and row["master_id"] == season["premium_m_payment_lineup_id"])
        game = Gameplay(state, {}, catalog, 7, parse_timestamp(season["start_at"]) + timedelta(days=1), load_rules())
        game.prepare()
        assert validate_purchase(game, payment["id"])[0]["id"] == payment["id"]
        game.now = parse_timestamp(season["end_at"]) + timedelta(seconds=1)
        with pytest.raises(GameplayError):
            validate_purchase(game, payment["id"])


def step_lineups(catalog):
    lineups = {}
    for row in sorted(catalog.rows("m_payment_lineup_steps"), key=lambda row: row["step"]):
        lineups.setdefault(row["m_payment_lineup_id"], []).append(row)
    return lineups


def reported_steps(game):
    return {row["m_payment_lineup_id"]: row["step"] for row in listing(game, {})["t_payment_lineup_steps"]}


def test_step_lineup_reports_the_last_step_bought(setup_gameplay, monkeypatch):
    c = setup_gameplay
    call(c, "api/user")
    monkeypatch.setattr("dotabyss_ps.gameplay_shop.lineup_allowed", lambda *_: True)
    base = local_game(c)
    lineups = step_lineups(base.catalog)
    assert lineups
    for identifier, steps in lineups.items():
        opened = parse_timestamp(base.catalog.get("m_payment_lineups", identifier)["start_at"]) + timedelta(days=1)
        game = Gameplay(copy.deepcopy(base.state), copy.deepcopy(base.progress), base.catalog, base.user_id, opened)
        assert identifier not in reported_steps(game)
        for row in steps:
            purchase(game, row["m_payment_id"])
            assert reported_steps(game)[identifier] == row["step"]
            assert game.shop({})["t_payment_lineup_steps"] == listing(game, {})["t_payment_lineup_steps"]


def test_step_progress_is_reported_only_for_steps_already_bought(setup_gameplay):
    c = setup_gameplay
    call(c, "api/user")
    game = local_game(c)
    lineups = step_lineups(game.catalog)
    identifier, steps = next(iter(lineups.items()))
    shop_data(game)["steps"].update({str(identifier): steps[0]["step"], str(max(lineups) + 1): steps[-1]["step"]})
    assert reported_steps(game) == {}


def test_read_requests_take_an_id_queued_twice_as_one(setup_gameplay, monkeypatch):
    c = setup_gameplay
    monkeypatch.setattr("dotabyss_ps.gameplay_recommendations.eligible", lambda *_: True)
    offered = call(c, "api/payment/lineup")["categories"]
    lineup, subscription = offered["commons"][0]["m_payment_lineup_id"], offered["subscriptions"][0]["m_payment_subscription_id"]
    offer = offered["recommends"][0]["m_payment_recommend_id"]
    call(c, "api/payment/read/common", {"m_payment_lineup_ids": [lineup, lineup], "m_payment_subscription_ids": [subscription, subscription]})
    call(c, "api/payment/read/recommend", {"m_payment_recommend_ids": [offer, offer]})
    data = shop_data(local_game(c))
    assert (data["read_common"], data["read_subscriptions"], data["read_recommends"]) == ([lineup], [subscription], [offer])
    seen = call(c, "api/payment/lineup")["categories"]
    assert [row["is_new"] for row in (seen["commons"][0], seen["subscriptions"][0], seen["recommends"][0])] == [0, 0, 0]
    before = snapshot(c)
    unknown = max(row["id"] for row in local_game(c).catalog.rows("m_payment_lineups")) + 1
    call(c, "api/payment/read/common", {"m_payment_lineup_ids": [unknown, unknown], "m_payment_subscription_ids": []}, expected=400)
    assert snapshot(c) == before


def test_identifier_lists_refuse_a_repeated_id_unless_repeats_are_expected():
    assert identifiers([3, 1, 3, 2, 1], repeats=True) == [3, 1, 2]
    with pytest.raises(GameplayError, match="Duplicate identifiers"):
        identifiers([3, 1, 3])
    for value in ([1, "1"], [True], [0], "12", [1] * 1001):
        with pytest.raises(GameplayError):
            identifiers(value, repeats=True)
