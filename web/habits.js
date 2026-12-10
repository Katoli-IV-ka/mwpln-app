(function () {
  var key = "habit-checks:" + location.pathname,
    states = {};
  try {
    states = JSON.parse(window.planLocal.getItem(key) || "{}") || {};
  } catch (e) {}
  function setup() {
    document.querySelectorAll(".habit-check").forEach(function (box, index) {
      var id = box.dataset.checkId || String(index);
      box.dataset.checkId = id;
      if (Object.prototype.hasOwnProperty.call(states, id))
        box.setAttribute("aria-checked", String(states[id]));
    });
  }
  document.addEventListener(
    "click",
    function (e) {
      var box = e.target.closest(".habit-check");
      if (!box) return;
      e.preventDefault();
      e.stopPropagation();
      var value = box.getAttribute("aria-checked") !== "true";
      box.setAttribute("aria-checked", String(value));
      states[box.dataset.checkId] = value;
      try {
        window.planLocal.setItem(key, JSON.stringify(states));
      } catch (err) {}
    },
    true,
  );
  setup();
  var obs = new MutationObserver(function () {
    if (document.querySelector(".habit-check")) {
      setup();
      obs.disconnect();
    }
  });
  obs.observe(document.documentElement, { childList: true, subtree: true });
})();

