from __future__ import annotations

from datetime import timedelta
from math import ceil

from .gameplay_catalog import GameplayError
from .gameplay_content import BALANCES, EQUIPMENT, equipment_vacancy
from .gameplay_records import find, rows

SINGLE_GRANTS = (45, 60, 131, 140, 141, 180, 185, 186, 190)
STACKS = {30: ("t_items", "m_item_id", "amount"), 54: ("t_event_currencies", "m_event_currency_id", "amount"),
          56: ("t_event_boss_tickets", "m_event_boss_ticket_id", "amount"), 170: ("t_gacha_tokens", "m_gacha_token_id", "token_num")}


class Limits:
    """从未经修改的主数据读取各项数值的上限。"""

    def __init__(self, game, official=None):
        self.game, self.official = game, official or game.catalog

    def peak(self, table, column, **match):
        values = [row[column] for row in self.official.rows(table) if all(row[key] == value for key, value in match.items())]
        if not values:
            raise GameplayError("主数据没有这项内容的上限", 400, 4007)
        return max(values)

    def owned(self, table, identifier):
        row = find(self.game.state, table, id=identifier)
        if row is None:
            raise GameplayError("当前存档没有这项内容")
        return row

    def character(self, identifier):
        row = find(self.game.state, "t_characters", m_character_id=identifier)
        if row is None:
            raise GameplayError("请先获得要修改的角色")
        return row

    @property
    def stack(self):
        # 主数据没有为货币规定上限，沿用道具中最大的持有上限
        return self.peak("m_items", "possession_limit")

    def level_cap(self):
        return min(self.game.rules["character_level_cap"], self.peak("m_character_levels", "level"))

    def bond_levels(self, position):
        kinds = {row["up_parameter_type"] for row in self.official.rows("m_character_bond_parameter_groups") if row["party_position"] == position}
        return {kind: self.peak("m_character_bond_parameter_levels", "level", up_parameter_type=kind) for kind in kinds}

    def resistance_levels(self, rarity):
        return {row["up_parameter_type"]: row["level_max"] for row in self.official.rows("m_character_condition_resistance_levels") if row["rarity"] == rarity}

    def spare_points(self, character, table, levels):
        spent = {row["up_parameter_type"]: row["level"] for row in rows(self.game.state, table) if row["t_character_id"] == character["id"]}
        return sum(max(0, level - spent.get(kind, 0)) for kind, level in levels.items())

    def bond_points(self, character):
        master = self.official.get("m_characters", character["m_character_id"])
        return self.spare_points(character, "t_character_bond_parameters", self.bond_levels(master["party_position"]))

    def core_points(self, character):
        master = self.official.get("m_characters", character["m_character_id"])
        return self.spare_points(character, "t_character_condition_resistances", self.resistance_levels(master["rarity"]))

    def paid_total(self):
        from .gameplay_wallet import timestamp

        return sum(row["rest_amount"] for row in rows(self.game.state, "t_payment_dmm_currencies") if timestamp(row["valid_at"]) > self.game.now)

    def timed(self, kind):
        from .gameplay_stamina import STAMINA_LIMIT, STAMINA_TYPE

        row = find(self.game.state, "t_timed_parameters", type=kind)
        if row is None:
            raise GameplayError("计时资源尚未初始化，请先开放对应玩法")
        return row["amount"], STAMINA_LIMIT if kind == STAMINA_TYPE else row["capacity"]

    def limited(self, identifier, *, excluding=None):
        from .gameplay_wallet import timestamp

        held = sum(row["amount"] for row in rows(self.game.state, "t_limited_items")
                   if row["m_limited_item_id"] == identifier and row["id"] != excluding and timestamp(row["expire_at"]) > self.game.now)
        return held, self.official.get("m_limited_items", identifier)["possession_limit"] or self.stack

    def limited_days(self, identifier):
        from .gameplay_wallet import timestamp

        definition = self.official.get("m_limited_items", identifier)
        if not definition["expire_at"]:
            return definition["expire_days"]
        return max(0, ceil((timestamp(definition["expire_at"]) - self.game.now) / timedelta(days=1)))

    def pass_points(self, identifier):
        return self.peak("m_mission_pass_levels", "require_total_pass_point", m_mission_pass_id=identifier)

    def held(self, kind, identifier):
        """返回某种内容的当前数量与上限。"""
        status = rows(self.game.state, "t_statuses")[0]
        if kind in BALANCES:
            return status[BALANCES[kind]], self.stack
        if kind in STACKS:
            table, column, amount = STACKS[kind]
            row = find(self.game.state, table, **{column: identifier})
            limit = self.official.get("m_items", identifier)["possession_limit"] if kind == 30 else 0
            return row[amount] if row else 0, limit or self.stack
        if kind == 20:
            return self.paid_total(), self.stack
        if kind == 33:
            return self.limited(identifier)
        if kind == 40:
            return 0, 1 + self.peak("m_character_limit_break_defines", "max_limit_break_count",
                                    rarity=self.official.get("m_characters", identifier)["rarity"])
        if kind == 41:
            character = self.character(identifier)
            return character["limit_break_core_point"], self.core_points(character)
        if kind in EQUIPMENT:
            vacancy = equipment_vacancy(self.game.state)
            return 0, vacancy
        if kind == 111:
            return status["player_exp"], self.peak("m_user_ranks", "total_exp")
        if kind == 120:
            return self.timed(identifier)
        if kind == 181:
            from .gameplay_pass_state import pass_state

            return pass_state(self.game.progress, identifier)["points"], self.pass_points(identifier)
        if kind in SINGLE_GRANTS:
            return 0, 1
        raise GameplayError("不支持的内容类别", 400, 4007)


