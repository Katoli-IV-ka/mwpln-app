(() => {
  const root = document.querySelector("[data-home-tasks]");
  const list = root.querySelector("[data-added-tasks]");
  const groups = () => [list, ...root.querySelectorAll("[data-block-name]")];
  const groupName = group => group.dataset.blockName || "";
  const tasksIn = group => [...group.querySelectorAll(":scope > [data-day-task]")];
  let drag;
  let highlight;
  let frame;
  let saving = false;
  let ignoreClickUntil = 0;

  function clearHighlight() {
    if (!highlight) return;
    highlight.group.classList.remove("day-drop-target", "day-drop-at-end");
    highlight.before?.classList.remove("day-drop-before");
    highlight = null;
  }

  function targetAt(x, y) {
    const element = document.elementFromPoint(x, y);
    if (!element || !root.contains(element)) return null;
    const group = element.closest("[data-added-tasks], [data-block-name]");
    if (!group) return null;
    const before = tasksIn(group).find(row => {
      if (row === drag.row) return false;
      const bounds = row.getBoundingClientRect();
      return y < bounds.top + bounds.height / 2;
    });
    return { group, before };
  }

  function updateTarget() {
    const target = targetAt(drag.x, drag.y);
    if (target?.group === highlight?.group && target?.before === highlight?.before) return;
    clearHighlight();
    if (!target) return;
    target.group.classList.add("day-drop-target");
    if (target.before) target.before.classList.add("day-drop-before");
    else target.group.classList.add("day-drop-at-end");
    highlight = target;
  }

  function scrollNearEdge() {
    if (!drag?.active) return;
    const bounds = root.getBoundingClientRect();
    if (drag.x >= bounds.left && drag.x <= bounds.right) {
      const distance = 38;
      if (drag.y >= bounds.top - distance && drag.y < bounds.top + distance)
        root.scrollTop -= 8;
      else if (drag.y <= bounds.bottom + distance && drag.y > bounds.bottom - distance)
        root.scrollTop += 8;
      updateTarget();
    }
    frame = requestAnimationFrame(scrollNearEdge);
  }

  function clearDrag() {
    if (!drag) return;
    if (drag.active) ignoreClickUntil = performance.now() + 350;
    cancelAnimationFrame(frame);
    if (drag.handle.hasPointerCapture(drag.pointer))
      drag.handle.releasePointerCapture(drag.pointer);
    drag.row.classList.remove("day-task-dragging");
    root.classList.remove("day-order-active");
    clearHighlight();
    drag = null;
  }

  function nextTask(row) {
    return row.nextElementSibling?.matches("[data-day-task]") ? row.nextElementSibling : null;
  }

  async function move(row, target, day) {
    if (saving || !row.isConnected || !target.group.isConnected || day !== window.homeSelectedDate) return;
    const task = planTasks.find(task => task.id === row.dataset.dayTask);
    const before = target.before?.dataset.dayTask;
    if (!task || before === task.id) return;
    if (row.parentElement === target.group && (nextTask(row)?.dataset.dayTask || undefined) === before) return;
    const block = groupName(target.group);
    saving = true;
    try {
      const updated = await window.planRequest("/api/tasks/day-order", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ day, task_id: task.id, version: task.version, block, before }),
      });
      for (const item of updated) {
        const index = planTasks.findIndex(task => task.id === item.id);
        if (index >= 0 && planTasks[index].version <= item.version) planTasks[index] = item;
      }
      notifyTasks();
      root.querySelector('[data-day-task="' + task.id + '"] .day-task-handle')?.focus({ preventScroll: true });
      status("Порядок задач сохранён");
      setTimeout(() => {
        if (statusBox.textContent === "Порядок задач сохранён") status("");
      }, 1800);
    } catch (error) {
      failure(error);
    } finally {
      saving = false;
    }
  }

  root.addEventListener("pointerdown", event => {
    const handle = event.target.closest(".day-task-handle");
    if (!handle || !event.isPrimary || event.button !== 0 || saving) return;
    const row = handle.closest("[data-day-task]");
    drag = { row, handle, pointer: event.pointerId, day: window.homeSelectedDate,
      startX: event.clientX, startY: event.clientY, active: false };
  });

  document.addEventListener("pointermove", event => {
    if (!drag || event.pointerId !== drag.pointer) return;
    if (!drag.row.isConnected) { clearDrag(); return; }
    drag.x = event.clientX;
    drag.y = event.clientY;
    if (!drag.active) {
      if (Math.hypot(drag.x - drag.startX, drag.y - drag.startY) < 6) return;
      drag.active = true;
      drag.handle.setPointerCapture(event.pointerId);
      root.classList.add("day-order-active");
      drag.row.classList.add("day-task-dragging");
      frame = requestAnimationFrame(scrollNearEdge);
    }
    if (event.cancelable) event.preventDefault();
    updateTarget();
  }, { passive: false });

  document.addEventListener("pointerup", event => {
    if (!drag || event.pointerId !== drag.pointer) return;
    const { row, day, active } = drag;
    const target = active ? targetAt(event.clientX, event.clientY) : null;
    clearDrag();
    if (target) move(row, target, day);
  });
  document.addEventListener("pointercancel", event => {
    if (event.pointerId === drag?.pointer) clearDrag();
  });
  document.addEventListener("home-date-change", clearDrag);
  window.addEventListener("blur", clearDrag);
  root.addEventListener("contextmenu", event => {
    if (event.target.closest(".day-task-handle")) event.preventDefault();
  });

  const dialog = document.createElement("dialog");
  dialog.className = "day-move-dialog";
  dialog.setAttribute("aria-label", "Переместить задачу");
  dialog.innerHTML = '<form method="dialog"><h2>Переместить задачу</h2><label>Блок<select name="block"></select></label><div class="day-move-actions"><button type="button" data-move-up>Выше</button><button type="button" data-move-down>Ниже</button><button value="cancel">Отменить</button><button value="move">Перенести</button></div></form>';
  document.body.append(dialog);
  const select = dialog.querySelector("select");

  root.addEventListener("click", event => {
    const handle = event.target.closest(".day-task-handle");
    if (!handle) return;
    event.preventDefault();
    event.stopPropagation();
    if (saving || (event.detail !== 0 && performance.now() < ignoreClickUntil)) return;
    const row = handle.closest("[data-day-task]");
    const group = row.parentElement;
    const day = window.homeSelectedDate;
    const choices = groups();
    select.replaceChildren(...choices.map((target, index) =>
      new Option(groupName(target) || "Без блока", index, false, target === group)
    ));
    const above = row.previousElementSibling?.matches("[data-day-task]") ? row.previousElementSibling : null;
    const below = nextTask(row);
    const up = dialog.querySelector("[data-move-up]");
    const down = dialog.querySelector("[data-move-down]");
    up.disabled = !above;
    down.disabled = !below;
    up.onclick = () => { dialog.close(); move(row, { group, before: above }, day); };
    down.onclick = () => { dialog.close(); move(row, { group, before: nextTask(below) }, day); };
    dialog.onclose = () => {
      const destination = choices[select.value];
      if (dialog.returnValue === "move" && destination && destination !== group)
        move(row, { group: destination }, day);
    };
    dialog.returnValue = "";
    dialog.showModal();
  }, true);
})();
