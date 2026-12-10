"use strict";

window.planDate = (date) =>
  [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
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
async function loadTasks() {
  const current = ++generation;
  try {
    const tasks = await window.planRequest("/api/tasks");
    if (current !== generation) return;
    // A save may finish while this snapshot is in transit.
    const snapshot = new Map(tasks.map((task) => [task.id, task]));
    for (const local of planTasks) {
      if (local.version > (snapshot.get(local.id)?.version || 0))
        snapshot.set(local.id, local);
    }
    window.planTasks = Array.from(snapshot.values());
    status("");
    notifyTasks();
  } catch (error) {
    if (current === generation) status(error.message, loadTasks);
  }
}

function notifyTasks() {
  document.dispatchEvent(new Event("tasks-loaded"));
  drawTasks();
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
  const { id, version, completedAt, ...fields } = task;
  return fields;
}

function selectedProject() {
  return (
    document.querySelector(".project-filter[aria-pressed=true]")?.dataset
      .project || "Входящие"
  );
}

function drawTasks() {
  const list = document.querySelector("[data-added-tasks]");
  if (!list) return;
  list.replaceChildren();
  document
    .querySelectorAll("[data-home-block-added]")
    .forEach((row) => row.remove());
  const home = document.querySelector("[data-home-tasks]");
  const calendar = document.querySelector("[data-calendar-grid]");
  const tasks = planTasks.filter((task) => {
    if (home)
      return (task.date || planDate(new Date())) === window.homeSelectedDate;
    if (calendar) return task.date === window.calendarSelectedDate;
    return (task.project || "Входящие") === selectedProject();
  });
  for (const task of tasks) {
    const row = document.createElement("div");
    row.className = "live-task";
    row.dataset.completed = String(task.completed);
    const check = document.createElement("button");
    check.type = "button";
    check.className = "live-check";
    check.setAttribute("role", "checkbox");
    check.setAttribute("aria-label", "Выполнено — " + task.text);
    check.setAttribute("aria-checked", String(task.completed));
    check.textContent = task.completed ? "✓" : "";
    check.onclick = async () => {
      check.disabled = true;
      try {
        await persist(task.id, task.version, {
          ...editable(task),
          completed: !task.completed,
        });
      } catch (error) {
        check.disabled = false;
        failure(error);
      }
    };
    const open = document.createElement("button");
    open.className = "live-open";
    open.textContent = task.text;
    const meta = document.createElement("small");
    meta.textContent = [task.time, task.project || "Входящие"]
      .filter(Boolean)
      .join(" · ");
    open.append(meta);
    open.onclick = () => editTask(task);
    row.append(check, open);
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
  if (empty) empty.hidden = tasks.length > 0;
}

function editTask(task) {
  const dialog = document.createElement("dialog");
  dialog.className = "live-editor";
  dialog.innerHTML = `<form><h2>Задача</h2>
    <label>Название<input name="text" required maxlength="1000"></label>
    <label>Описание<textarea name="description" rows="3" maxlength="8000"></textarea></label>
    <label>Проект<select name="project"></select></label>
    <label>Дата<input name="date" type="date"></label>
    <div class="clock-row"><label>С<input name="time" type="time"></label>
    <label>До<input name="timeEnd" type="time"></label></div>
    <p role="status"></p><footer><button type="button">Отменить</button>
    <button type="submit">Сохранить</button></footer></form>`;
  const form = dialog.querySelector("form");
  form.elements.project.replaceChildren(
    ...Array.from(composer.elements.project.options, (opt) =>
      opt.cloneNode(true),
    ),
  );
  for (const field of [
    "text",
    "description",
    "project",
    "date",
    "time",
    "timeEnd",
  ])
    form.elements[field].value = task[field];
  const submit = form.querySelector("[type=submit]");
  form.querySelector("[type=button]").onclick = () => dialog.close();
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    try {
      await persist(task.id, task.version, {
        ...editable(task),
        ...Object.fromEntries(new FormData(form)),
      });
      dialog.close();
    } catch (error) {
      form.querySelector("[role=status]").textContent = error.message;
      submit.disabled = false;
      if (error.status === 409) await loadTasks();
    }
  };
  document.body.append(dialog);
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  dialog.showModal();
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
    date:
      fields.date.value ||
      window.calendarSelectedDate ||
      (document.querySelector("[data-home-tasks]")
        ? window.homeSelectedDate
        : ""),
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
    if (document.querySelector(".project-filter"))
      fields.project.value =
        selectedProject() === "Входящие" ? "" : selectedProject();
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
  if (event.target.closest("[data-project-heading-toggle]")) {
    document.dispatchEvent(
      new CustomEvent("task-edit-menu", {
        detail: {
          field: "project",
          value: selectedProject() === "Входящие" ? "" : selectedProject(),
          apply(value) {
            Array.from(document.querySelectorAll(".project-filter"))
              .find((item) => item.dataset.project === (value || "Входящие"))
              ?.click();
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
