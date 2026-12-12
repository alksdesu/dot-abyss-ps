import copy

from dotabyss_ps.gameplay_battle_notifications import NOTIFICATION_FIELDS, battle_notifications
from dotabyss_ps.gameplay_encounter_campaign import BONUS_ENCOUNTER
from dotabyss_ps.newgame import RECORD_NAMES
from test_economy_features import update
from test_gameplay import call, gameplay_master, setup_gameplay
from test_main_repeat import prepare_repeat, progress, state


def player_experience(context):
    return state(context)["records"]["t_statuses"]["up"][0]["player_exp"]


def skip_request(context, identifier):
    repeat = prepare_repeat(context)
    body = {"m_chapter_area_id": repeat["m_chapter_area_id"], "skip_count": 3}
    return body, {**context.headers, "x-request-id": identifier}


def test_player_experience_is_reported_with_both_totals_only_when_it_grows():
    before = {name: {"up": [], "down": []} for name in RECORD_NAMES}
    before["t_statuses"]["up"] = [{"player_exp": 40}]
    after = copy.deepcopy(before)
    assert battle_notifications(before, after) is None
    after["t_statuses"]["up"][0]["player_exp"] = 65
    assert battle_notifications(before, after) == {"player_exp_up": [{"before_player_exp": 40, "after_player_exp": 65}]}
    assert battle_notifications(after, before) is None
    before["t_statuses"]["up"] = []
    assert battle_notifications(before, after) is None


def test_a_bonus_encounter_is_announced_when_it_appears():
    before = {name: {"up": [], "down": []} for name in RECORD_NAMES}
    before["t_idle_exploration_encounters"]["up"] = [{"id": 1, "encount_type": BONUS_ENCOUNTER, "m_encounter_quest_id": 201}]
    after = copy.deepcopy(before)
    after["t_idle_exploration_encounters"]["up"] += [{"id": 2, "encount_type": 10, "m_encounter_quest_id": 102},
                                                     {"id": 3, "encount_type": BONUS_ENCOUNTER, "m_encounter_quest_id": 202}]
    assert battle_notifications(before, after) == {"bonus_encounter_quest_appear": [{"m_encounter_quest_id": 202}]}
    assert battle_notifications(after, after) is None


def test_skipped_battles_report_the_experience_they_granted_and_no_empty_kind(setup_gameplay):
    context = setup_gameplay
    body, headers = skip_request(context, "experience-notification")
    before = player_experience(context)
    result = call(context, "api/main-story/repeat/skip-battle", body, headers=headers)
    after = player_experience(context)
    assert after > before
    assert result["notifies"]["player_exp_up"] == [{"before_player_exp": before, "after_player_exp": after}]
    assert all(result["notifies"].values())


def test_replayed_receipt_leaves_out_the_kinds_it_stored_empty(setup_gameplay):
    context = setup_gameplay
    body, headers = skip_request(context, "stored-empty-kinds")
    result = call(context, "api/main-story/repeat/skip-battle", body, headers=headers)

    def store_every_kind(_, saved):
        response = saved["operation_receipts"]["stored-empty-kinds"]["response"]
        response["notifies"] = {field: response["notifies"].get(field, []) for field in NOTIFICATION_FIELDS}

    update(context, store_every_kind)
    stored = progress(context)["operation_receipts"]["stored-empty-kinds"]["response"]["notifies"]
    assert set(stored) == set(NOTIFICATION_FIELDS) and not all(stored.values())
    assert call(context, "api/main-story/repeat/skip-battle", body, headers=headers)["notifies"] == result["notifies"]
