"use strict";

const today = new Date();
const weekStart = new Date(today);
weekStart.setDate(today.getDate() - 6);
window.planRange = [planDate(weekStart), planDate(today)];
window.homeSelectedDate = planDate(today);
window.planTasks = [];

const composer = document.querySelector("[data-task-composer]");
const statusBox = document.createElement("div");
statusBox.className = "save-status";
statusBox.setAttribute("role", "status");
statusBox.hidden = true;
document.body.append(statusBox);

function status(message, retry) {
  statusBox.textContent = message;
  statusBox.hidden = !message;
  if (retry) {
    const button = document.createElement("button");
    button.textContent = "Повторить";
    button.onclick = retry;
    statusBox.append(" ", button);
  }
}

let generation = 0;
const openTasks = new Set();
const pendingTaskUpdates = new Map();
const deletedTaskIds = new Set();
let showCompletedTasks = false;
let projectVersion = -1;
let projects = [];
let filterId = "design";
const projectPage = !!document.querySelector("[data-project-settings]");
if (projectPage) {
  const completedToggle = document.createElement("button");
  completedToggle.type = "button";
  completedToggle.className = "completed-tasks-toggle";
  completedToggle.textContent = "Сделанные";
  completedToggle.setAttribute("aria-pressed", "false");
  completedToggle.onclick = () => {
    showCompletedTasks = !showCompletedTasks;
    completedToggle.setAttribute("aria-pressed", String(showCompletedTasks));
    drawTasks();
  };
  document.querySelector("[data-project-heading]").append(completedToggle);
}
const pickerToggle = composer.querySelector("[data-composer-project-toggle]");
pickerToggle.disabled = true;

function projectValue(project) {
  return project.id === "inbox" ? "" : project.name;
}

function visibleProjects() {
  return projects.filter((project) => !project.hidden);
}

function selectedProject() {
  const available = visibleProjects();
  return available.find((project) => project.id === filterId) || available[0];
}

function projectRow(project, count) {
  const button = document.createElement("button");
  button.type = "button";
  const dot = document.createElement("i");
  dot.style.backgroundColor = project.color;
  const label = document.createElement("span");
  label.textContent = project.name;
  const amount = document.createElement("strong");
  amount.textContent = count;
  button.append(dot, label, amount);
  return button;
}

function projectCounts() {
  const counts = new Map();
  for (const task of planTasks)
    counts.set(task.project, (counts.get(task.project) || 0) + 1);
  return counts;
}

function applySnapshot(data, selectId) {
  if (data.version < projectVersion) return;
  const select = composer.elements.project;
  const previous = projects.find((p) => projectValue(p) === select.value);
  projects = data.projects;
  projectVersion = data.version;
  if (selectId) filterId = selectId;
  if (projectPage) filterId = selectedProject()?.id;
  const available = visibleProjects();
  const chosen = selectId || (!previous && projectPage)
    ? selectedProject()
    : available.find((project) => project.id === previous?.id);
  const options = available.map(
    (project) => new Option(project.name, projectValue(project), false, project === chosen),
  );
  if (!available.some((project) => project.id === "inbox")) {
    options.unshift(new Option(projects.find((project) => project.id === "inbox")?.name || "Входящие", ""));
  }
  select.replaceChildren(...options);
  select.value = chosen ? projectValue(chosen) : "";
  pickerToggle.disabled = false;
  // Preserve any task that finished saving after the snapshot was taken.
  const snapshot = new Map(data.tasks.map((task) => [task.id, task]));
  for (const local of planTasks) {
    if (local.version > (snapshot.get(local.id)?.version || 0))
      snapshot.set(local.id, local);
  }
  window.planTasks = Array.from(snapshot.values()).filter((task) => !deletedTaskIds.has(task.id));
  document.dispatchEvent(new Event("projects-loaded"));
  status("");
  notifyTasks();
}

async function loadTasks() {
  const current = ++generation;
  try {
    const data = await window.planRequest("/api/projects");
    if (current === generation) applySnapshot(data);
  } catch (error) {
    if (current === generation) status(error.message, loadTasks);
  }
}

function notifyTasks(removed) {
  document.dispatchEvent(new Event("tasks-loaded"));
  drawTasks(removed);
}

async function persist(id, version, values) {
  const result = await window.planRequest("/api/tasks/" + id, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      "X-Task-Version": String(version),
    },
    body: JSON.stringify(values),
  });
  const index = planTasks.findIndex((task) => task.id === id);
  if (index < 0) planTasks.unshift(result);
  else if (result.version >= planTasks[index].version)
    planTasks[index] = result;
  notifyTasks();
  status("");
}

