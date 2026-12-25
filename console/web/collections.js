(function (root, factory) {
  const value = factory(
    root ? root.ConsoleVocabulary : require("./vocabulary.js"),
  );
  if (typeof module === "object" && module.exports) module.exports = value;
  if (root) root.ConsoleCollections = value;
})(typeof window !== "undefined" ? window : null, function (vocabulary) {
  "use strict";
  const { sourceRecords, recordIdentity, nativeIdentityField, rowName } =
    vocabulary;
  const STAMINA_TYPE = 5;
  const equipment = (source, master, label, enchantments, owner) => ({
    source,
    label,
    master,
    columns: [
      ["up_count", "属性值"],
      ["quality_type", "品质"],
      ["is_lock", "锁定"],
    ],
    facts: [
      ["is_appraisal", "已鉴定"],
      ["appraisal_count", "鉴定次数"],
    ],
    current: {
      parameter: "up_count",
      locked: "is_lock",
      appraised: "is_appraisal",
    },
    groups: ["equipment"],
    primary: ["equipment.edit"],
    create: ["equipment.create"],
    related: [
      {
        source: enchantments,
        owner,
        label: "词条",
        name: "enchantment_no",
        columns: [
          ["level", "等级"],
          ["is_appraised", "已鉴定"],
        ],
        current: {},
      },
    ],
  });
  const stock = (source, master, label, amount = "amount") => ({
    source,
    label,
    master,
    columns: [[amount, "数量"]],
    facts: [],
    current: { amount },
    groups: ["inventory"],
    primary: ["inventory.balance", "inventory.limited_edit"],
    create: ["inventory.grant"],
    related: [],
  });
  const collections = {
    character: [
      {
        source: "t_characters",
        label: "角色",
        master: ["m_character_id", "m_characters"],
        columns: [
          ["level", "等级"],
          ["limit_break_count", "突破"],
          ["intimacy_point", "好感"],
          ["is_favorite", "收藏"],
        ],
        facts: [
          ["exp", "经验"],
          ["love_point", "爱心"],
          ["bond_point", "剩余羁绊点"],
          ["limit_break_core_point", "剩余核心点"],
          ["battle_m_character_skin_id", "战斗服装"],
          ["tavern_m_character_skin_id", "酒馆服装"],
          ["battle_m_weapon_skin_id", "武器外观"],
          ["created_at", "获得时间"],
        ],
        current: {
          level: "level",
          limit_break_count: "limit_break_count",
          intimacy_point: "intimacy_point",
          love_point: "love_point",
          bond_point: "bond_point",
          limit_break_core_point: "limit_break_core_point",
          favorite: "is_favorite",
        },
        groups: ["character", "appearance"],
        primary: [
          "character.edit",
          "character.maximize",
          "appearance.character",
          "appearance.weapon",
          "character.parameter",
        ],
        create: ["character.unlock"],
        batch: [{ action: "character.maximize", label: "全部拉满" }],
        related: [
          {
            source: "t_character_abilities",
            owner: "t_character_id",
            label: "技能",
            name: "m_character_ability_id",
            columns: [
              ["level", "等级"],
              ["possible_max_level", "当前上限"],
            ],
            current: { level: "level" },
          },
        ],
      },
    ],
    equipment: [
      equipment("t_weapons", ["m_weapon_id", "m_weapons"], "武器",
        "t_weapon_enchantments", "t_weapon_id"),
      equipment("t_armors", ["m_armor_id", "m_armors"], "防具",
        "t_armor_enchantments", "t_armor_id"),
      equipment("t_accessories", ["m_accessory_id", "m_accessories"], "饰品",
        "t_accessory_enchantments", "t_accessory_id"),
      {
        source: "t_mana_gems",
        label: "魔晶石",
        master: ["m_mana_gem_id", "m_mana_gems"],
        columns: [],
        facts: [],
        current: {},
        groups: ["equipment"],
        primary: [],
        create: [],
        related: [],
      },
    ],
    inventory: [
      stock("t_items", ["m_item_id", "m_items"], "道具"),
      {
        ...stock("t_limited_items", ["m_limited_item_id", "m_limited_items"], "限时物品"),
        facts: [["expire_at", "到期时间"]],
      },
      stock("t_event_currencies", ["m_event_currency_id", "m_event_currencies"], "活动币"),
      stock("t_event_boss_tickets", ["m_event_boss_ticket_id", "m_event_boss_tickets"], "首领券"),
      stock("t_gacha_tokens", ["m_gacha_token_id", "m_gacha_tokens"], "抽卡代币", "token_num"),
    ],
  };
  const forGroup = (group) => collections[group] || [];
  const sources = () =>
    Object.values(collections).flat().map((item) => item.source);
  function identityField(snapshot, source) {
    const known = snapshot.record_identity_fields || {};
    return Object.hasOwn(known, source)
      ? known[source]
      : nativeIdentityField(source);
  }
  function bindField(action, field, targets) {
    if (field.source_by) {
      const match = Object.entries(field.source_by.values || {}).find(
        ([, table]) => Object.hasOwn(targets, table),
      );
      if (!match) return null;
      const control = (action.fields || []).find(
        (item) => item.name === field.source_by.field,
      );
      const choice = control?.choices?.find(
        (item) => String(item.value) === match[0],
      );
      return {
        [field.name]: targets[match[1]],
        [field.source_by.field]: choice ? choice.value : Number(match[0]),
      };
    }
    return Object.hasOwn(targets, field.source)
      ? { [field.name]: targets[field.source] }
      : null;
  }
  // 按服务端声明的字段来源匹配操作，新增操作无需在此登记
  function bindAction(action, targets) {
    const fixed = {};
    let batch = false;
    for (const field of action.fields || []) {
      const bound = bindField(action, field, targets);
      if (!bound) continue;
      if (field.type === "ids") {
        batch = true;
        bound[field.name] = [bound[field.name]];
      }
      Object.assign(fixed, bound);
    }
    if (!Object.keys(fixed).length) return null;
    const fields = (action.fields || []).filter((field) => {
      if (Object.hasOwn(fixed, field.name)) return false;
      if (batch && field.name === "all") return false;
      if (batch && field.type === "ids" && field.source?.startsWith("t_")) {
        fixed[field.name] = [];
        return false;
      }
      return true;
    });
    return { action, fields, fixed };
  }
  function itemActions(actions, collection, row) {
    const targets = { [collection.source]: recordIdentity(row) };
    const [field, table] = collection.master;
    if (row[field] != null) targets[table] = row[field];
    const order = (id) => {
      const index = collection.primary.indexOf(id);
      return index < 0 ? collection.primary.length : index;
    };
    const bound = actions
      .filter(
        (action) =>
          collection.groups.includes(action.group) &&
          !collection.create.includes(action.id),
      )
      .map((action) => bindAction(action, targets))
      .filter(Boolean)
      .sort((left, right) => order(left.action.id) - order(right.action.id));
    const primary = bound.filter((item) =>
      collection.primary.includes(item.action.id),
    );
    return primary.length
      ? { primary, more: bound.filter((item) => !primary.includes(item)) }
      : { primary: bound, more: [] };
  }
  function relatedAction(actions, related, row) {
    for (const action of actions) {
      const bound = bindAction(action, { [related.source]: recordIdentity(row) });
      if (bound) return bound;
    }
    return null;
  }
  function currentValues(mapping, row) {
    return Object.fromEntries(
      Object.entries(mapping)
        .filter(([, key]) => row[key] != null)
        .map(([name, key]) => [name, row[key]]),
    );
  }
  function filterRows(rows, query, sort) {
    const normalize = (value) =>
      String(value ?? "").normalize("NFKC").toLowerCase();
    const wanted = normalize(query).trim();
    const matched = wanted
      ? rows.filter((row) =>
          [rowName(row), row.name, recordIdentity(row), ...(row._display?._search || [])]
            .some((value) => normalize(value).includes(wanted)),
        )
      : [...rows];
    if (!sort?.key) return matched;
    const value = (row) => (sort.key === "name" ? rowName(row) : row[sort.key]);
    return matched.sort((left, right) => {
      const a = value(left), b = value(right);
      const order =
        typeof a === "string" || typeof b === "string"
          ? String(a ?? "").localeCompare(String(b ?? ""), "zh")
          : Number(a ?? 0) - Number(b ?? 0);
      return sort.descending ? -order : order;
    });
  }
  function changedRows(previous, next) {
    const result = [];
    for (const source of sources()) {
      const field = identityField(next, source);
      const before = new Map(
        sourceRecords(previous, source).map((row) => [
          recordIdentity(row, field),
          JSON.stringify(row),
        ]),
      );
      for (const row of sourceRecords(next, source)) {
        const id = recordIdentity(row, field);
        if (id == null || before.get(id) === JSON.stringify(row)) continue;
        result.push({ key: source + ":" + id, added: !before.has(id) });
      }
    }
    return result;
  }
  function stamina(row, now) {
    if (!row) return null;
    const elapsed = (now - Date.parse(row.last_recovery_at)) / 1000;
    const recovered =
      row.recovery_duration > 0 && elapsed > 0
        ? Math.floor(elapsed / row.recovery_duration) * row.recovery
        : 0;
    return {
      amount: Math.max(row.amount, Math.min(row.capacity, row.amount + recovered)),
      capacity: row.capacity,
    };
  }
  function overview(snapshot, now = Date.now()) {
    const read = (source) => sourceRecords(snapshot, source);
    const [status] = read("t_statuses");
    if (!status) return null;
    const paid = read("t_payment_dmm_currencies")
      .filter((row) => !(Date.parse(row.valid_at) <= now))
      .reduce((total, row) => total + (row.rest_amount || 0), 0);
    const energy = stamina(
      read("t_timed_parameters").find((row) => row.type === STAMINA_TYPE),
      now,
    );
    const [idle] = read("t_idle_exploration_statuses");
    const parties = read("t_idle_exploration_party_relations").length;
    const number = (value) => Number(value || 0).toLocaleString("en-US");
    const stats = [
      { label: "免费宝石", value: number(status.free_virtual_money),
        hint: paid ? `另有付费宝石 ${number(paid)}` : "", group: "currency" },
      { label: "金币", value: number(status.gold), hint: "", group: "currency" },
    ];
    if (energy)
      stats.push({ label: "体力", value: `${number(energy.amount)} / ${number(energy.capacity)}`,
        hint: "", group: "currency" });
    stats.push({ label: "角色", value: number(read("t_characters").length), hint: "", group: "character" });
    const gear = ["t_weapons", "t_armors", "t_accessories"].map((source) => read(source).length);
    stats.push({ label: "装备", value: number(gear[0] + gear[1] + gear[2]),
      hint: `武器 ${gear[0]} · 防具 ${gear[1]} · 饰品 ${gear[2]}`, group: "equipment" });
    stats.push({ label: "道具种类",
      value: number(read("t_items").filter((row) => row.amount > 0).length), hint: "", group: "inventory" });
    if (idle)
      stats.push({ label: "探索队",
        value: { 0: "未派遣", 1: "探索中", 5: "奖励已满" }[idle.exploring_state] || "—",
        hint: parties ? `派出 ${parties} 队` : "", group: "idle" });
    return { name: status.name, rank: status.user_rank, stats };
  }
  return {
    forGroup, bindAction, itemActions, relatedAction, currentValues,
    filterRows, changedRows, overview,
  };
});
