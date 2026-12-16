(() => {
  const storageKey = "assistant-bot-week-goal";
  const emptyLabel = "Добавить цель";
  const button = document.querySelector("[data-week-goal]");
  const overlay = document.querySelector("[data-week-goal-overlay]");
  const form = overlay.querySelector("form");
  const field = form.elements.goal;
  const save = form.querySelector('[type="submit"]');
  const error = form.querySelector("[data-week-goal-error]");
  let goal = "";
  let saving = false;

  function setGoal(value) {
    goal = value === emptyLabel ? "" : value;
    button.textContent = goal || emptyLabel;
  }

  try { setGoal(planLocal.getItem(storageKey) || ""); } catch {}
  let edited = false;
  const initial = sharedPlannerLocal().then(data => {
    if (data) {
      setGoal(data.goal);
      if (!overlay.hidden && !edited) field.value = goal;
    }
    return { shared: Boolean(data) };
  }).catch(error => ({ error }));

  function close() {
    if (saving) return;
    overlay.hidden = true;
    button.focus({ preventScroll: true });
  }

  button.onclick = () => {
    field.value = goal;
    edited = false;
    error.hidden = true;
    overlay.hidden = false;
    field.focus();
  };
  field.oninput = () => { edited = true; };
  overlay.onclick = event => {
    if (event.target === overlay || event.target.closest("[data-week-goal-cancel]")) close();
  };
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !overlay.hidden) close();
  });
  form.onsubmit = async event => {
    event.preventDefault();
    if (saving) return;
    const value = field.value.trim();
    saving = save.disabled = true;
    error.hidden = true;
    try {
      const connection = await initial;
      if (connection.error) {
        // Retry discovery if the first attempt failed while opening the calendar.
        connection.shared = Boolean(await sharedPlannerLocal());
        delete connection.error;
      }
      if (connection.shared) {
        await assistantJSON("/goal/" + planDate(new Date()), "PUT", { goal: value });
      } else {
        planLocal.setItem(storageKey, value);
      }
      setGoal(value);
      saving = false;
      close();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      saving = save.disabled = false;
    }
  };
})();