function failure(error) {
  status(error.message, error.status === 409 ? loadTasks : null);
}

function editable(task) {
  const { id, version, completedAt, dayOrder, ...fields } = task;
  return fields;
}

function drawTasks(removed) {
  const list = document.querySelector("[data-added-tasks]");
  if (!list) return;
  const root = list.closest("[data-home-tasks]") || list;
  planMotion.rows(root, "[data-task-row-id]", row => row.dataset.taskRowId,
    () => renderTasks(list), { removed: typeof removed === "string" ? removed : null });
}

function renderTasks(list) {
  list.replaceChildren();
  document
    .querySelectorAll("[data-home-block-added]")
    .forEach((row) => row.remove());
  const home = document.querySelector("[data-home-tasks]");
  const calendar = document.querySelector("[data-calendar-grid]");
  const project = home || calendar ? null : selectedProject();
  const tasks = planTasks.filter((task) => {
    if (home)
      return task.date === window.homeSelectedDate;
    if (calendar) return task.date === window.calendarSelectedDate;
    return (
      project && task.project === projectValue(project) &&
      task.completed === showCompletedTasks
    );
  });
  if (home) tasks.sort((a, b) => (a.dayOrder ?? Infinity) - (b.dayOrder ?? Infinity));
  for (const task of tasks) {
    const row = document.createElement("details");
    row.className = "task-disclosure live-task";
    row.dataset.taskRowId = task.id;
    if (home) row.dataset.dayTask = task.id;
    row.dataset.completed = String(task.completed);
    row.open = openTasks.has(task.id);
    row.addEventListener("toggle", () => {
      if (row.open) openTasks.add(task.id);
      else openTasks.delete(task.id);
      if (!row.open) closeEditor();
    });
    const summary = document.createElement("summary");
    const indicator = document.createElementNS(
      "http://www.w3.org/2000/svg",
      "svg",
    );
    indicator.setAttribute("viewBox", "0 0 16 8");
    indicator.setAttribute("aria-hidden", "true");
    indicator.classList.add("task-chevron");
    indicator.innerHTML =
      '<path class="indicator-closed" d="M1 4H15"/><path class="indicator-open" d="M1.5 1.5L8 6.5L14.5 1.5"/>';
    const title = document.createElement("span");
    title.className = "task-title";
    title.textContent = task.text;
    const check = document.createElement("button");
    check.type = "button";
    check.className = "task-check";
    check.setAttribute("role", "checkbox");
    check.setAttribute("aria-label", "Выполнено — " + task.text);
    check.setAttribute("aria-checked", String(task.completed));
    check.innerHTML =
      '<svg aria-hidden="true" viewBox="0 0 12 12"><path d="M10 3L4.5 8.5L2 6"/></svg>';
    check.onclick = (event) => {
      event.preventDefault();
      event.stopPropagation();
      updateTask(task.id, { completed: !task.completed });
    };
    summary.append(indicator, title, check);
    const detail = document.createElement("div");
    detail.className = "task-details";
    const description = document.createElement("p");
    description.className = "task-description-text";
    description.textContent = task.description;
    description.hidden = !task.description;
    const editor = document.createElement("form");
    editor.className = "task-inline-editor";
    editor.hidden = true;
    const titleInput = document.createElement("input");
    titleInput.className = "task-title-input";
    titleInput.setAttribute("aria-label", "Название задачи");
    titleInput.required = true;
    titleInput.maxLength = 1000;
    const descriptionInput = document.createElement("textarea");
    descriptionInput.className = "task-description-control";
    descriptionInput.placeholder = "Добавить описание";
    descriptionInput.setAttribute("aria-label", "Описание задачи");
    descriptionInput.rows = 2;
    descriptionInput.maxLength = 8000;
    const saveEdit = document.createElement("button");
    saveEdit.type = "submit";
    saveEdit.textContent = "Сохранить";
    const cancelEdit = document.createElement("button");
    cancelEdit.type = "button";
    cancelEdit.textContent = "Отменить";
    editor.append(titleInput, descriptionInput);
    const editorActions = document.createElement("div");
    editorActions.className = "task-inline-actions";
    editorActions.append(cancelEdit, saveEdit);
    editor.append(editorActions);
    function closeEditor() {
      editor.hidden = true;
      description.hidden = !task.description;
      editButton.setAttribute("aria-expanded", "false");
    }
    cancelEdit.onclick = () => {
      closeEditor();
      editButton.focus();
    };
    editor.onsubmit = async event => {
      event.preventDefault();
      if (saveEdit.disabled) return;
      const text = titleInput.value.trim();
      const description = descriptionInput.value.trim();
      if (!text) {
        titleInput.setCustomValidity("Введите название задачи");
        titleInput.reportValidity();
        return;
      }
      saveEdit.disabled = true;
      try {
        if (await updateTask(task.id, { text, description })) {
          document.querySelector('[data-task-row-id="' + task.id + '"] .task-edit-text')?.focus({ preventScroll: true });
        }
      } finally {
        saveEdit.disabled = false;
      }
    };
    titleInput.oninput = () => titleInput.setCustomValidity("");
    const meta = document.createElement("div");
    meta.className = "task-details-meta";
    const dateButton = document.createElement("button");
    dateButton.type = "button";
    dateButton.dataset.taskEdit = "date";
    dateButton.textContent =
      formatTaskDate(task.date) +
      (task.time
        ? " " + task.time + (task.timeEnd ? "–" + task.timeEnd : "")
        : "");
    const projectButton = document.createElement("button");
    projectButton.type = "button";
    projectButton.dataset.taskEdit = "project";
    const project = projects.find((p) => projectValue(p) === task.project);
    projectButton.textContent = project?.name || task.project || "Входящие";
    if (project) check.style.setProperty("--check-color", project.color);
    for (const [button, field] of [
      [dateButton, "date"],
      [projectButton, "project"],
    ]) {
      button.onclick = () =>
        document.dispatchEvent(
          new CustomEvent("task-edit-menu", {
            detail: {
              field,
              trigger: button,
              value: task[field] || "",
              time: task.time,
              timeEnd: task.timeEnd,
              apply(value, time, timeEnd) {
                updateTask(
                  task.id,
                  field === "date"
                    ? { date: value, time: time || "", timeEnd: timeEnd || "" }
                    : { project: value },
                );
              },
            },
          }),
        );
    }
    const attributes = document.createElement("div");
    attributes.className = "task-meta-group";
    attributes.append(dateButton, document.createTextNode(" · "), projectButton);
    meta.append(attributes);
    const editButton = document.createElement("button");
    editButton.type = "button";
    editButton.className = "task-edit-text";
    editButton.textContent = "Ред.";
    editButton.setAttribute("aria-label", "Редактировать задачу");
    editButton.setAttribute("aria-expanded", "false");
    editButton.onclick = () => {
      if (!editor.hidden) {
        closeEditor();
        return;
      }
      titleInput.setCustomValidity("");
      titleInput.value = task.text;
      descriptionInput.value = task.description || "";
      description.hidden = true;
      editor.hidden = false;
      editButton.setAttribute("aria-expanded", "true");
      titleInput.focus({ preventScroll: true });
    };
    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "task-delete";
    deleteButton.textContent = "Удалить";
    deleteButton.setAttribute("aria-label", "Удалить задачу «" + task.text + "»");
    deleteButton.onclick = () => {
      deleteButton.disabled = true;
      deleteTask(task.id).finally(() => { deleteButton.disabled = false; });
    };
    if (window.planAssistantAvailable && planAssistantAvailable.ai) {
      const step = document.createElement("button");
      step.type = "button";
      step.textContent = "Первый шаг";
      const suggestion = document.createElement("p");
      suggestion.setAttribute("role", "status");
      suggestion.hidden = true;
      step.onclick = async () => {
        step.disabled = true;
        try {
          const result = await window.planRequest("/api/assistant/tasks/" + task.id + "/first-step", { method: "POST" });
          suggestion.textContent = result.step || "Попробуйте уточнить задачу.";
          suggestion.hidden = false;
        } catch (error) {
          suggestion.textContent = error.message;
          suggestion.hidden = false;
        } finally {
          step.disabled = false;
        }
      };
      attributes.append(step);
      detail.append(suggestion);
    }
    const actions = document.createElement("div");
    actions.className = "task-meta-group task-meta-actions";
    actions.append(editButton, deleteButton);
    meta.append(actions);
    detail.prepend(description, editor);
    detail.append(meta);
    row.append(summary, detail);
    const block =
      home &&
      Array.from(home.querySelectorAll("section")).find(
        (section) =>
          section.querySelector("h2")?.textContent.trim() === task.homeBlock,
      );
    if (block) row.dataset.homeBlockAdded = "";
    (block || list).append(row);
  }
  const empty = document.querySelector("[data-no-project-tasks]");
  if (empty) {
    empty.hidden = tasks.length > 0;
    if (projectPage && !project) empty.textContent = "Все проекты скрыты. Их можно вернуть в настройках.";
    else empty.textContent = showCompletedTasks
      ? "Сделанных задач в этом проекте пока нет."
      : "Активных задач в этом проекте пока нет.";
  }
}