def adjusted(current, limit, mode):
    return {"set": (0, limit), "add": (0, max(0, limit - current)), "subtract": (0, current)}[mode]


def character_edit(limits, args):
    masters = [limits.official.get("m_characters", identifier) for identifier in args.get("ids", [])]
    if args.get("all"):
        masters = limits.official.rows("m_characters")
    result = {"level": (1, limits.level_cap()), "intimacy_point": (0, limits.peak("m_character_intimacy_levels", "total_point")),
              "love_point": (0, limits.stack)}
    if masters:
        characters = [limits.character(master["id"]) for master in masters]
        result.update(limit_break_count=(0, min(limits.peak("m_character_limit_break_defines", "max_limit_break_count", rarity=master["rarity"]) for master in masters)),
                      bond_point=(0, min(map(limits.bond_points, characters))), limit_break_core_point=(0, min(map(limits.core_points, characters))))
    return result


def character_ability(limits, args):
    maximum = limits.owned("t_character_abilities", args["ability_id"])["possible_max_level"]
    return {"level": (min(1, maximum), maximum)}


def character_parameter(limits, args):
    character = limits.owned("t_characters", args["character_id"])
    master = limits.official.get("m_characters", character["m_character_id"])
    levels = limits.bond_levels(master["party_position"]) if args["kind"] == "bond" else limits.resistance_levels(master["rarity"])
    if args["parameter_type"] not in levels:
        raise GameplayError("角色不支持该属性加成")
    return {"level": (0, levels[args["parameter_type"]])}


def character_synchro(limits, args):
    definition = next((row for row in limits.official.rows("m_level_synchros") if row["grade"] == args["grade"]), None)
    if definition is None:
        raise GameplayError("同步等级不存在")
    return {"level": (definition["level_min"], definition["level_max"])}


def equipment_edit(limits, args):
    singular, plural = EQUIPMENT[args["kind"]]
    gear = limits.owned("t_" + plural, args["equipment_id"])
    master = limits.official.get("m_" + plural, gear[f"m_{singular}_id"])
    return {"parameter": (master["min_parameter"], master["max_parameter"], master["lottery_interval"])}


def research_edit(limits, args):
    building = args["building_id"]
    result = {"level": (1, limits.peak("m_building_levels", "level", m_building_id=building))}
    if "skill_type" in args:
        result["skill_level"] = (0, limits.peak("m_building_skill_levels", "skill_level", m_building_id=building, skill_type=args["skill_type"]))
    return result


def paid_grant(limits, args):
    return {"amount": (1, limits.stack - limits.paid_total()), "days": (1, limits.game.rules["paid_currency_valid_days"])}


