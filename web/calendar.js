(function () {
  var storageKey = "assistant-bot-week-goal";
  function init() {
    var goal = document.querySelector("[data-week-goal]");
    if (!goal || goal.dataset.ready) return false;
    goal.dataset.ready = "true";
    try {
      var saved = window.planLocal.getItem(storageKey);
      if (saved !== null) goal.textContent = saved;
    } catch (e) {}
    let serverGoal = false;
    let changed = false;
    goal.addEventListener("input", () => { changed = true; });
    sharedPlannerLocal().then(data => {
      if (!data) return;
      serverGoal = true;
      if (!changed && document.activeElement !== goal)
        goal.textContent = data.goal || "Добавить цель";
    }).catch(error => status(error.message));
    goal.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        goal.blur();
      }
    });
    goal.addEventListener("blur", async function () {
      if (!changed) return;
      var value = goal.textContent.trim();
      goal.textContent = value || "Добавить цель";
      try {
        if (serverGoal) {
          await assistantJSON("/goal/" + planDate(new Date()), "PUT", { goal: value });
        } else {
          window.planLocal.setItem(storageKey, goal.textContent);
        }
        changed = false;
      } catch (error) { status(error.message); }
    });
    return true;
  }
  if (!init()) {
    var observer = new MutationObserver(function () {
      if (init()) observer.disconnect();
    });
    observer.observe(document.documentElement, {
      childList: true,
      subtree: true,
    });
  }
})();

(function () {
  var today = new Date(),
    selected = new Date(today.getFullYear(), today.getMonth(), today.getDate()),
    month = new Date(today.getFullYear(), today.getMonth(), 1),
    ready = false;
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
    grid.replaceChildren(frag);
    window.calendarSelectedDate = iso(selected);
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
