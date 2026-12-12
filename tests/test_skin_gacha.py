from datetime import timedelta

import pytest

from dotabyss_ps.gameplay import Gameplay
from dotabyss_ps.gameplay_catalog import GameplayCatalog, GameplayError, parse_timestamp
from dotabyss_ps.gameplay_delivery import deliver
from dotabyss_ps.gameplay_gacha import gacha_state, settle_exec_rights
from dotabyss_ps.gameplay_records import find
from dotabyss_ps.gameplay_rules import load_rules
from dotabyss_ps.gameplay_shop import listing
from dotabyss_ps.gameplay_skin_gacha import execute, held_tickets, rates, status, ticket_lineups, ticket_shop
from dotabyss_ps.newgame import build_initial_state
from client_protocol import field_names
from test_gameplay import gameplay_master


@pytest.fixture
def skin_game(gameplay_master):
    schema, tables = gameplay_master
    catalog = GameplayCatalog(tables, schema)
    definition = catalog.rows("m_skin_gachas")[0]
    now = parse_timestamp(definition["begin_at"]) + timedelta(days=1)
    state = build_initial_state(tables, schema, 7, "Skin gacha", "2026-10-31 00:00:00", start_tutorial=False)
    game = Gameplay(state, {}, catalog, 7, now, load_rules())
    game.prepare()
    return game, definition


def tickets(game, definition, amount):
    deliver(game, [{"content_type": definition["ticket_content_type"], "content_id": definition["ticket_content_id"], "amount": amount}])


def masters(game, definition):
    contents = [row for row in game.catalog.rows("m_skin_gacha_contents") if row["m_skin_gacha_id"] == definition["id"]]
    costs = {row["draw_no"]: row["ticket_amount"] for row in game.catalog.rows("m_skin_gacha_costs") if row["m_skin_gacha_id"] == definition["id"]}
    return contents, costs


def test_status_starts_empty_and_matches_the_client_contract(skin_game):
    game, definition = skin_game
    contents, costs = masters(game, definition)
    result = status(game, {"m_skin_gacha_id": definition["id"]})
    assert set(result) == field_names("Project.Api.SkinGachaStatusResponseEntity")
    assert set(result["state"]) == field_names("Project.Api.SkinGachaStateEntity")
    assert result["state"] == {"total_draw_count": 0, "next_draw_no": 1, "next_ticket_amount": costs[1], "is_completed": 0}
    assert result["t_skin_gacha_contents"] == [{"m_skin_gacha_content_id": row["id"], "drawn_count": 0} for row in contents]
    assert all(set(row) == field_names("Project.Api.SkinGachaContentEntity") for row in result["t_skin_gacha_contents"])


def test_every_slot_is_drawn_once_at_the_listed_price_and_only_after_it_unlocks(skin_game):
    game, definition = skin_game
    contents, costs = masters(game, definition)
    by_id = {row["id"]: row for row in contents}
    tickets(game, definition, sum(costs.values()))
    seen = []
    for draw_no in sorted(costs):
        before = held_tickets(game, definition)
        result = execute(game, {"m_skin_gacha_id": definition["id"]})
        assert set(result) == field_names("Project.Api.SkinGachaExecResponseEntity")
        assert set(result["received_content"]) == field_names("Project.Api.SkinGachaReceivedContentEntity")
        prize = by_id[result["m_skin_gacha_content_id"]]
        assert prize["unlock_draw_no"] <= draw_no and result["grade"] == prize["grade"]
        assert result["consumed_ticket_amount"] == costs[draw_no] == before - held_tickets(game, definition)
        assert result["state"]["total_draw_count"] == draw_no
        seen.append(prize["id"])
    assert sorted(seen) == sorted(row["id"] for row in contents for _ in range(row["slot_count"]))
    assert result["state"] == {"total_draw_count": len(costs), "next_draw_no": None, "next_ticket_amount": None, "is_completed": 1}
    assert held_tickets(game, definition) == 0
    for row in contents:
        if row["content_type"] == 140:
            assert find(game.state, "t_character_skins", m_character_skin_id=row["content_id"]) is not None
    with pytest.raises(GameplayError):
        execute(game, {"m_skin_gacha_id": definition["id"]})


