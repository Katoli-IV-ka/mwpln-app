(() => {
  const request = assistantJSON;
  const get = selector => document.querySelector(selector);
  const sourceForm = get("[data-notion-form]");
  const source = sourceForm.elements;
  const mappingForm = get("[data-notion-mapping]");
  const fields = mappingForm.elements;
  const done = get("[data-notion-done]");
  const exportRow = get("[data-notion-export]");
  const botSection = get("[data-bot-settings]");
  const notionSection = get("[data-notion-settings]");
  const syncForm = get("[data-notion-sync]");
  const preview = get("[data-sync-preview]");
  const links = get("[data-project-links]");
  const linkList = get("[data-project-links-list]");
  const feedback = get("[data-settings-feedback]");
  const notionFeedback = get("[data-notion-feedback]");
  let state;
  let loaded;

  const origin = new URLSearchParams(location.search).get("from");
  if (["home", "calendar", "projects", "habits"].includes(origin)) {
    get(".settings-back").href = "/" + origin + ".html";
  }

  function message(target, value) {
    target.textContent = value;
    target.hidden = !value;
  }

  function submit(form, status, save) {
    form.addEventListener("submit", async event => {
      event.preventDefault();
      message(status, "");
      form.inert = true;
      try {
        await save();
      } catch (error) {
        message(status, error.message);
      } finally {
        form.inert = false;
      }
    });
  }

  function button(text, action) {
    const control = document.createElement("button");
    control.type = "button";
    control.className = "project-settings-close";
    control.textContent = text;
    control.onclick = async () => {
      control.disabled = true;
      message(notionFeedback, "");
      try {
        await action();
      } catch (error) {
        message(notionFeedback, error.message);
      } finally {
        control.disabled = false;
      }
    };
    return control;
  }

  async function refresh() {
    state = await request("/settings");
    botSection.hidden = notionSection.hidden = false;
    for (const control of botSection.querySelectorAll('input[type="checkbox"]')) {
      control.checked = state.features.includes(control.name);
    }
    get("[data-timezone-form]").elements.timezone.value = state.timezone;
    const { notion } = state;
    source.database.value = notion.database || "";
    source.token.value = "";
    source.token.required = !notion.token_saved;
    source.token.placeholder = notion.token_saved ? "Оставь пустым, чтобы сохранить текущий токен" : "";
    get("[data-notion-status]").textContent = notion.connected
      ? "Подключён" + (notion.last_synced ? " · " + new Date(notion.last_synced).toLocaleString("ru-RU") : "")
      : "Не подключён";
    get("[data-notion-connected]").hidden = !notion.connected;
    links.hidden = !notion.mappings.some(field => field.role === "project");
    links.open = false;
    mappingForm.hidden = preview.hidden = true;
    loaded = null;
  }

  for (const control of botSection.querySelectorAll('input[type="checkbox"]')) {
    control.onchange = async () => {
      control.disabled = true;
      message(feedback, "");
      try {
        await request("/features/" + control.name, "PUT", { enabled: control.checked });
      } catch (error) {
        control.checked = !control.checked;
        message(feedback, error.message);
      } finally {
        control.disabled = false;
      }
    };
  }

  const timezoneForm = get("[data-timezone-form]");
  timezoneForm.elements.timezone.addEventListener("focus", async () => {
    const list = get("#settings-timezones");
    if (list.options.length) return;
    try {
      const zones = await request("/settings/timezones");
      list.replaceChildren(...zones.map(zone => new Option(zone, zone)));
    } catch (error) {
      message(feedback, error.message);
    }
  });
  submit(timezoneForm, feedback, async () => {
    await request("/settings/timezone", "PUT", { timezone: timezoneForm.elements.timezone.value });
    message(feedback, "Часовой пояс сохранён");
  });

  function sourcePayload() {
    return { database: source.database.value.trim(), token: source.token.value.trim() || null };
  }

  function renderStatus(selected = []) {
    const status = loaded.fields.find(field => field.name === fields.status.value);
    done.hidden = !status || status.type === "checkbox";
    done.querySelectorAll("label").forEach(label => label.remove());
    if (done.hidden) return;
    for (const option of status.options) {
      const label = document.createElement("label");
      label.className = "project-check";
      label.append(option);
      const check = document.createElement("input");
      check.type = "checkbox";
      check.name = "done_values";
      check.value = option;
      check.checked = selected.includes(option);
      label.append(check);
      done.append(label);
    }
  }

  sourceForm.addEventListener("input", () => {
    loaded = null;
    mappingForm.hidden = true;
  });
  submit(sourceForm, notionFeedback, async () => {
    loaded = await request("/settings/notion/schema", "POST", sourcePayload());
    const same = state.notion.database === loaded.database;
    const saved = new Map((same ? state.notion.mappings : []).map(field => [field.role, field]));
    const roles = { title: ["title"], status: ["checkbox", "status", "select"], date: ["date"],
      project: ["relation"], description: ["rich_text"] };
    for (const [role, types] of Object.entries(roles)) {
      const candidates = loaded.fields.filter(field =>
        types.includes(field.type) && (role !== "project" || field.relation_is_external));
      const optional = role !== "title" && role !== "status";
      fields[role].replaceChildren(...[
        ...(optional || !candidates.length ? [new Option(optional ? "Пропустить" : "Нет подходящего поля", "")] : []),
        ...candidates.map(field => new Option(field.name, field.name)),
      ]);
      const previous = saved.get(role)?.field_name;
      if (candidates.some(field => field.name === previous)) fields[role].value = previous;
    }
    renderStatus(saved.get("status")?.extra_config.done_values);
    exportRow.hidden = same;
    fields.export_existing.checked = false;
    mappingForm.hidden = false;
    planMotion.enter(mappingForm, { y: 4 });
  });
  fields.status.onchange = () => renderStatus();
  submit(mappingForm, notionFeedback, async () => {
    if (!loaded) return;
    const changedDatabase = state.notion.database && state.notion.database !== loaded.database;
    if (changedDatabase && !confirm("Переключиться на другую базу Notion? Задачи приложения сохранятся, а ссылки на страницы прежней базы будут отсоединены.")) return;
    await request("/settings/notion", "PUT", {
      ...sourcePayload(),
      title: fields.title.value, status: fields.status.value,
      date: fields.date.value || null, project: fields.project.value || null,
      description: fields.description.value || null, export_existing: fields.export_existing.checked,
      done_values: new FormData(mappingForm).getAll("done_values"),
    });
    await refresh();
    message(notionFeedback, "Подключение сохранено");
  });

  async function renderLinks() {
    const result = await request("/settings/notion/projects");
    const current = new Map(result.links.map(link => [link.project_id, link.notion_project_page_id]));
    linkList.replaceChildren();
    for (const project of result.projects) {
      const label = document.createElement("label");
      const select = document.createElement("select");
      select.append(new Option("Без связи", ""), ...result.pages.map(page => new Option(page.title, page.id)));
      select.value = current.get(project.id) || "";
      label.append(project.name, select);
      linkList.append(label, button("Сохранить связь", async () => {
        await request(`/settings/notion/projects/${result.config_id}/${project.id}`, "PUT", { page_id: select.value || null });
        message(notionFeedback, "Связь сохранена");
      }));
    }
    if (!result.projects.length) linkList.textContent = "Проектов пока нет";
  }

  links.ontoggle = async () => {
    if (!links.open) return;
    linkList.textContent = "Загрузка…";
    try {
      await renderLinks();
    } catch (error) {
      linkList.textContent = error.message;
    }
  };

  syncForm.elements.mode.onchange = () => { preview.hidden = true; };
  submit(syncForm, notionFeedback, async () => {
    preview.hidden = true;
    const mode = syncForm.elements.mode.value;
    const path = "/settings/notion/sync/" + mode;
    const { create_count, update_count, archive_count } = await request(path);
    const counts = { create_count, update_count, archive_count };
    const summary = document.createElement("p");
    summary.textContent = `Создание — ${create_count}, обновление — ${update_count}, архивирование — ${archive_count}.`;
    if (archive_count) summary.textContent += mode === "telegram" ? " Архивирование в Notion." : " Архивирование в приложении и боте.";
    preview.replaceChildren(summary, button("Синхронизировать", async () => {
      await request(path, "POST", counts);
      await refresh();
      message(notionFeedback, "Синхронизация завершена");
    }));
    preview.hidden = false;
  });

  get("[data-notion-disconnect]").onclick = async event => {
    if (!confirm("Отключить Notion? Задачи останутся в приложении и боте.")) return;
    const control = event.currentTarget;
    control.disabled = true;
    try {
      await request("/settings/notion", "DELETE");
      await refresh();
      message(notionFeedback, "Notion отключён");
    } catch (error) {
      message(notionFeedback, error.message);
    } finally {
      control.disabled = false;
    }
  };

  refresh().catch(error => message(feedback, error.status === 404
    ? "Настройки бота и Notion доступны, когда подключён режим Telegram-бота." : error.message));
})();