function deleteTask(id) {
  const previous = pendingTaskUpdates.get(id) || Promise.resolve();
  const next = previous.catch(() => {}).then(async () => {
    const task = planTasks.find((item) => item.id === id);
    if (!task) return;
    try {
      await window.planRequest("/api/tasks/" + id, {
        method: "DELETE",
        headers: { "X-Task-Version": String(task.version) },
      });
      deletedTaskIds.add(id);
      window.planTasks = planTasks.filter((item) => item.id !== id);
      openTasks.delete(id);
      status("");
      notifyTasks(id);
    } catch (error) {
      failure(error);
      if (error.status === 409) await loadTasks();
    }
  });
  pendingTaskUpdates.set(id, next);
  next.finally(() => {
    if (pendingTaskUpdates.get(id) === next) pendingTaskUpdates.delete(id);
  });
  return next;
}

function updateTask(id, changes) {
  const previous = pendingTaskUpdates.get(id) || Promise.resolve();
  const next = previous
    .catch(() => {})
    .then(async () => {
      const task = planTasks.find((item) => item.id === id);
      if (!task) return false;
      try {
        await persist(id, task.version, { ...editable(task), ...changes });
        return true;
      } catch (error) {
        failure(error);
        if (error.status === 409) await loadTasks();
        return false;
      }
    });
  pendingTaskUpdates.set(id, next);
  next.finally(() => {
    if (pendingTaskUpdates.get(id) === next) pendingTaskUpdates.delete(id);
  });
  return next;
}

