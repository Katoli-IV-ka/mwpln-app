(function () {
  function iso(d) {
    return (
      d.getFullYear() +
      "-" +
      String(d.getMonth() + 1).padStart(2, "0") +
      "-" +
      String(d.getDate()).padStart(2, "0")
    );
  }
  function init() {
    var header = document.querySelector("[data-fit-screen] > header");
    if (!header) return false;
    var buttons = header.querySelectorAll("div:first-of-type > button");
    if (buttons.length !== 7) return false;
    var today = new Date(),
      start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
    buttons.forEach(function (button, i) {
      var date = new Date(start);
      date.setDate(start.getDate() + i);
      var spans = button.querySelectorAll("span");
      if (spans.length < 2) return;
      spans[0].textContent = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"][i];
      spans[1].textContent = date.getDate();
      button.dataset.homeDate = iso(date);
      button.setAttribute(
        "aria-label",
        date.toLocaleDateString("ru-RU", {
          weekday: "long",
          day: "numeric",
          month: "long",
        }),
      );
      button.setAttribute(
        "aria-pressed",
        String(iso(date) === (window.homeSelectedDate || iso(today))),
      );
      if (iso(date) === iso(today)) {
        button.setAttribute("aria-current", "date");
        button.style.padding = "8px 10px";
      } else {
        button.removeAttribute("aria-current");
        button.style.background = "transparent";
        button.style.boxShadow = "none";
        spans[0].style.color = "#5f5b53";
        spans[1].style.color = "#141414";
      }
    });
    return true;
  }
  document.addEventListener("click", function (e) {
    var button = e.target.closest("[data-home-date]");
    if (!button) return;
    window.homeSelectedDate = button.dataset.homeDate;
    document.querySelectorAll("[data-home-date]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b === button));
    });
    document.dispatchEvent(new CustomEvent("home-date-change"));
  });
  if (!init()) {
    var obs = new MutationObserver(function () {
      if (init()) obs.disconnect();
    });
    obs.observe(document.documentElement, { childList: true, subtree: true });
  }
})();