(function () {
  function init() {
    var row = document.querySelector("[data-heatmap-dates]");
    if (!row) return false;
    row.replaceChildren();
    [41, 35, 28, 21, 14, 7, 0].forEach(function (days) {
      var date = new Date();
      date.setHours(12, 0, 0, 0);
      date.setDate(date.getDate() - days);
      var label = document.createElement("span");
      var months = [
        "янв",
        "фев",
        "мар",
        "апр",
        "май",
        "июн",
        "июл",
        "авг",
        "сен",
        "окт",
        "ноя",
        "дек",
      ];
      label.textContent = date.getDate() + " " + months[date.getMonth()];
      label.style.whiteSpace = "nowrap";
      row.appendChild(label);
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
  var drag = null,
    ignoreClick = false;
  document.addEventListener("pointerdown", function (e) {
    var pane = e.target.closest(".heatmap-scroll");
    if (!pane || e.pointerType !== "mouse" || e.button !== 0) return;
    drag = { pane: pane, x: e.clientX, scroll: pane.scrollLeft, moved: false };
  });
  document.addEventListener("pointermove", function (e) {
    if (!drag) return;
    var delta = e.clientX - drag.x;
    if (Math.abs(delta) > 3) drag.moved = true;
    if (drag.moved) {
      drag.pane.scrollLeft = drag.scroll - delta;
      e.preventDefault();
    }
  });
  document.addEventListener("pointerup", function () {
    if (drag && drag.moved) {
      ignoreClick = true;
      setTimeout(function () {
        ignoreClick = false;
      }, 0);
    }
    drag = null;
  });
  document.addEventListener(
    "click",
    function (e) {
      if (ignoreClick && e.target.closest(".heatmap-scroll")) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    },
    true,
  );
  document.addEventListener(
    "wheel",
    function (e) {
      var pane = e.target.closest(".heatmap-scroll");
      if (!pane || (!e.shiftKey && Math.abs(e.deltaX) <= Math.abs(e.deltaY)))
        return;
      var dx = e.deltaX || e.deltaY;
      pane.scrollLeft += dx;
      e.preventDefault();
    },
    { passive: false },
  );
})();

(function () {
  var statuses = {
    "#e9bc8e": "Было",
    "#f5e4d3": "Не до конца",
    "#f1f2ef": "Не было",
  };
  function dateFor(index, total) {
    var d = new Date();
    d.setHours(12, 0, 0, 0);
    d.setDate(d.getDate() - (total - 1 - index));
    return d;
  }
  function statusFor(cell) {
    return (
      statuses[cell.style.getPropertyValue("--cell-color").trim()] ||
      "Нет данных"
    );
  }
  function clear(chart) {
    chart
      .querySelectorAll('.heatmap-cell[aria-pressed="true"]')
      .forEach(function (cell) {
        cell.setAttribute("aria-pressed", "false");
      });
    chart
      .querySelectorAll(".heatmap-bars .is-selected")
      .forEach(function (bar) {
        bar.classList.remove("is-selected");
      });
    var tip = chart.querySelector("[data-heatmap-popover]");
    if (tip) tip.hidden = true;
  }
  document.addEventListener(
    "click",
    function (event) {
      var cell = event.target.closest(".heatmap-cell");
      if (!cell) {
        document.querySelectorAll(".habit-heatmap").forEach(function (chart) {
          if (!chart.contains(event.target)) clear(chart);
        });
        return;
      }
      var chart = cell.closest(".habit-heatmap"),
        row = cell.closest(".heatmap-cells");
      if (!chart || !row) return;
      var rows = Array.from(chart.querySelectorAll(".heatmap-cells")),
        cells = Array.from(row.querySelectorAll(".heatmap-cell")),
        index = cells.indexOf(cell),
        bars = chart.querySelectorAll(".heatmap-bars span"),
        tip = chart.querySelector("[data-heatmap-popover]");
      if (index < 0 || !tip) return;
      var name =
          row.nextElementSibling.getAttribute("aria-label") ||
          row.nextElementSibling.textContent,
        date = dateFor(index, cells.length),
        status = statusFor(cell),
        count = 0,
        partial = 0;
      rows.forEach(function (r) {
        var c = r.querySelectorAll(".heatmap-cell")[index];
        if (!c) return;
        var state = statusFor(c);
        if (state === "Было") count++;
        if (state === "Не до конца") partial++;
      });
      clear(chart);
      cell.setAttribute("aria-pressed", "true");
      cell.setAttribute(
        "aria-label",
        name +
          ", " +
          date.toLocaleDateString("ru-RU", { day: "numeric", month: "long" }) +
          ": " +
          status,
      );
      if (bars[index]) bars[index].classList.add("is-selected");
      var heading = document.createElement("strong");
      heading.textContent = date.toLocaleDateString("ru-RU", {
        day: "numeric",
        month: "long",
        year: "numeric",
      });
      var detail = document.createElement("span");
      detail.textContent = name + ": " + status.toLowerCase();
      var totals = document.createElement("span");
      totals.className = "heatmap-popover-meta";
      totals.textContent =
        "Выполнено: " +
        count +
        " из " +
        rows.length +
        " · Частично: " +
        partial;
      tip.replaceChildren(heading, detail, totals);
      tip.hidden = false;
      var bounds = chart.getBoundingClientRect(),
        target = cell.getBoundingClientRect(),
        x = target.left - bounds.left + target.width / 2 - tip.offsetWidth / 2;
      tip.style.left =
        Math.max(8, Math.min(x, chart.clientWidth - tip.offsetWidth - 8)) +
        "px";
      tip.style.top = target.bottom - bounds.top + 8 + "px";
    },
    true,
  );
  document.addEventListener(
    "scroll",
    function (event) {
      if (event.target.matches && event.target.matches(".heatmap-scroll")) {
        var chart = event.target.closest(".habit-heatmap"),
          tip = chart && chart.querySelector("[data-heatmap-popover]");
        if (tip) tip.hidden = true;
      }
    },
    true,
  );
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape")
      document.querySelectorAll(".habit-heatmap").forEach(clear);
  });
})();

(function () {
  function showLatest() {
    var pane = document.querySelector(".heatmap-scroll");
    if (!pane || pane.dataset.latestPositioned) return;
    var content = pane.querySelector(".heatmap-scroll-content"),
      labels = pane.querySelectorAll(".heatmap-label"),
      cells = pane.querySelectorAll(".heatmap-cells:first-child .heatmap-cell");
    if (!content || !labels.length || cells.length < 42 || !pane.clientWidth)
      return;
    pane.dataset.latestPositioned = "true";
    function position() {
      if (pane.dataset.userScrolled) return;
      var prefixWidth = 0;
      labels.forEach(function (label) {
        var range = document.createRange(),
          node = label.firstChild;
        range.setStart(node, 0);
        range.setEnd(node, Math.min(3, node.length));
        prefixWidth = Math.max(
          prefixWidth,
          range.getBoundingClientRect().width,
        );
      });
      content.style.width =
        2 * (pane.clientWidth - prefixWidth - 6) + 52 + "px";
      pane.scrollLeft +=
        cells[21].getBoundingClientRect().left -
        pane.getBoundingClientRect().left;
    }
    pane.addEventListener(
      "pointerdown",
      function () {
        pane.dataset.userScrolled = "true";
      },
      { once: true, passive: true },
    );
    pane.addEventListener(
      "wheel",
      function () {
        pane.dataset.userScrolled = "true";
      },
      { once: true, passive: true },
    );
    requestAnimationFrame(function () {
      requestAnimationFrame(position);
    });
    if (document.fonts && document.fonts.ready)
      document.fonts.ready.then(position);
  }
  showLatest();
  new MutationObserver(showLatest).observe(document.documentElement, {
    childList: true,
    subtree: true,
  });
})();

(function () {
  var key = "custom-habits-v1",
    items = [];
  try {
    items = JSON.parse(window.planLocal.getItem(key) || "[]");
    if (!Array.isArray(items)) items = [];
  } catch (e) {
    items = [];
  }
  function render(item) {
    var list = document.querySelector(".habit-list"),
      grid = document.querySelector(".heatmap-grid");
    if (
      !list ||
      !grid ||
      list.querySelector('[data-custom-habit="' + item.id + '"]')
    )
      return;
    var article = document.createElement("article");
    article.dataset.customHabit = item.id;
    article.style.cssText =
      "display:flex;flex-direction:column;gap:4px;padding:8px 12px;border-radius:16px;background:#fff";
    var head = document.createElement("div");
    head.style.cssText =
      "display:flex;align-items:center;justify-content:space-between";
    var heading = document.createElement("div");
    heading.style.cssText =
      "display:flex;gap:10px;align-items:center;min-width:0";
    var box = document.createElement("button");
    box.type = "button";
    box.className = "habit-check";
    box.dataset.checkId = "custom-" + item.id;
    box.setAttribute("role", "checkbox");
    box.setAttribute("aria-checked", "false");
    box.setAttribute("aria-label", "Отметить выполненным");
    box.innerHTML =
      '<svg aria-hidden="true" viewBox="0 0 12 12"><path d="M10 3L4.5 8.5L2 6"/></svg>';
    try {
      var checks = JSON.parse(
        window.planLocal.getItem("habit-checks:" + location.pathname) || "{}",
      );
      if (Object.prototype.hasOwnProperty.call(checks, box.dataset.checkId))
        box.setAttribute("aria-checked", String(checks[box.dataset.checkId]));
    } catch (e) {}
    var title = document.createElement("h3");
    title.style.margin = "0";
    title.textContent = item.name;
    heading.append(box, title);
    var arrow = document.createElement("button");
    arrow.type = "button";
    arrow.setAttribute("aria-label", "Открыть привычку");
    arrow.style.cssText =
      "width:32px;height:32px;border-radius:9999px;background:#fff;border:1px solid rgba(20,20,20,.1);display:flex;align-items:center;justify-content:center";
    arrow.innerHTML =
      '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 14 14" fill="none"><path d="M4.08333 9.91667L9.91667 4.08333M4.08333 4.08333H9.91667V9.91667" stroke-width="1.28333" stroke-linecap="round" stroke-linejoin="round" stroke="#9A958C"/></svg>';
    head.append(heading, arrow);
    var body = document.createElement("div");
    body.style.cssText =
      "display:flex;align-items:flex-end;justify-content:space-between;gap:8px";
    var info = document.createElement("div");
    info.style.cssText =
      "display:flex;flex-direction:column;gap:2px;min-width:0";
    var sub = document.createElement("p");
    sub.style.cssText =
      "margin:0;font-size:14px;line-height:20px;font-weight:500;color:#141414";
    sub.textContent = item.goal
      ? [item.goal, item.unit].filter(Boolean).join(" ")
      : item.frequency === "weekly"
        ? item.weeklyCount + " раз в неделю"
        : "Каждый день";
    var status = document.createElement("p");
    status.style.cssText =
      "margin:0;font-size:12px;line-height:18px;font-weight:400;color:rgba(20,20,20,.7)";
    status.textContent =
      box.getAttribute("aria-checked") === "true"
        ? "Сегодня: выполнено"
        : "Сегодня: не отмечено";
    info.appendChild(sub);
    if (item.description) {
      var description = document.createElement("p");
      description.className = "habit-card-description";
      description.textContent = item.description;
      info.appendChild(description);
    }
    info.appendChild(status);
    var chart = document.createElement("div");
    chart.className = "habit-trend";
    chart.setAttribute("role", "img");
    var todayX = 2 + (110 * ((new Date().getDay() + 6) % 7)) / 6;
    chart.setAttribute(
      "aria-label",
      item.name +
        ": прогноз, предыдущая неделя без данных; вертикальная линия — сегодня",
    );
    chart.innerHTML =
      '<svg viewBox="0 0 114 40" aria-hidden="true"><path class="trend-guide" d="M' +
      todayX +
      ' 3V37"/><path class="trend-previous" d="M2 36H112" opacity=".45"/><path class="trend-forecast" d="M2 36 C30 34 56 29 78 23 S100 17 112 14"/></svg>';
    body.append(info, chart);
    article.append(head, body);
    list.appendChild(article);
    box.addEventListener("click", function () {
      setTimeout(function () {
        status.textContent =
          box.getAttribute("aria-checked") === "true"
            ? "Сегодня: выполнено"
            : "Сегодня: не отмечено";
      }, 0);
    });
    var row = document.createElement("div");
    row.className = "heatmap-cells";
    for (var i = 0; i < 42; i++) {
      var cell = document.createElement("button");
      cell.type = "button";
      cell.className = "heatmap-cell";
      cell.style.setProperty("--cell-color", "#f1f2ef");
      cell.setAttribute("aria-pressed", "false");
      row.appendChild(cell);
    }
    var label = document.createElement("div");
    label.className = "heatmap-label";
    label.textContent = item.name;
    label.setAttribute("aria-label", item.name);
    grid.append(row, label);
    var rows = grid.querySelectorAll(".heatmap-cells"),
      bars = document.querySelectorAll(".heatmap-bars span");
    bars.forEach(function (bar, index) {
      var total = 0;
      rows.forEach(function (r) {
        var cell = r.children[index],
          color = cell.style.getPropertyValue("--cell-color").trim();
        total += color === "#e9bc8e" ? 1 : color === "#f5e4d3" ? 0.5 : 0;
      });
      bar.style.setProperty(
        "--bar-height",
        Math.round((total / rows.length) * 100) + "%",
      );
    });
  }
  function init() {
    if (
      !document.querySelector(".habit-list") ||
      !document.querySelector(".heatmap-grid")
    )
      return;
    items.forEach(render);
  }
  document.addEventListener("click", function (e) {
    var toggle = e.target.closest("[data-habit-add]"),
      cancel = e.target.closest("[data-habit-cancel]"),
      form = document.querySelector("[data-habit-form]");
    if (!form) return;
    if (toggle) {
      form.hidden = !form.hidden;
      toggle.setAttribute("aria-expanded", String(!form.hidden));
      if (!form.hidden) form.elements.name.focus();
    } else if (
      cancel ||
      (!form.hidden && (e.target === form || !form.contains(e.target)))
    ) {
      form.hidden = true;
      var b = document.querySelector("[data-habit-add]");
      if (b) b.setAttribute("aria-expanded", "false");
    }
  });

  document.addEventListener("click", function (e) {
    var button = e.target.closest("[data-week-step]");
    if (!button) return;
    var field = button.closest("[data-habit-form]").elements.weeklyCount;
    field.value = Math.min(
      7,
      Math.max(1, (Number(field.value) || 1) + Number(button.dataset.weekStep)),
    );
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });

  document.addEventListener("input", function (e) {
    if (e.target.id !== "habit-new-description") return;
    var field = e.target;
    field.style.height = "auto";
    field.style.height = Math.min(field.scrollHeight, 120) + "px";
    field.style.overflowY = field.scrollHeight > 120 ? "auto" : "hidden";
  });
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches("[data-habit-form]")) return;
    e.preventDefault();
    var name = form.elements.name.value.trim();
    if (!name) {
      form.elements.name.focus();
      return;
    }
    var item = {
      id: Date.now().toString(36) + Math.random().toString(36).slice(2, 7),
      name: name,
      description: form.elements.description.value.trim(),
      frequency:
        Number(form.elements.weeklyCount.value) === 7 ? "daily" : "weekly",
      weeklyCount: Number(form.elements.weeklyCount.value),
      countQuantity: !!(
        form.elements.goal.value.trim() ||
        form.elements.unit.value.trim() ||
        form.elements.countSets.checked
      ),
      unit: form.elements.unit.value.trim(),
      countSets: form.elements.countSets.checked,
      goal: form.elements.goal.value.trim(),
    };
    items.push(item);
    try {
      window.planLocal.setItem(key, JSON.stringify(items));
    } catch (err) {}
    render(item);
    form.reset();
    form.elements.description.style.height = "";
    form.elements.description.style.overflowY = "";
    form.hidden = true;
    var b = document.querySelector("[data-habit-add]");
    if (b) {
      b.setAttribute("aria-expanded", "false");
      b.focus();
    }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      var f = document.querySelector("[data-habit-form]");
      if (f && !f.hidden) {
        f.hidden = true;
        var b = document.querySelector("[data-habit-add]");
        if (b) {
          b.setAttribute("aria-expanded", "false");
          b.focus();
        }
      }
    }
  });
  init();
  new MutationObserver(init).observe(document.documentElement, {
    childList: true,
    subtree: true,
  });
})();
