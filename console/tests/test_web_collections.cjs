const assert = require("node:assert/strict");
const test = require("node:test");
const { forGroup, bindAction, itemActions, relatedAction, currentValues, filterRows, changedRows, overview } =
  require("../web/collections.js");

const kinds = { name: "kind", type: "choice", choices: [{ value: 70, label: "武器" }, { value: 80, label: "防具" }] };
const actions = [
  { id: "character.delete", group: "character", fields: [{ name: "character_id", type: "integer", source: "t_characters" }] },
  { id: "character.unlock", group: "character", fields: [{ name: "ids", type: "ids", source: "m_characters" }] },
  { id: "character.edit", group: "character", fields: [{ name: "ids", type: "ids", source: "m_characters" },
    { name: "all", type: "boolean" }, { name: "level", type: "integer" }] },
  { id: "character.future", group: "character", fields: [{ name: "target", type: "integer", source: "t_characters" }] },
  { id: "character.synchro", group: "character", fields: [{ name: "grade", type: "integer" }] },
  { id: "gacha.wishlist", group: "gacha", fields: [{ name: "wishlist", type: "ids", source: "m_characters" }] },
  { id: "equipment.edit", group: "equipment", fields: [kinds, { name: "equipment_id", type: "integer",
    source_by: { field: "kind", values: { 70: "t_weapons", 80: "t_armors" } } }, { name: "parameter", type: "integer" }] },
  { id: "equipment.enchantment", group: "equipment", fields: [kinds, { name: "enchantment_id", type: "integer",
    source_by: { field: "kind", values: { 70: "t_weapon_enchantments", 80: "t_armor_enchantments" } } },
    { name: "ability_id", type: "integer", source: "m_enchantment_abilities" }] },
  { id: "equipment.disassemble", group: "equipment", fields: [
    { name: "t_armor_ids", type: "ids", required: true, source: "t_armors" },
    { name: "t_weapon_ids", type: "ids", required: true, source: "t_weapons" }] },
];
const snapshot = (records, extra = {}) => ({ state: { records: Object.fromEntries(
  Object.entries(records).map(([name, up]) => [name, { up, down: [] }])) }, ...extra });

test("an owned character binds its master and owned IDs without exposing them as inputs", () => {
  const [collection] = forGroup("character");
  const { primary, more } = itemActions(actions, collection, { id: 7, m_character_id: 1200016 });
  assert.deepEqual(primary.map((item) => item.action.id), ["character.edit"]);
  assert.deepEqual(primary[0].fixed, { ids: [1200016] });
  assert.deepEqual(primary[0].fields.map((field) => field.name), ["level"], "one item never offers the whole-catalog switch");
  assert.deepEqual(more.map((item) => [item.action.id, item.fixed]),
    [["character.delete", { character_id: 7 }], ["character.future", { target: 7 }]]);
});

test("equipment fixes its typed category and leaves other categories untouched", () => {
  const [weapons, armors] = forGroup("equipment");
  const weapon = itemActions(actions, weapons, { id: 3, m_weapon_id: 16020120 });
  assert.deepEqual(weapon.primary[0].fixed, { equipment_id: 3, kind: 70 });
  assert.deepEqual(weapon.more[0].fixed, { t_armor_ids: [], t_weapon_ids: [3] });
  assert.equal(itemActions(actions, armors, { id: 3, m_armor_id: 5 }).primary[0].fixed.kind, 80);
  assert.deepEqual(relatedAction(actions, weapons.related[0], { id: 9 }).fixed, { enchantment_id: 9, kind: 70 });
  assert.equal(bindAction(actions[4], { t_characters: 1 }), null);
});

test("current values follow the declared fields and skip missing ones", () => {
  assert.deepEqual(currentValues({ level: "level", favorite: "is_favorite" }, { level: 0 }), { level: 0 });
});

test("lists search translated, original and full-width text and sort without mutating the save", () => {
  const rows = [{ id: 1, level: 5, _display: { name: "索菲婭", _search: ["ソフィア"] } }, { id: 12, level: 30, name: "貝莉莎" }];
  assert.deepEqual(filterRows(rows, "ソフィア").map((row) => row.id), [1]);
  assert.deepEqual(filterRows(rows, "１２").map((row) => row.id), [12]);
  assert.deepEqual(filterRows(rows, "", { key: "level", descending: true }).map((row) => row.id), [12, 1]);
  assert.deepEqual(rows.map((row) => row.id), [1, 12]);
});

test("new and changed items are reported by their own identity field", () => {
  const before = snapshot({ t_characters: [{ id: 1, level: 1 }, { id: 2, level: 1 }], t_event_currencies: [{ m_event_currency_id: 3006, amount: 1 }] });
  const after = snapshot({ t_characters: [{ id: 1, level: 1 }, { id: 2, level: 4 }, { id: 3, level: 1 }],
    t_event_currencies: [{ m_event_currency_id: 3006, amount: 2 }] });
  assert.deepEqual(changedRows(before, after), [{ key: "t_characters:2", added: false }, { key: "t_characters:3", added: true },
    { key: "t_event_currencies:3006", added: false }]);
  assert.deepEqual(changedRows(after, after), []);
});

test("the overview counts valid paid currency and recovers stamina up to its capacity", () => {
  const now = Date.parse("2026-12-25T22:00:00+09:00");
  const value = (data, label) => data.stats.find((item) => item.label === label);
  const records = { t_statuses: [{ name: "Tester", user_rank: 3, gold: 1000, free_virtual_money: 5 }],
    t_payment_dmm_currencies: [{ rest_amount: 10, valid_at: "2027-01-01T00:00:00+09:00" }, { rest_amount: 90, valid_at: "2026-12-01T00:00:00+09:00" }],
    t_timed_parameters: [{ type: 5, amount: 10, capacity: 250, recovery: 1, recovery_duration: 180, last_recovery_at: "2026-12-25T21:00:00+09:00" }],
    t_idle_exploration_statuses: [{ exploring_state: 5 }], t_characters: [{ id: 1 }] };
  const data = overview(snapshot(records), now);
  assert.equal(value(data, "免费宝石").hint, "另有付费宝石 10");
  assert.equal(value(data, "体力").value, "30 / 250");
  assert.equal(value(data, "探索队").value, "奖励已满");
  records.t_timed_parameters[0].amount = 695;
  assert.equal(value(overview(snapshot(records), now), "体力").value, "695 / 250");
  assert.equal(overview(snapshot({})), null);
});