def paid_edit(limits, args):
    row = limits.owned("t_payment_dmm_currencies", args["lot_id"])
    return {"remaining": (0, row["acquire_amount"]), "days": (1, limits.game.rules["paid_currency_valid_days"])}


def limited_edit(limits, args):
    row = limits.owned("t_limited_items", args["lot_id"])
    held, limit = limits.limited(row["m_limited_item_id"], excluding=row["id"])
    return {"amount": (0, max(0, limit - held)), "days": (1, limits.limited_days(row["m_limited_item_id"]))}


def grant(limits, args):
    held, limit = limits.held(args["kind"], args.get("master_id", 0))
    return {"amount": (1, limit - held)}


def mail(limits, args):
    return {"amount": (1, limits.held(args["kind"], args.get("master_id", 0))[1])}


def login_days(limits, args):
    return {"days": (0, limits.official.get("m_login_bonuses", args["master_id"])["expire_days"] or 30)}


def gacha_edit(limits, args):
    definition = limits.official.get("m_gachas", args["master_id"])
    steps = [row for row in limits.official.rows("m_gacha_steps") if row["m_gacha_group_id"] == definition["m_gacha_group_id"]]
    current = find(limits.game.state, "t_gachas", m_gacha_id=definition["id"])
    selected = args.get("step", current["step"] if current else 1)
    step = next((row for row in steps if row["step"] == selected), None)
    result = {"step": (1, max(row["step"] for row in steps)), "exec_count": (0, definition["limit_num"] or limits.stack),
              "pity": (0, max(limits.game.rules["gacha_extra_pity_draws"], limits.peak("m_gacha_mileage_rewards", "mileage")))}
    if step is not None:
        result["step_count"] = (0, step["limit_num"] - 1 if step["limit_num"] else limits.stack)
    return result


def disaster_status(limits, args):
    from .gameplay_disaster_state import status_record

    top = limits.peak("m_disaster_levels", "disaster_level")
    level = args.get("level", status_record(limits.game)["disaster_level"])
    result = {"level": (1, top), "skippable_level": (0, top)}
    if level <= top:
        result["points"] = (0, limits.peak("m_disaster_levels", "max_disaster_point", disaster_level=level))
    return result


def sphere_points(limits, kind, spheres):
    levels = {(row["m_nether_sphere_board_id"], row["type"]): row["level"] for row in spheres}
    pending = {row["id"] for row in limits.official.rows("m_nether_spheres") if row["level"] > levels.get((row["m_nether_sphere_board_id"], row["type"]), 0)}
    return sum(row["require_amount"] for row in limits.official.rows("m_nether_sphere_costs")
               if row["content_type"] == kind and row["m_nether_sphere_id"] in pending)


def nether_points(limits, args):
    from .gameplay_nether_configuration import select_nether
    from .gameplay_nether_state import POINT_FIELDS, state

    identifier = args.get("nether_id", 1)
    data = state(select_nether(limits.game, identifier))
    milestones = [row["point"] for row in limits.official.rows("m_nether_mileage_rewards") if row["m_nether_id"] == identifier]
    return {**{name: (0, sphere_points(limits, 161 + index, data["spheres"])) for index, name in enumerate(POINT_FIELDS)},
            "total_score": (0, limits.stack), "mileage_point": (0, max(milestones, default=0)),
            "free_stack": (0, limits.official.get("m_nethers", identifier).get("free_max_stack", 0))}


def nether_resources(limits, args):
    from .gameplay_nether_configuration import select_nether
    from .gameplay_nether_map import erosion_limit
    from .gameplay_nether_state import point_view

    view = select_nether(limits.game, args.get("nether_id", 1))
    return {"nether_gold": (0, limits.stack), "treasure_key": (0, limits.stack), "erosion_point": (0, erosion_limit(view)),
            "code_reload": (0, point_view(view)["max_code_reload"])}


def event_supply(limits, args):
    row = find(limits.game.state, "t_event_timed_parameters", m_event_id=args["event_id"], type=args.get("type", 1))
    if row is None:
        raise GameplayError("所选活动没有这种计时资源")
    return {"amount": (0, row["capacity"])}


