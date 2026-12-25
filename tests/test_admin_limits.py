import json

import pytest

from dotabyss_ps.admin_actions import action_specs, apply_action
from dotabyss_ps.admin_limits import RANGES, Limits, available_ranges
from dotabyss_ps.gameplay_catalog import GameplayError
from dotabyss_ps.gameplay_records import find, put, rows
from test_admin_actions import game
from test_admin_console import headers
from test_gameplay import gameplay_master, setup_gameplay


@pytest.fixture
def owned(game):
    apply_action(game, "character.unlock", {"ids": [1300033]})
    apply_action(game, "equipment.create", {"kind": 70, "master_id": game.catalog.rows("m_weapons")[0]["id"]})
    apply_action(game, "currency.paid_grant", {"amount": 100})
    return game


def context(game, action):
    character = find(game.state, "t_characters", m_character_id=1300033)
    ability = find(game.state, "t_character_abilities", t_character_id=character["id"])
    event = next(iter(game.catalog.rows("m_events")))["id"]
    group = lambda table, column: game.catalog.rows(table)[0][column]
    bond = next(iter(Limits(game).bond_levels(game.catalog.get("m_characters", 1300033)["party_position"])))
    skill = game.catalog.rows("m_building_skill_levels")[0]
    return {
        "character.edit": {"ids": [1300033]}, "character.ability": {"ability_id": ability["id"]},
        "character.parameter": {"character_id": character["id"], "kind": "bond", "parameter_type": bond},
        "character.synchro": {"grade": 1}, "equipment.edit": {"kind": 70, "equipment_id": rows(game.state, "t_weapons")[0]["id"]},
        "equipment.create": {"kind": 70, "master_id": group("m_weapons", "id")},
        "research.edit": {"building_id": skill["m_building_id"], "skill_type": skill["skill_type"]},
        "currency.balance": {"kind": 50}, "inventory.balance": {"kind": 30, "master_id": group("m_items", "id")},
        "inventory.grant": {"kind": 111}, "mail.create": {"kind": 40, "master_id": 1300033, "title": "x"},
        "currency.paid_edit": {"lot_id": rows(game.state, "t_payment_dmm_currencies")[0]["id"], "remaining": 1},
        "supply.set": {"type": 5}, "subscription.set": {"master_id": group("m_payment_subscriptions", "id")},
        "pass.set": {"master_id": group("m_mission_passes", "id")}, "gacha.set": {"master_id": group("m_gachas", "id")},
        "shop.login_extend": {"master_id": next(row["id"] for row in game.catalog.rows("m_login_bonuses") if row["bonus_type"] == 92)},
        "gacha.mileage": {"group": group("m_gacha_mileage_rewards", "m_gacha_mileage_group_no")},
        "disaster.unit": {"unit_id": group("m_defensive_unit_levels", "m_defensive_unit_id")},
        "event.effect": {"event_id": event, "group": group("m_event_stage_effects", "group_no")},
        "event.complete": {"event_id": event}, "event.miner_complete": {"event_id": event},
        "mission.statistic": {"situation": group("m_missions", "situation_type")},
        "event.statistic": {"event_id": event, "situation": group("m_missions", "situation_type")},
    }.get(action, {})


@pytest.mark.parametrize("action", sorted(RANGES))
def test_every_bounded_field_rejects_values_outside_the_official_range(owned, action):
    if action == "event.supply":
        event = owned.catalog.rows("m_events")[0]["id"]
        put(owned.state, "t_event_timed_parameters", {"m_event_id": event, "type": 1}, {"amount": 0, "capacity": 3, "recovery": 3,
            "duration_type": 2, "recovery_duration": 1, "last_recovery_at": owned.now.isoformat()})
        args = {"event_id": event}
    elif action == "inventory.limited_edit":
        item = next(row for row in owned.catalog.rows("m_limited_items") if not row["expire_at"])
        apply_action(owned, "inventory.grant", {"kind": 33, "master_id": item["id"], "amount": 1})
        args = {"lot_id": rows(owned.state, "t_limited_items")[0]["id"]}
    else:
        args = context(owned, action)
    found = available_ranges(owned, action, args)
    assert found, "the range is known once its subject is chosen"
    definition = next(row for row in action_specs(owned.catalog) if row["id"] == action)
    names = {field["name"]: field for field in definition["fields"]}
    assert set(found) <= set(names)
    for name, bounds in found.items():
        assert bounds["max"] < 2 ** 31 - 1
        filler = {field: max(limits["min"], 0) for field, limits in found.items() if names[field]["required"]}
        before = json.dumps(owned.state, sort_keys=True)
        with pytest.raises(GameplayError) as failure:
            apply_action(owned, action, {**args, **filler, name: bounds["max"] + 1})
        assert names[name]["label"] in str(failure.value)
        owned.state = json.loads(before)


def test_additions_are_measured_against_what_is_already_held(owned):
    status = rows(owned.state, "t_statuses")[0]
    top = Limits(owned).stack
    apply_action(owned, "currency.balance", {"kind": 50, "amount": top - 5})
    apply_action(owned, "currency.balance", {"kind": 50, "amount": 5, "mode": "add"})
    assert status["gold"] == top
    for action, args in (("currency.balance", {"kind": 50, "amount": 1, "mode": "add"}), ("inventory.grant", {"kind": 50, "amount": 1})):
        with pytest.raises(GameplayError, match="官方"):
            apply_action(owned, action, args)
    assert status["gold"] == top


def test_limits_follow_the_unmodified_master(owned):
    from copy import deepcopy

    official = deepcopy(owned.catalog)
    for row in owned.catalog.rows("m_vip_ranks"):
        row["total_point"] *= 100
    top = max(row["total_point"] for row in official.rows("m_vip_ranks"))
    with pytest.raises(GameplayError, match="官方范围"):
        apply_action(owned, "shop.vip", {"points": top + 1}, official)
    apply_action(owned, "shop.vip", {"points": top}, official)


def test_maximizing_raises_every_owned_character_to_its_official_caps(owned):
    apply_action(owned, "character.maximize", {})
    limits = Limits(owned)
    assert len(rows(owned.state, "t_characters")) > 1
    for character in rows(owned.state, "t_characters"):
        master = owned.catalog.get("m_characters", character["m_character_id"])
        assert character["level"] == limits.level_cap()
        assert character["limit_break_count"] == limits.peak("m_character_limit_break_defines", "max_limit_break_count", rarity=master["rarity"])
        assert character["intimacy_point"] == limits.peak("m_character_intimacy_levels", "total_point")
        assert limits.bond_points(character) == limits.core_points(character) == 0
        abilities = [row for row in rows(owned.state, "t_character_abilities") if row["t_character_id"] == character["id"]]
        assert abilities and all(row["level"] == row["possible_max_level"] for row in abilities)
    settled = json.dumps(owned.state["records"]["t_characters"], sort_keys=True)
    apply_action(owned, "character.maximize", {})
    assert json.dumps(owned.state["records"]["t_characters"], sort_keys=True) == settled
