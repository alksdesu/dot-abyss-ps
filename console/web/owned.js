window.createOwnedView = function (ui) {
  "use strict";
  const { h, button, state, nativeRows, empty, selectAction, clearEditor } = ui;
  const { fieldLabel, displayValue, rowName, recordIdentity } =
    window.ConsoleVocabulary;
  const { forGroup, itemActions, relatedAction, currentValues, filterRows } =
    window.ConsoleCollections;
  const PAGE = 200;

  function text(row, key) {
    if (key.startsWith("is_")) return row[key] ? "是" : "—";
    const label = row._display?.[key];
    if (typeof label === "string") return label;
    const value = row[key];
    if (typeof value === "number") return value.toLocaleString("en-US");
    if (typeof value === "string" && /^\d{4}-\d\d-\d\d[T ]/.test(value))
      return value.slice(0, 16).replace("T", " ");
    return value == null || value === "" ? "—" : String(displayValue(row, key));
  }
  const title = (row) => rowName(row) || "ID " + recordIdentity(row);

  function mount(group, left, right) {
    const sections = forGroup(group);
    const memory = (state.owned[group] ||= {
      source: sections[0].source,
      query: "",
      sort: null,
      selected: null,
      action: null,
      limit: PAGE,
    });
    const section = () =>
      sections.find((item) => item.source === memory.source) || sections[0];
    const chips = h("div", { class: "owned-sections" });
    const search = h("input", {
      type: "search",
      placeholder: "搜索名称或 ID",
      "aria-label": "搜索拥有的内容",
    });
    search.value = memory.query;
    const create = h("div", { class: "button-group" });
    const list = h("div", { class: "table-wrap owned-list" });
    const count = h("p", { class: "read-only-note" });
    const detail = h("div", { class: "owned-detail" });
    const editor = h("div", { id: "editor-panel" });
    left.append(
      ...(sections.length > 1 ? [chips] : []),
      h("div", { class: "owned-toolbar" }, search, create),
      list,
      count,
    );
    right.append(detail, editor);

    const rows = () => nativeRows(memory.source);
    const selectedRow = () =>
      rows().find((row) => recordIdentity(row) === memory.selected);

    function drawSections() {
      chips.replaceChildren(
        ...sections.map((item) =>
          h(
            "button",
            {
              class: "chip" + (item.source === memory.source ? " active" : ""),
              type: "button",
              onClick: () => {
                Object.assign(memory, { source: item.source, sort: null,
                  selected: null, action: null, limit: PAGE });
                list.scrollTop = 0;
                drawAll();
              },
            },
            item.label,
            h("small", {}, nativeRows(item.source).length),
          ),
        ),
      );
      create.replaceChildren(
        ...section().create
          .map((id) => state.schema.actions.find((action) => action.id === id))
          .filter(Boolean)
          .map((action) =>
            button(action.label, () => {
              memory.selected = null;
              memory.action = null;
              drawRows();
              detail.replaceChildren();
              selectAction(action);
            }),
          ),
        ...(section().batch || []).map(({ action: id, label }) => {
          const action = state.schema.actions.find((item) => item.id === id);
          return action && rows().length
            ? button(label, () => {
                memory.selected = null;
                memory.action = null;
                drawRows();
                detail.replaceChildren();
                selectAction(action, { title: `${label}（${rows().length} 个）`, fields: [], fixed: {} });
                state.previewCurrent?.();
              }, "primary")
            : "";
        }),
      );
    }
    function header(key, label) {
      const active = memory.sort?.key === key;
      return h(
        "th",
        { "aria-sort": active ? (memory.sort.descending ? "descending" : "ascending") : "none" },
        h(
          "button",
          {
            class: "sort-button",
            type: "button",
            onClick: () => {
              memory.sort = active
                ? { key, descending: !memory.sort.descending }
                : { key, descending: key !== "name" };
              drawRows();
            },
          },
          label + (active ? (memory.sort.descending ? " ↓" : " ↑") : ""),
        ),
      );
    }
    function drawRows() {
      const top = list.scrollTop, all = rows();
      const matched = filterRows(all, memory.query, memory.sort);
      const columns = section().columns;
      const body = h("tbody");
      for (const row of matched.slice(0, memory.limit)) {
        const id = recordIdentity(row), fresh = state.fresh.get(memory.source + ":" + id);
        body.append(
          h(
            "tr",
            {
              class: "selectable" + (id === memory.selected ? " selected" : ""),
              tabIndex: 0,
              onClick: () => select(row),
              onKeydown: (event) => {
                if (event.key === "Enter") select(row);
              },
            },
            h("td", { class: "owned-name" }, title(row),
              fresh ? h("span", { class: "badge good" }, fresh.added ? "新获得" : "刚更新") : null),
            columns.map(([key]) => h("td", { class: "number-cell" }, text(row, key))),
          ),
        );
      }
      list.replaceChildren(
        matched.length
          ? h("table", { class: "data-table" },
              h("thead", {}, h("tr", {}, header("name", "名称"),
                columns.map(([key, label]) => header(key, label)))),
              body)
          : empty(
              all.length ? "没有匹配的内容" : `还没有${section().label}`,
              all.length ? "换个名称或 ID 再试。" : "在游戏里获得后会自动出现在这里。",
              "search",
            ),
      );
      if (matched.length > memory.limit)
        list.append(
          button(`再显示 ${Math.min(PAGE, matched.length - memory.limit)} 条`, () => {
            memory.limit += PAGE;
            drawRows();
          }, "ghost"),
        );
      list.scrollTop = top;
      const added = all.filter(
        (row) => state.fresh.get(memory.source + ":" + recordIdentity(row))?.added,
      );
      count.textContent =
        (matched.length === all.length
          ? `共 ${all.length} 个，随存档自动更新。`
          : `找到 ${matched.length} 个，共 ${all.length} 个。`) +
        (added.length
          ? `刚获得：${added.slice(-3).map(title).join("、")}${added.length > 3 ? ` 等 ${added.length} 个` : ""}。`
          : "");
    }
    function open(bound, source, mapping, row) {
      const id = recordIdentity(row);
      memory.action = bound.action.id;
      memory.current = () =>
        currentValues(mapping, nativeRows(source).find((item) => recordIdentity(item) === id) || row);
      selectAction(bound.action, { ...bound, current: memory.current() });
    }
    const openItem = (bound, row) =>
      open(bound, memory.source, section().current, row);
    function drawDetail(row) {
      const { primary, more } = itemActions(state.schema.actions, section(), row);
      const actionButton = (bound) =>
        h("button",
          { class: "chip" + (memory.action === bound.action.id ? " active" : ""), type: "button",
            title: bound.action.description || null,
            onClick: () => {
              openItem(bound, row);
              drawDetail(selectedRow() || row);
            } },
          bound.action.label);
      const expanded = detail.querySelector("details.more-actions")?.open;
      detail.replaceChildren(
        h("div", { class: "owned-heading" }, h("h2", {}, title(row)),
          h("small", {}, "ID " + recordIdentity(row))),
        h("dl", { class: "owned-facts" },
          [...section().columns, ...section().facts].map(([key, label]) =>
            h("div", {}, h("dt", {}, label || fieldLabel(key)), h("dd", {}, text(row, key))))),
        ...section().related.map((related) => drawRelated(related, row)).filter(Boolean),
        primary.length ? h("div", { class: "owned-actions" }, primary.map(actionButton)) : "",
        more.length
          ? h("details", { class: "more-actions",
              open: expanded || more.some((item) => item.action.id === memory.action) },
              h("summary", {}, `更多操作（${more.length}）`),
              h("div", { class: "owned-actions" }, more.map(actionButton)))
          : "",
      );
      return primary[0];
    }
    function drawRelated(related, owner) {
      const items = nativeRows(related.source).filter(
        (row) => row[related.owner] === recordIdentity(owner),
      );
      if (!items.length) return null;
      return h("div", { class: "owned-related" }, h("h3", {}, related.label),
        items.map((row) => {
          const bound = relatedAction(state.schema.actions, related, row);
          const name = text(row, related.name);
          return h("div", { class: "owned-related-row" }, h("span", {}, name),
            h("small", {}, related.columns.map(([key, label]) => `${label} ${text(row, key)}`).join(" · ")),
            bound
              ? button("修改", () => {
                  open({ ...bound, title: `${bound.action.label} · ${name}` },
                    related.source, related.current, row);
                  drawDetail(selectedRow() || owner);
                }, "ghost")
              : null);
        }));
    }
    function select(row) {
      memory.selected = recordIdentity(row);
      memory.action = null;
      drawRows();
      const first = drawDetail(row);
      if (first) {
        openItem(first, row);
        drawDetail(row);
      } else clearEditor();
    }
    function drawPlaceholder() {
      detail.replaceChildren();
      clearEditor(empty("选择一项查看详情", "从左侧列表点一项，就能查看和修改。"));
    }
    function drawAll() {
      drawSections();
      drawRows();
      const row = selectedRow();
      if (row) select(row);
      else drawPlaceholder();
    }
    function update() {
      drawSections();
      drawRows();
      if (memory.selected == null) return;
      const row = selectedRow();
      if (row) {
        drawDetail(row);
        if (memory.action) state.currentForm?.showCurrent(memory.current());
        return;
      }
      memory.selected = null;
      memory.action = null;
      detail.replaceChildren();
      clearEditor(empty("这一项已不在存档中", "可能已在游戏里使用、分解或移除。"));
    }
    search.addEventListener("input", () => {
      memory.query = search.value;
      memory.limit = PAGE;
      list.scrollTop = 0;
      drawRows();
    });
    drawAll();
    return update;
  }
  return { mount };
};