(function () {
  var today = new Date(),
    selected = new Date(today.getFullYear(), today.getMonth(), today.getDate()),
    month = new Date(today.getFullYear(), today.getMonth(), 1),
    ready = false;
  let renderedMonth;
  let renderedSelection;
  let previousColors = new Map();
  function iso(d) {
    return (
      d.getFullYear() +
      "-" +
      String(d.getMonth() + 1).padStart(2, "0") +
      "-" +
      String(d.getDate()).padStart(2, "0")
    );
  }
  function render() {
    var grid = document.querySelector(
        "[data-calendar-grid] > div:nth-child(2)",
      ),
      header = document.querySelector("[data-fit-screen] header h1"),
      heading = document.querySelector("[data-project-heading]");
    if (!grid || !header || !heading) return false;
    var monthName = month.toLocaleDateString("ru-RU", { month: "long" });
    header.textContent =
      monthName.charAt(0).toUpperCase() +
      monthName.slice(1) +
      (month.getFullYear() !== today.getFullYear()
        ? " " + month.getFullYear()
        : "");
    var dateText = selected.toLocaleDateString("ru-RU", {
      day: "numeric",
      month: "long",
      year:
        selected.getFullYear() !== today.getFullYear() ? "numeric" : undefined,
    });
    heading.textContent = dateText;
    heading
      .closest("[data-project-tasks]")
      .setAttribute("aria-label", "Задачи на " + dateText);
    var projectsByDate = new Map();
    for (const task of window.planTasks || []) {
      if (!task.date) continue;
      if (!projectsByDate.has(task.date)) projectsByDate.set(task.date, new Set());
      projectsByDate.get(task.date).add(task.project || "");
    }
    var colors = new Map(projects.map(project => [projectValue(project), project.color]));
    var offset = (month.getDay() + 6) % 7,
      start = new Date(month.getFullYear(), month.getMonth(), 1 - offset),
      frag = document.createDocumentFragment();
    for (var i = 0; i < 42; i++) {
      var date = new Date(
          start.getFullYear(),
          start.getMonth(),
          start.getDate() + i,
        ),
        key = iso(date),
        button = document.createElement("button"),
        number = document.createElement("span");
      button.type = "button";
      button.dataset.calendarDate = key;
      button.style.position = "relative";
      button.setAttribute(
        "aria-label",
        date.toLocaleDateString("ru-RU", {
          day: "numeric",
          month: "long",
          year: "numeric",
        }),
      );
      button.setAttribute("aria-pressed", String(key === iso(selected)));
      if (key === iso(today)) button.setAttribute("aria-current", "date");
      if (date.getMonth() !== month.getMonth()) button.style.opacity = ".35";
      number.textContent = date.getDate();
      number.style.cssText =
        "text-align:left;font-size:14px;line-height:16px;font-weight:700;font-variant-numeric:tabular-nums";
      button.appendChild(number);
      if (projectsByDate.has(key)) {
        var dots = document.createElement("span");
        dots.className = "calendar-project-dots";
        dots.setAttribute("aria-hidden", "true");
        for (const project of projectsByDate.get(key)) {
          var dot = document.createElement("span");
          dot.style.backgroundColor = colors.get(project) || "#c97052";
          dots.appendChild(dot);
        }
        button.appendChild(dots);
      }
      frag.appendChild(button);
    }
    const calendarMonth = month.getFullYear() * 12 + month.getMonth();
    const direction = renderedMonth === undefined ? 0 : Math.sign(calendarMonth - renderedMonth);
    const visibleDate = iso(selected);
    const focusDate = document.activeElement?.dataset.calendarDate;
    grid.replaceChildren(frag);
    if (focusDate === visibleDate)
      grid.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
    if (renderedMonth === undefined || direction) {
      planMotion.enter(grid, { x: direction * 9, y: direction ? 0 : 4 });
    } else {
      if (renderedSelection !== visibleDate)
        planMotion.animate(grid.querySelector('[aria-pressed="true"]'), [
          { scale: .96 }, { scale: 1 },
        ], "feedback");
      for (const cell of grid.querySelectorAll("[data-calendar-date]")) {
        const dotSet = cell.querySelector(".calendar-project-dots");
        if (!dotSet) continue;
        const next = [...dotSet.children].map(dot => dot.style.backgroundColor).join("|");
        if (next !== previousColors.get(cell.dataset.calendarDate))
          planMotion.enter(dotSet, { y: 2, timing: "feedback" });
      }
    }
    previousColors = new Map([...grid.querySelectorAll(".calendar-project-dots")].map(dots => [
      dots.parentElement.dataset.calendarDate,
      [...dots.children].map(dot => dot.style.backgroundColor).join("|"),
    ]));
    renderedMonth = calendarMonth;
    renderedSelection = visibleDate;
    window.calendarSelectedDate = visibleDate;
    document.dispatchEvent(new CustomEvent("calendar-date-change"));
    return true;
  }
  document.addEventListener("click", function (e) {
    var day = e.target.closest("[data-calendar-date]");
    if (day) {
      var v = day.dataset.calendarDate.split("-").map(Number);
      selected = new Date(v[0], v[1] - 1, v[2]);
      month = new Date(v[0], v[1] - 1, 1);
      render();
      return;
    }
    var prev = e.target.closest(
        '[data-fit-screen] header button[aria-label="Предыдущий месяц"]',
      ),
      next = e.target.closest(
        '[data-fit-screen] header button[aria-label="Следующий месяц"]',
      );
    if (prev || next) {
      month = new Date(
        month.getFullYear(),
        month.getMonth() + (prev ? -1 : 1),
        1,
      );
      render();
    }
  });
  document.addEventListener("submit", function (e) {
    if (e.target.matches("[data-task-composer]")) setTimeout(render, 0);
  });
  document.addEventListener("tasks-loaded", render);
  function init() {
    if (!ready && render()) ready = true;
  }
  init();
  if (!ready) {
    var observer = new MutationObserver(function () {
      init();
      if (ready) observer.disconnect();
    });
    observer.observe(document.documentElement, {
      childList: true,
      subtree: true,
    });
  }
})();