function defaultTaskDate() {
  if (document.querySelector("[data-home-tasks]"))
    return window.homeSelectedDate || planDate(new Date());
  return window.calendarSelectedDate || "";
}

function formatTaskDate(value) {
  if (!value) return "Дата";
  const [, month, day] = value.split("-").map(Number);
  const shortMonths = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
  return day + " " + shortMonths[month - 1];
}

let draftId;
let saving = false;
composer.elements.task.maxLength = 1000;
composer.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (saving || !composer.elements.task.value.trim()) return;
  const fields = composer.elements;
  const values = {
    text: fields.task.value.trim(),
    project: fields.project.value,
    date: fields.date.value || defaultTaskDate(),
    time: fields.time.value,
    timeEnd: fields.timeEnd.value,
    homeBlock: composer.dataset.homeBlock || "",
  };
  draftId ||= crypto.randomUUID();
  saving = true;
  composer.inert = true;
  try {
    await persist(draftId, 0, values);
    draftId = null;
    composer.reset();
    if (projectPage && selectedProject())
      fields.project.value = projectValue(selectedProject());
    delete composer.dataset.homeBlock;
    fields.task.dispatchEvent(new Event("input", { bubbles: true }));
  } catch (error) {
    failure(error);
    if (error.status === 409) draftId = null;
  } finally {
    composer.inert = false;
    saving = false;
  }
});

document.addEventListener("click", (event) => {
  const add = event.target.closest('[aria-label="Добавить в блок"]');
  if (add) {
    composer.dataset.homeBlock = add
      .closest("section")
      .querySelector("h2")
      .textContent.trim();
    composer.elements.task.focus({ preventScroll: true });
  }
  if (
    selectedProject() &&
    event.target.closest("[data-project-heading-toggle]")
  ) {
    document.dispatchEvent(
      new CustomEvent("task-edit-menu", {
        detail: {
          field: "project",
          value: projectValue(selectedProject()),
          apply(value) {
            selectProject(visibleProjects().find((p) => projectValue(p) === value)?.id);
          },
        },
      }),
    );
  }
});
for (const name of [
  "calendar-date-change",
  "home-date-change",
  "project-selection-change",
]) {
  document.addEventListener(name, drawTasks);
}
document.addEventListener("DOMContentLoaded", loadTasks, { once: true });
window.addEventListener("pageshow", (event) => {
  if (event.persisted) loadTasks();
});

document.addEventListener("DOMContentLoaded", async () => {
  try {
    const capabilities = await window.planRequest("/api/assistant/capabilities");
    window.planAssistantAvailable = capabilities;
    if (capabilities.ai && !document.activeElement?.closest(".live-task")) drawTasks();
  } catch {
    // The planner is available when the assistant is turned off.
  }
});
window.addEventListener("focus", () => {
  if (window.planAssistantAvailable && !document.activeElement?.closest(".app-list,.task-composer")) loadTasks();
});
