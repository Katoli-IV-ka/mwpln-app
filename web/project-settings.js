"use strict";

function selectProject(id) {
  filterId = id;
  const project = selectedProject();
  filterId = project?.id;
  const heading = document.querySelector("[data-project-heading]");
  heading.hidden = !project;
  document.querySelector("[data-project-tasks]").setAttribute(
    "aria-label", project ? "Задачи проекта " + project.name : "Задачи проектов",
  );
  if (project) {
    composer.elements.project.value = projectValue(project);
    heading.querySelector("strong").textContent = project.name;
  }
  document.querySelectorAll(".project-filter").forEach((button) =>
    button.setAttribute("aria-pressed", String(button.dataset.project === filterId)),
  );
  document.dispatchEvent(new Event("project-selection-change"));
}

(() => {
  const add = document.querySelector("[data-project-add]");
  const trigger = document.querySelector("[data-project-settings]");
  const panel = document.querySelector("[data-project-settings-panel]");
  const list = panel.querySelector("[data-project-settings-list]");
  const close = panel.querySelector("[data-settings-close]");
  const form = document.querySelector("[data-project-form]");
  const fields = form.elements;
  const error = form.querySelector(".project-error");
  const remove = form.querySelector("[data-project-delete]");
  const picker = form.querySelector("details");
  const summary = picker.querySelector("summary");
  const colors = picker.querySelector(".project-color-list");
  let editing;
  let version;
  let showSettings = new URLSearchParams(location.search).get("settings") === "1";
  add.disabled = trigger.disabled = true;

  function renderList() {
    const counts = projectCounts();
    planMotion.rows(list, "[data-settings-project]", row => row.dataset.settingsProject, () => list.replaceChildren(
      ...projects.map((project) => {
        const row = document.createElement("div");
        row.className = "project-settings-row";
        row.dataset.settingsProject = project.id;
        const count = counts.get(projectValue(project)) || 0;
        const select = projectRow(project, project.hidden ? "Скрыт" : count);
        select.disabled = !!project.hidden;
        select.className = "project-settings-select";
        select.setAttribute(
          "aria-label",
          project.hidden ? project.name + ", скрыт"
            : "Показать задачи проекта " + project.name + ", задач: " + count,
        );
        select.onclick = () => {
          closePanel(false);
          selectProject(project.id);
          document.querySelector("[data-project-heading-toggle]").focus();
        };
        const edit = document.createElement("button");
        edit.type = "button";
        edit.className = "project-settings-edit";
        edit.setAttribute("aria-label", "Редактировать проект " + project.name);
        edit.innerHTML =
          '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 16.5l3.2-.7L16 6.5 13.5 4 4.2 13.3l-.7 3.2zM12.5 5l2.5 2.5"/></svg>';
        edit.onclick = () => openForm(project);
        row.append(select, edit);
        return row;
      }),
    ));
  }

  document.addEventListener("projects-loaded", () => {
    add.disabled = trigger.disabled = false;
    if (showSettings) {
      showSettings = false;
      openPanel();
    }
    const legend = document.querySelector(".chart-legend");
    let index = 0;
    legend.replaceChildren(
      ...visibleProjects().map((project) => {
        const button = projectRow(
          project,
          project.excludeStats ? "не в статистике" : "—",
        );
        button.className = "project-filter";
        button.dataset.project = project.id;
        button.title = project.description || project.name;
        button.style.setProperty("--project-color", project.color);
        if (!project.excludeStats)
          button.lastElementChild.dataset.share = index++;
        button.onclick = () => selectProject(project.id);
        return button;
      }),
    );
    const draft = composer.elements.project.value;
    selectProject(filterId);
    if (composer.elements.task.value) {
      composer.elements.project.value = draft;
      document.dispatchEvent(new Event("project-selection-change"));
    }
  });
  document.addEventListener("tasks-loaded", () => {
    if (!panel.hidden) renderList();
  });
  function openPanel(focus = close) {
    renderList();
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    focus.focus({ preventScroll: true });
    panel.querySelector(".project-settings-dialog").scrollTop = 0;
  }
  function closePanel(restoreFocus = true) {
    panel.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    if (restoreFocus) trigger.focus();
  }
  trigger.onclick = () => openPanel();
  close.onclick = () => closePanel();
  panel.onclick = (event) => {
    if (event.target === panel) close.click();
  };

  function setColor(color) {
    for (const option of colors.children) {
      option.setAttribute(
        "aria-selected",
        String(option.dataset.colorValue === color),
      );
      if (option.dataset.colorValue === color) {
        fields.color.value = color;
        summary
          .querySelector("[data-color-dot]")
          .style.setProperty("--swatch", color);
        summary.querySelector("#project-color-selected").textContent =
          option.textContent.trim();
      }
    }
    picker.open = false;
  }
  function positionColors() {
    if (!picker.open) return;
    const rect = summary.getBoundingClientRect();
    const bounds = form.getBoundingClientRect();
    const above = rect.top - bounds.top - 12;
    const below = bounds.bottom - rect.bottom - 12;
    const down = below >= Math.min(160, above);
    // Two borders, 4px of padding on each side and up to five full rows.
    const available = Math.min(160, down ? below : above);
    const height = Math.max(40, 10 + 30 * Math.floor((available - 10) / 30));
    Object.assign(colors.style, {
      left: rect.left + "px",
      width: rect.width + "px",
      maxHeight: height + "px",
      top: (down ? rect.bottom + 4 : rect.top - 4 - height) + "px",
    });
  }
  picker.ontoggle = () => {
    positionColors();
    if (picker.open) {
      const active = colors.querySelector('[aria-selected="true"]');
      colors.scrollTop = active.offsetTop - 4;
    }
  };
  new ResizeObserver(positionColors).observe(form);
  form.querySelector(".project-add-content").onscroll = positionColors;
  colors.onclick = (event) => {
    const option = event.target.closest("[data-color-value]");
    if (!option) return;
    setColor(option.dataset.colorValue);
    summary.focus({ preventScroll: true });
  };
  function resizeDescription() {
    const field = fields.description;
    field.style.height = "32px";
    field.style.height = Math.min(field.scrollHeight, 120) + "px";
    field.style.overflowY = field.scrollHeight > 120 ? "auto" : "hidden";
  }
  fields.description.oninput = resizeDescription;
  function openForm(project) {
    editing = project;
    version = projectVersion;
    closePanel(false);
    form.reset();
    fields.name.value = project?.name || "";
    fields.description.value = project?.description || "";
    fields.excludeStats.checked = !!project?.excludeStats;
    fields.hideProject.checked = !!project?.hidden;
    setColor(project?.color || "#c97052");
    remove.hidden = !project || project.id === "inbox";
    const heading = form.querySelector("h2");
    heading.textContent = project
      ? "Редактировать проект"
      : "Новый проект";
    form.querySelector("[type=submit]").textContent = project
      ? "Сохранить"
      : "Добавить проект";
    error.hidden = true;
    form.hidden = false;
    resizeDescription();
    if (project) heading.focus({ preventScroll: true });
    else fields.name.focus();
  }
  function dismiss() {
    if (form.inert) return;
    picker.open = false;
    form.hidden = true;
    openPanel(editing ? close : add);
  }
  add.onclick = () => openForm(null);
  form.querySelector("[data-project-cancel]").onclick = dismiss;
  form.onclick = (event) => {
    if (picker.open && !picker.contains(event.target)) picker.open = false;
    else if (event.target === form) dismiss();
  };
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (picker.open) {
      picker.open = false;
      summary.focus();
    } else if (!form.hidden) dismiss();
    else if (!panel.hidden) close.click();
  });

  async function save(deleting) {
    if (form.inert || (deleting && (!editing || editing.id === "inbox"))) return;
    const project = {
      name: fields.name.value.trim(),
      description: fields.description.value.trim(),
      color: fields.color.value,
      excludeStats: fields.excludeStats.checked,
      hidden: fields.hideProject.checked,
    };
    if (!deleting && !project.name) {
      fields.name.focus();
      return;
    }
    form.inert = true;
    try {
      const data = await planRequest(
        "/api/projects" + (editing ? "/" + editing.id : ""),
        {
          method: deleting ? "DELETE" : editing ? "PUT" : "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Project-Version": String(version),
          },
          body: deleting ? undefined : JSON.stringify(project),
        },
      );
      applySnapshot(data, editing ? undefined : data.projects.at(-1).id);
      form.inert = false;
      dismiss();
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      form.inert = false;
      if (err.status === 409) loadTasks();
    }
  }
  form.onsubmit = (event) => {
    event.preventDefault();
    save(false);
  };
  remove.onclick = () => {
    if (!editing || editing.id === "inbox") return;
    if (
      confirm(
        "Удалить проект «" +
          editing.name +
          "»? Его задачи будут перемещены в «" +
          projects[0].name +
          "».",
      )
    )
      save(true);
  };
})();