def test_a_draw_without_enough_tickets_changes_nothing(skin_game):
    game, definition = skin_game
    with pytest.raises(GameplayError):
        execute(game, {"m_skin_gacha_id": definition["id"]})
    assert status(game, {"m_skin_gacha_id": definition["id"]})["state"]["total_draw_count"] == 0


def test_rates_cover_only_unlocked_prizes_that_remain(skin_game):
    game, definition = skin_game
    contents, costs = masters(game, definition)
    result = rates(game, {"m_skin_gacha_id": definition["id"]})["rates"]
    assert all(set(row) == field_names("Project.Api.SkinGachaRateEntity") for row in result)
    assert sum(row["base_rate"] for row in result) == pytest.approx(100)
    assert sum(row["current_rate"] for row in result) == pytest.approx(100)
    locked = {row["id"] for row in contents if row["unlock_draw_no"] > 1}
    assert locked and all(row["current_rate"] == 0 for row in result if row["m_skin_gacha_content_id"] in locked)
    tickets(game, definition, costs[1])
    drawn = execute(game, {"m_skin_gacha_id": definition["id"]})["m_skin_gacha_content_id"]
    after = {row["m_skin_gacha_content_id"]: row["current_rate"] for row in rates(game, {"m_skin_gacha_id": definition["id"]})["rates"]}
    assert after[drawn] == 0 and sum(after.values()) == pytest.approx(100)


def test_ticket_shop_reports_the_shortage_for_the_remaining_draws(skin_game):
    game, definition = skin_game
    _, costs = masters(game, definition)
    tickets(game, definition, costs[1] + 1)
    execute(game, {"m_skin_gacha_id": definition["id"]})
    result = ticket_shop(game, {"m_skin_gacha_id": definition["id"]})
    assert set(result) == field_names("Project.Api.SkinGachaTicketShopLineupResponseEntity")
    required = sum(costs.values()) - costs[1]
    assert (result["owned_ticket_amount"], result["remaining_required_amount"], result["shortage_amount"]) == (1, required, required - 1)
    bound = [row["m_payment_lineup_id"] for row in game.catalog.rows("m_skin_gacha_ticket_lineups") if row["m_skin_gacha_id"] == definition["id"]]
    assert [row["m_payment_lineup_id"] for row in result["lineups"]] == bound
    assert all(set(row) == field_names("Project.Api.SkinGachaTicketShopLineupEntity") and row["payment_count"] == 0 for row in result["lineups"])


def test_ticket_products_are_sold_in_the_ticket_shop_only(skin_game, monkeypatch):
    game, definition = skin_game
    bound = {row["m_payment_lineup_id"] for row in game.catalog.rows("m_skin_gacha_ticket_lineups")}
    listed = {row["m_payment_lineup_id"] for row in listing(game, {})["categories"]["commons"]}
    assert bound and listed and not bound & listed
    assert {row["m_payment_lineup_id"] for row in ticket_shop(game, {"m_skin_gacha_id": definition["id"]})["lineups"]} <= bound
    banners = {row["id"]: row["asset_id"] for row in game.catalog.rows("m_payment_categories")}
    categories = {row["id"]: row["m_payment_category_id"] for row in game.catalog.rows("m_payment_lineups")}
    assert all(banners[categories[identifier]] for identifier in listed)
    monkeypatch.delitem(game.catalog.tables, "m_skin_gacha_ticket_lineups")
    assert ticket_lineups(game) == set()
    assert bound <= {row["m_payment_lineup_id"] for row in listing(game, {})["categories"]["commons"]}


def test_the_inventory_is_part_of_the_gacha_state_every_home_visit_checks(skin_game):
    game, definition = skin_game
    status(game, {"m_skin_gacha_id": definition["id"]})
    assert {"periods", "wishes", "pity", "skin"} <= set(gacha_state(game))
    settle_exec_rights(game)
    tickets(game, definition, masters(game, definition)[1][1])
    drawn = execute(game, {"m_skin_gacha_id": definition["id"]})["m_skin_gacha_content_id"]
    assert gacha_state(game)["skin"] == {str(definition["id"]): {str(drawn): 1}}
    settle_exec_rights(game)


def test_closed_gacha_is_rejected(skin_game):
    game, definition = skin_game
    game.now = parse_timestamp(definition["end_at"]) + timedelta(seconds=1)
    with pytest.raises(GameplayError):
        status(game, {"m_skin_gacha_id": definition["id"]})