(() => {
  const root = document.querySelector("[data-home-tasks]");
  if (!root) return;
  const create = document.querySelector("[data-create-block]");
  const key = "home-custom-blocks-v1";
  const normalize = blocks => blocks.map(block => typeof block === "string" ? { name: block, start: "" } : block);
  const today = planDate(new Date());
  let day = window.homeSelectedDate || today;
  let blocks = readBlocks(day);
  let shared = false;
  let press, menu, dialog, editing, saving;
  let generation = 0;
  function readBlocks(date) {
    try {
      const stored = planLocal.getItem(key + ":" + date);
      const saved = JSON.parse(stored ?? (date === today ? planLocal.getItem(key) : null) ?? "[]");
      return Array.isArray(saved) ? normalize(saved) : [];
    } catch { return []; }
  }
  const blockPath = (date, name) => "/blocks?" + new URLSearchParams(name ? { day: date, name } : { day: date });
  const button = (label, action) => {
    const element = document.createElement("button");
    element.type = "button";
    element.textContent = label;
    element.onclick = action;
    return element;
  };

  function render() {
    closeMenu();
    const previous = new Set();
    root.querySelectorAll("[data-block-name]").forEach(section => {
      previous.add(section.dataset.blockName);
      section.remove();
    });
    for (const block of blocks) {
      const section = document.createElement("section");
      section.dataset.blockName = block.name;
      const head = document.createElement("div");
      head.className = "home-block-heading";
      head.tabIndex = 0;
      const label = document.createElement("div");
      label.className = "home-block-label";
      const title = document.createElement("h2");
      title.textContent = block.name;
      label.append(title);
      if (block.start) {
        const time = document.createElement("time");
        time.dateTime = block.start;
        time.textContent = block.start;
        time.setAttribute("aria-label", "Начало в " + block.start);
        label.append(time);
      }
      const plus = button("+");
      plus.setAttribute("aria-label", "Добавить в блок");
      head.append(label, plus);
      section.append(head);
      root.append(section);
      if (!previous.has(block.name)) planMotion.enter(head, { y: 4 });
    }
    document.dispatchEvent(new CustomEvent("home-date-change"));
  }

  function cancelPress() {
    if (press) clearTimeout(press.timer);
    press = null;
  }

  function closeMenu() {
    if (!menu) return;
    const head = menu.parentElement;
    const plus = head.querySelector('[aria-label="Добавить в блок"]');
    plus.hidden = false;
    planMotion.enter(plus, { y: 2, timing: "feedback" });
    planMotion.exit(menu);
    menu.remove();
    menu = null;
  }

  function showMenu(head) {
    if (saving || menu?.parentElement === head) return;
    closeMenu();
    const block = blocks.find(block => block.name === head.closest("section").dataset.blockName);
    if (!block) return;
    const plus = head.querySelector('[aria-label="Добавить в блок"]');
    planMotion.exit(plus);
    plus.hidden = true;
    menu = document.createElement("div");
    menu.className = "home-block-menu";
    menu.setAttribute("role", "group");
    menu.setAttribute("aria-label", "Действия с блоком «" + block.name + "»");
    const edit = button("Редактировать", () => open(block));
    const remove = button("Удалить", async () => {
      if (saving) return;
      saving = true;
      const date = day;
      const current = blocks;
      try {
        if (shared) await assistantJSON(blockPath(date, block.name), "DELETE");
        else await moveTasks(date, block.name, "");
        const remaining = current.filter(item => item !== block);
        saveLocal(date, remaining);
        if (date === day) {
          if (composer.dataset.homeBlock === block.name) delete composer.dataset.homeBlock;
          blocks = remaining;
          render();
        }
        await loadTasks();
        create.focus();
      } catch (error) {
        status(error.message);
      } finally {
        saving = false;
      }
    });
    remove.className = "home-block-delete";
    menu.append(edit, remove);
    head.append(menu);
    planMotion.enter(menu, { x: 5, y: 0, timing: "feedback" });
    edit.focus({ preventScroll: true });
  }

  function saveLocal(date, entries) {
    if (shared) return;
    planLocal.setItem(key + ":" + date, JSON.stringify(entries));
    const dates = JSON.parse(planLocal.getItem(key + ":days") || "[]");
    planLocal.setItem(key + ":days", JSON.stringify([...new Set([...dates, date])]));
  }

  function moveTasks(date, old, name) {
    return planRequest("/api/tasks/home-block", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ day: date, old, name }),
    });
  }

  function open(block) {
    closeMenu();
    editing = block;
    if (!dialog) {
      dialog = document.createElement("div");
      dialog.className = "home-block-overlay";
      dialog.dataset.homeBlockOverlay = "";
      dialog.innerHTML = '<form class="home-block-dialog" role="dialog" aria-modal="true" aria-labelledby="home-block-title"><h2 id="home-block-title"></h2><label>Название блока<input name="blockName" maxlength="60" required autocomplete="off"></label><label>Время начала (необязательно)<input name="start" type="time"></label><div class="home-block-actions"><button type="button" data-cancel-block>Отменить</button><button type="submit">Сохранить</button></div></form>';
      document.body.append(dialog);
      dialog.onclick = event => {
        if (event.target === dialog || event.target.closest("[data-cancel-block]")) hideDialog();
      };
      dialog.querySelector("form").addEventListener("submit", save);
      dialog.querySelector("input").oninput = event => event.target.setCustomValidity("");
    }
    dialog.querySelector("h2").textContent = block ? "Редактировать блок" : "Новый блок дня";
    const form = dialog.querySelector("form");
    form.elements.blockName.setCustomValidity("");
    form.elements.blockName.value = block?.name || "";
    form.elements.start.value = block?.start || "";
    dialog.hidden = false;
    form.elements.blockName.focus();
  }

  function hideDialog() {
    if (!dialog || dialog.hidden || saving) return;
    dialog.hidden = true;
    const section = Array.from(root.querySelectorAll("[data-block-name]"))
      .find(section => section.dataset.blockName === editing?.name);
    (section?.firstElementChild || create).focus();
  }

  async function save(event) {
    event.preventDefault();
    if (saving) return;
    const form = event.currentTarget;
    const field = form.elements.blockName;
    const name = field.value.trim();
    const start = form.elements.start.value;
    if (!name || blocks.some(item => item !== editing && item.name.toLocaleLowerCase() === name.toLocaleLowerCase())) {
      field.setCustomValidity(name ? "Такой блок уже есть" : "Введите название блока");
      field.reportValidity();
      return;
    }
    const date = day;
    const current = blocks;
    const previous = editing?.name;
    const renamed = previous && previous !== name;
    saving = true;
    form.querySelector('button[type="submit"]').disabled = true;
    try {
      if (shared) await assistantJSON(blockPath(date, previous), previous ? "PUT" : "POST", { name, start });
      else if (renamed) await moveTasks(date, previous, name);
      if (renamed && composer.dataset.homeBlock === previous) composer.dataset.homeBlock = name;
      if (editing) Object.assign(editing, { name, start });
      else current.push({ name, start });
      saveLocal(date, current);
      if (date === day) render();
      if (renamed) await loadTasks();
      saving = false;
      hideDialog();
    } catch (error) {
      field.setCustomValidity(error.message);
      field.reportValidity();
    } finally {
      saving = false;
      form.querySelector('button[type="submit"]').disabled = false;
    }
  }

  create.onclick = () => open();
  document.addEventListener("pointerdown", event => {
    cancelPress();
    const head = event.target.closest(".home-block-heading");
    if (menu && head !== menu.parentElement) closeMenu();
    if (!head || event.target.closest("button") || event.button !== 0) return;
    press = { x: event.clientX, y: event.clientY, timer: setTimeout(() => {
      showMenu(head);
      cancelPress();
    }, 550) };
  });
  document.addEventListener("pointermove", event => {
    if (press && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 10) cancelPress();
  });
  for (const type of ["pointerup", "pointercancel", "scroll"]) {
    document.addEventListener(type, cancelPress, true);
  }
  document.addEventListener("contextmenu", event => {
    const head = event.target.closest(".home-block-heading");
    if (!head || event.target.closest("button")) return;
    event.preventDefault();
    cancelPress();
    showMenu(head);
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      const head = menu?.parentElement;
      closeMenu();
      head?.focus();
      hideDialog();
    }
    if (event.target.matches(".home-block-heading") && [" ", "Enter"].includes(event.key)) {
      event.preventDefault();
      showMenu(event.target);
    }
  });

  async function refreshBlocks() {
    const requested = ++generation;
    try {
      const data = await sharedPlannerLocal(day);
      if (!data || requested !== generation) return;
      shared = true;
      blocks = normalize(data.blocks);
      document.querySelector(".assistant-link").hidden = false;
      render();
    } catch (error) {
      status(error.message, refreshBlocks);
    }
  }
  document.addEventListener("home-date-change", () => {
    if (day === window.homeSelectedDate) return;
    day = window.homeSelectedDate;
    delete composer.dataset.homeBlock;
    blocks = shared ? [] : readBlocks(day);
    render();
    refreshBlocks();
  });
  render();
  refreshBlocks();
  window.addEventListener("pageshow", event => { if (event.persisted) refreshBlocks(); });
})();
