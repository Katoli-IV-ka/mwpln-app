(() => {
  const panel = document.querySelector("#panel");
  const feedback = document.querySelector("#feedback");
  const links = document.querySelectorAll("[data-view]");
  let view = "inbox";
  let selectedDay = new Date();
  let objectURLs = [];
  const dateKey = date => [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
  const request = assistantJSON;
  const el = (tag, value) => {
    const node = document.createElement(tag);
    if (value !== undefined) node.textContent = value;
    return node;
  };
  const message = value => { feedback.textContent = value || ""; };

  function input(label, type, value = "") {
    const field = el(type === "textarea" ? "textarea" : "input");
    if (type !== "textarea") field.type = type;
    field.value = value;
    const wrapper = el("label", label);
    wrapper.append(field);
    return [wrapper, field];
  }

  function button(text, action) {
    const node = el("button", text);
    node.type = "button";
    node.onclick = () => run(node, action);
    return node;
  }

  async function run(control, action) {
    control.disabled = true;
    message("");
    try { await action(); }
    catch (error) { message(error.message); }
    finally { control.disabled = false; }
  }

  function form(label, fieldLabel, value, save) {
    const node = el("form");
    const [wrap, field] = input(fieldLabel, "textarea", value);
    field.required = true;
    field.maxLength = 8000;
    const submit = el("button", label);
    submit.type = "submit";
    node.append(wrap, submit);
    node.onsubmit = event => {
      event.preventDefault();
      run(submit, () => save(field.value));
    };
    return node;
  }

  function actions(...buttons) {
    const container = el("div");
    container.className = "actions";
    container.append(...buttons);
    return container;
  }

  function renderAttachments(parent, data, key, id) {
    for (const file of data.attachments.filter(item => item[key] === id)) {
      const control = button("Показать фото", async () => {
        const blob = await planRequest("/api/assistant/attachments/" + file.id, { binary: true });
        if (!control.isConnected) return;
        const img = el("img");
        img.alt = "Фото из входящих";
        img.src = URL.createObjectURL(blob);
        objectURLs.push(img.src);
        control.replaceWith(img);
      });
      parent.append(control);
    }
  }

  function showInbox(data) {
    panel.append(form("Сохранить во входящие", "Запись", "", async text => {
      await request("/inbox", "POST", { text });
      await refresh();
    }));
    const [mediaWrap, media] = input("Фото или аудио", "file");
    media.accept = "image/jpeg,image/png,image/webp,image/gif,audio/ogg,audio/webm,audio/mpeg,audio/mp4,audio/wav,audio/x-m4a";
    const upload = button("Добавить файл", async () => {
      const file = media.files[0];
      if (!file) return;
      await planRequest("/api/assistant/inbox/media", {
        method: "POST", headers: { "Content-Type": file.type }, body: file,
      });
      await refresh();
    });
    panel.append(mediaWrap, upload);
    if (!data.inbox.length) panel.append(el("p", "Входящих пока нет."));
    for (const item of data.inbox) {
      const card = el("article");
      card.append(el("p", item.content || "Фото"));
      renderAttachments(card, data, "item_id", item.id);
      async function act(action, params = {}) {
        await request("/inbox/" + item.id, "POST", { action, ...params });
        await refresh();
      }
      function openEditor(type) {
        const editor = el("form");
        const [titleLabel, title] = input("Название", "text", (item.content || "Фото").split("\n")[0]);
        title.required = true;
        title.maxLength = 1000;
        editor.append(titleLabel);
        let details;
        let schedule;
        if (type === "task" && item.content && data.features.includes("ai")) {
          editor.append(button("Уточнить с AI", async () => {
            const analysis = await request("/inbox/" + item.id + "/analysis", "POST");
            if (!analysis.question) { message("Формулировка задачи понятна."); return; }
            const [answerWrap, answer] = input(analysis.question, "text");
            answer.maxLength = 1000;
            editor.append(answerWrap, button("Сформулировать", async () => {
              if (!answer.value.trim()) return;
              const suggestion = await request("/clarify", "POST", {
                original: item.content.slice(0, 1000), question: analysis.question, answer: answer.value,
              });
              title.value = suggestion.title;
            }));
            answer.focus();
          }));
        }
        if (type === "note") {
          const [wrap, field] = input("Текст заметки", "textarea", item.content || "");
          details = field;
          field.maxLength = 8000;
          editor.append(wrap);
        }
        if (type === "reminder") {
          const [wrap, field] = input("Когда напомнить", "datetime-local");
          field.required = true;
          schedule = field;
          editor.append(wrap);
        }
        const submit = el("button", "Сохранить");
        submit.type = "submit";
        editor.append(actions(submit, button("Отмена", () => editor.remove())));
        editor.onsubmit = event => {
          event.preventDefault();
          run(submit, () => act(type, {
            title: title.value, content: details?.value,
            scheduled_at: schedule ? new Date(schedule.value).toISOString() : undefined,
          }));
        };
        card.querySelector("form")?.remove();
        card.append(editor);
        planMotion.enter(editor, { y: 5 });
        title.focus();
      }
      if (item.status === "deletion_pending") {
        card.append(button("Отменить удаление", () => act("undo")));
      } else {
        card.append(actions(
          button("В задачу", () => openEditor("task")),
          button("В заметку", () => openEditor("note")),
          button("Напомнить", () => openEditor("reminder")),
          button("Отложить", () => act("defer")),
          button("Удалить", () => act("delete")),
        ));
      }
      panel.append(card);
    }
  }

  function planBlocks(blocks, editable) {
    const list = el("div");
    for (const block of blocks) {
      const card = el("article");
      card.append(el("h2", [block.time_label, block.name].filter(Boolean).join(" · ")));
      for (const item of block.items) {
        const line = el("p", item.text);
        if (editable) {
          const check = el("input");
          check.type = "checkbox";
          check.checked = item.is_completed;
          check.onchange = () => run(check, async () => {
            try {
              await request("/plan/items/" + item.id, "PUT", { completed: check.checked });
            } catch (error) {
              check.checked = !check.checked;
              throw error;
            }
          });
          const label = el("label");
          label.append(check, " ", item.text);
          card.append(label);
        } else card.append(line);
        if (item.sub_items?.length) {
          const steps = el("ul");
          steps.append(...item.sub_items.map(step => el("li", step)));
          card.append(steps);
        }
      }
      list.append(card);
    }
    return list;
  }

  async function showPlan() {
    const day = dateKey(selectedDay);
    const data = await request("/plan/" + day);
    if (view !== "plan" || day !== dateKey(selectedDay)) return;
    const [wrap, calendar] = input("Дата плана", "date", day);
    calendar.onchange = async () => {
      if (!calendar.value) return;
      const [year, month, date] = calendar.value.split("-").map(Number);
      selectedDay = new Date(year, month - 1, date, 12);
      await refresh();
    };
    panel.append(wrap);
    if (data.plan) panel.append(planBlocks(data.plan.blocks, true));
    panel.append(form("Подготовить черновик", "План свободным текстом", data.draft?.raw_plan || "", async text => {
      await request("/plan/draft", "POST", { date: day, text });
      await refresh();
    }));
    if (data.draft) {
      panel.append(el("h2", "Черновик"), planBlocks(data.draft.blocks, false));
      if (data.draft.validation_error) panel.append(el("p", data.draft.validation_error));
      const controls = actions(button("Отменить черновик", async () => {
        await request("/plan/draft/" + data.draft.id, "DELETE");
        await refresh();
      }));
      if (!data.draft.validation_error && data.draft.status === "awaiting_confirmation") {
        controls.prepend(button(data.plan ? "Заменить план" : "Сохранить план", async () => {
          await request("/plan/draft/" + data.draft.id + "/confirm", "POST", { revision: data.draft.revision });
          await refresh();
        }));
      }
      panel.append(controls);
    }
  }

  function showRecords(data, key) {
    if (!data[key].length) panel.append(el("p", key === "notes" ? "Заметок пока нет." : "Напоминаний пока нет."));
    for (const record of data[key]) {
      const card = el("article");
      if (record.title) card.append(el("h2", record.title));
      if (record.content) card.append(el("p", record.content));
      if (record.scheduled_at) {
        const labels = { scheduled: "Запланировано", delivering: "Отправляется", delivered: "Отправлено", failed: "Ошибка отправки" };
        card.append(el("p", new Date(record.scheduled_at).toLocaleString("ru-RU", { timeZone: data.timezone }) + " · " + (labels[record.status] || record.status)));
      }
      if (record.notion_dirty) card.append(el("p", "Ожидает отправки в Notion"));
      if (key === "notes") renderAttachments(card, data, "note_id", record.id);
      panel.append(card);
    }
  }

  function showSettings(data) {
    const names = { ai: "AI-помощник", inbox: "Разбор входящих в боте", habits: "Привычки в боте", projects: "Проекты в боте" };
    const card = el("div");
    card.className = "settings";
    for (const [feature, name] of Object.entries(names)) {
      const check = el("input");
      check.type = "checkbox";
      check.checked = data.features.includes(feature);
      check.onchange = () => run(check, async () => {
        try { await request("/features/" + feature, "PUT", { enabled: check.checked }); }
        catch (error) { check.checked = !check.checked; throw error; }
      });
      const label = el("label");
      label.append(check, " ", name);
      card.append(label);
    }
    card.append(el("p", "Часовой пояс · " + data.timezone));
    card.append(el("p", "Задачи в Notion · " + (data.notion.tasks ? "Подключены" : "Не подключены")));
    card.append(el("p", "Заметки в Notion · " + (data.notion.notes ? "Подключены" : "Не подключены")));
    if (/^[A-Za-z0-9_]+$/.test(data.bot)) {
      const link = el("a", "Настроить Notion в чате");
      link.href = "https://t.me/" + data.bot;
      link.onclick = event => {
        if (!window.Telegram?.WebApp?.openTelegramLink) return;
        event.preventDefault();
        window.Telegram.WebApp.openTelegramLink(link.href);
      };
      card.append(link);
    }
    panel.append(card);
  }

  function selectField(label, options, selected) {
    const select = el("select");
    for (const [value, text] of Object.entries(options)) select.add(new Option(text, value, false, value === selected));
    const wrapper = el("label", label);
    wrapper.append(select);
    return [wrapper, select];
  }

  async function showHabits() {
    const habits = await planRequest("/api/habits");
    if (view !== "habits") return;
    const link = el("a", "Список и создание привычек");
    link.href = "/habits.html";
    panel.append(link);
    const day = dateKey(new Date());
    for (const habit of habits) {
      const card = el("article");
      card.append(el("h2", habit.name));
      const [typeWrap, type] = selectField("Тип", { boolean: "Отметка", number: "Число", duration: "Длительность" }, habit.trackingType);
      const [modeWrap, mode] = selectField("Режим", { single_entry: "Одно значение", daily_accumulator: "Накопление" }, habit.trackingMode);
      const [goalWrap, goal] = selectField("Период цели", {
        optional: "Без цели", daily: "День", weekly_count: "Неделя", monthly_count: "Месяц",
      }, habit.goalType);
      const [targetWrap, target] = input("Целевое значение", "number", habit.goalTarget || "");
      target.min = 1;
      target.max = 100000;
      const [unitWrap, unit] = input("Единица измерения", "text", habit.unit);
      unit.maxLength = 32;
      const editor = el("details");
      editor.append(el("summary", "Настроить измерение"), typeWrap, modeWrap, goalWrap, targetWrap, unitWrap,
        button("Сохранить", async () => {
          await request("/habits/" + habit.id + "/tracking", "PUT", {
            version: habit.version, tracking_type: type.value, tracking_mode: mode.value,
            goal_type: goal.value, goal_target: target.value ? Number(target.value) : null,
            primary_unit: unit.value,
          });
          await refresh();
        }));
      if (habit.trackingType !== "boolean") {
        const amount = habit.records?.[day]?.primary_value || 0;
        card.append(el("p", "Сегодня · " + amount + (habit.unit ? " " + habit.unit : "")));
        const [wrap, value] = input("Значение", "number");
        value.min = 1;
        value.max = 100000;
        card.append(wrap, button(habit.trackingMode === "daily_accumulator" ? "Добавить" : "Записать", async () => {
          if (!value.value || !value.checkValidity()) { value.reportValidity(); return; }
          await request("/habits/" + habit.id + "/values/" + day, "PUT", {
            value: Number(value.value), add: habit.trackingMode === "daily_accumulator",
          });
          await refresh();
        }));
      }
      card.append(editor);
      panel.append(card);
    }
  }

  let loadVersion = 0;
  async function refresh() {
    const version = ++loadVersion;
    for (const url of objectURLs) URL.revokeObjectURL(url);
    objectURLs = [];
    panel.replaceChildren();
    message("Загрузка…");
    try {
      if (view === "plan") await showPlan();
      else if (view === "habits") await showHabits();
      else {
        const data = await request("/workspace");
        if (version !== loadVersion) return;
        if (view === "inbox") showInbox(data);
        else if (view === "settings") showSettings(data);
        else showRecords(data, view);
      }
      if (version === loadVersion) {
        planMotion.enter(panel, { y: 6 });
        message("");
      }
    } catch (error) {
      if (version !== loadVersion) return;
      message(error.status === 404 ? "Ассистент пока недоступен." : error.message);
      panel.append(button("Повторить", refresh));
      planMotion.enter(panel, { y: 4 });
    }
  }

  links.forEach(link => {
    link.onclick = () => {
      view = link.dataset.view;
      links.forEach(item => item.setAttribute("aria-pressed", String(item === link)));
      refresh();
    };
  });
  refresh();
})();