def event_clear_time(limits, args):
    seconds = [row["time_limit"] for table in ("m_event_speedrun_quests", "m_event_commission_quests", "m_event_hunt_quests",
                                               "m_event_training_quests", "m_event_miner_quests")
               for row in limits.official.rows(table) if row.get("m_event_id") == args["event_id"]]
    return {"clear_time": (1, (min(seconds) if seconds else limits.peak("m_event_story_quests", "time_limit")) * 1000)}


def statistic(limits, args):
    missions = [row for row in limits.official.rows("m_missions") if row["situation_type"] == args["situation"]]
    exact = [row for row in missions if (row["target_id"], row["sub_target_id"]) == (args.get("target", 0), args.get("sub_target", 0))]
    if not missions:
        raise GameplayError("主表没有使用这种任务统计")
    return {"value": (0, max(row["require_value"] for row in exact or missions))}


def balance(limits, args):
    return {"amount": adjusted(*limits.held(args["kind"], args.get("master_id", 0)), args.get("mode", "set"))}


RANGES = {
    "character.edit": character_edit, "character.ability": character_ability, "character.parameter": character_parameter,
    "character.synchro": character_synchro, "equipment.edit": equipment_edit, "research.edit": research_edit,
    "equipment.create": lambda limits, args: {"amount": (1, equipment_vacancy(limits.game.state))},
    "currency.balance": balance, "inventory.balance": balance, "inventory.grant": grant, "mail.create": mail,
    "currency.paid_grant": paid_grant, "currency.paid_edit": paid_edit, "inventory.limited_edit": limited_edit,
    "supply.set": lambda limits, args: {"amount": (0, limits.timed(args["type"])[1])},
    "profile.exp": lambda limits, args: {"exp": (0, limits.peak("m_user_ranks", "total_exp"))},
    "subscription.set": lambda limits, args: {"days": (0, limits.game.rules["subscription_days"])},
    "pass.set": lambda limits, args: {"points": (0, limits.pass_points(args["master_id"]))},
    "shop.vip": lambda limits, args: {"points": (0, limits.peak("m_vip_ranks", "total_point"))},
    "shop.login_extend": login_days, "gacha.set": gacha_edit,
    "gacha.mileage": lambda limits, args: {"value": (0, limits.peak("m_gacha_mileage_rewards", "mileage", m_gacha_mileage_group_no=args["group"]))},
    "idle.edit": lambda limits, args: {"points": (0, limits.peak("m_idle_exploration_levels", "require_point"))},
    "tavern.reset_count": lambda limits, args: {"used": (0, limits.game.rules["tavern_free_runs"])},
    "disaster.status": disaster_status,
    "disaster.unit": lambda limits, args: {"level": (1, limits.peak("m_defensive_unit_levels", "level", m_defensive_unit_id=args["unit_id"]))},
    "nether.points": nether_points, "nether.resources": nether_resources, "event.supply": event_supply,
    "event.complete": event_clear_time, "event.miner_complete": event_clear_time,
    "event.effect": lambda limits, args: {"level": (0, limits.peak("m_event_stage_effects", "level", group_no=args["group"]))},
    "event.statistic": statistic, "mission.statistic": statistic,
}


def ranges(game, action, args, official=None):
    calculate = RANGES.get(action)
    return calculate(Limits(game, official), args) if calculate else {}


def available_ranges(game, action, args, official=None):
    """供界面提示：参数尚未填全时没有可用范围。"""
    try:
        found = ranges(game, action, args, official)
    except (GameplayError, KeyError, TypeError):
        return {}
    return {name: {"min": value[0], "max": value[1], "step": value[2] if len(value) > 2 else 1} for name, value in found.items()}


def check_ranges(definition, args, found):
    labels = {item["name"]: item["label"] for item in definition["fields"]}
    for name, (minimum, maximum, *interval) in found.items():
        if name not in args:
            continue
        if maximum < minimum:
            raise GameplayError(f"{labels[name]}：已达到官方上限，不能再增加", 400, 4007)
        step = interval[0] if interval else 1
        if not minimum <= args[name] <= maximum or (args[name] - minimum) % step:
            raise GameplayError(f"{labels[name]}：官方范围是 {minimum}～{maximum}" + (f"，每 {step} 一档" if step > 1 else ""), 400, 4007)
