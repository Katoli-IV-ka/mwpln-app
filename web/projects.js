(function () {
  var buckets = [];
  let lastChart;
  function iso(d) {
    return d.toISOString().slice(0, 10);
  }
  function day(s) {
    return new Date(s + "T00:00:00Z");
  }
  function move(d, n) {
    return new Date(d.getTime() + n * 86400000);
  }
  let activeRange = window.planRange;
  const sum = (row) => row.reduce((a, b) => a + b, 0);
  function shares(row) {
    const total = sum(row);
    document.querySelectorAll("[data-share]").forEach((el) => {
      const count = row[Number(el.dataset.share)];
      planMotion.number(el, total ? Math.round((count * 100) / total) + "%" : "—");
      el.title = count + " из " + total + " задач";
    });
  }
  function update(i) {
    if (!buckets[i]) return;
    shares(buckets[i].counts);
    const x = ((i + 0.5) * 390) / buckets.length;
    const cursor = document.querySelector("[data-chart-cursor]");
    const visible = cursor.style.display !== "none";
    cursor.setAttribute("x1", "0");
    cursor.setAttribute("x2", "0");
    cursor.style.transform = "translateX(" + x + "px)";
    if (!visible) planMotion.animate(cursor, [{ opacity: 0 }, { opacity: 1 }], "feedback");
    cursor.style.display = "";
    document
      .querySelectorAll("[data-pick-week]")
      .forEach((btn) =>
        btn.setAttribute("aria-pressed", String(+btn.dataset.pickWeek === i)),
      );
  }
  function render(start, end) {
    var first = day(start),
      last = day(end),
      days = Math.round((last - first) / 86400000) + 1,
      mode = days <= 14 ? "day" : days <= 62 ? "week" : "month",
      all = [];
    const included = visibleProjects().filter((p) => !p.excludeStats);
    const size = included.length;
    const indices = new Map(included.map((p, i) => [projectValue(p), i]));
    for (const task of planTasks) {
      if (!task.completedAt || !indices.has(task.project)) continue;
      const date = window.planDate(new Date(task.completedAt));
      if (date >= start && date <= end)
        all.push({ date, index: indices.get(task.project) });
    }
    buckets = [];
    var cursor = first;
    while (cursor <= last && buckets.length < 1500) {
      var next =
        mode === "day"
          ? move(cursor, 1)
          : mode === "week"
            ? move(cursor, 7)
            : new Date(
                Date.UTC(cursor.getUTCFullYear(), cursor.getUTCMonth() + 1, 1),
              );
      var limit = next <= last ? move(next, -1) : last,
        rows = all.filter(function (r) {
          return r.date >= iso(cursor) && r.date <= iso(limit);
        }),
        counts = Array(size).fill(0);
      for (const row of rows) counts[row.index]++;
      buckets.push({
        start: iso(cursor),
        end: iso(limit),
        counts: counts,
        hasData: !!rows.length,
      });
      cursor = next;
    }
    const fig = document.querySelector(".chart-figure");
    const svg = fig.querySelector("svg"),
      labels = fig.querySelector(".chart-weeks");
    const totals = Array(size).fill(0);
    buckets.forEach((b) => b.counts.forEach((v, i) => (totals[i] += v)));
    const total = sum(totals);
    const mod = total % 100,
      unit = total % 10;
    const noun =
      mod >= 11 && mod <= 14
        ? "задач"
        : unit === 1
          ? "задача"
          : unit >= 2 && unit <= 4
            ? "задачи"
            : "задач";
    planMotion.number(document.querySelector("[data-week-total]"), total + " " + noun);
    document.querySelector("[data-period-empty]").hidden = !!all.length;
    const wasVisible = !fig.hidden;
    fig.hidden = !all.length;
    shares(totals);
    if (!all.length) {
      lastChart = null;
      return;
    }
    const signature = JSON.stringify([start, end, included.map(project => project.color), buckets]);
    if (signature === lastChart) return;
    const viewport = fig.querySelector(".motion-chart-viewport");
    const previous = wasVisible && lastChart ? planMotion.copyChart(svg) : null;
    lastChart = signature;
    labels.replaceChildren();
    svg.setAttribute("aria-label", "Доли проектов за выбранный период");
    svg.querySelector("[data-chart-cursor]").style.display = "none";
    const step = 390 / buckets.length;
    const defs = svg.querySelector("defs");
    const cursorLine = svg.querySelector("[data-chart-cursor]");
    const haloFilter = defs.querySelector("filter");
    defs.replaceChildren(haloFilter);
    svg.replaceChildren(defs, cursorLine);
    const owners = included.map((_, i) => i);
    const paths = [];
    function node(tag, attributes, parent) {
      const el = document.createElementNS(svg.namespaceURI, tag);
      for (const [name, value] of Object.entries(attributes))
        el.setAttribute(name, value);
      if (parent) parent.append(el);
      else svg.insertBefore(el, cursorLine);
      return el;
    }
    included.forEach(({ color }, i) => {
      const gradient = node(
        "linearGradient",
        { id: "area-" + i, x1: 0, x2: 0, y1: 0, y2: 1 },
        defs,
      );
      for (const [offset, opacity] of [
        [0, 0.58],
        [1, 0.22],
      ])
        node(
          "stop",
          { offset, "stop-color": color, "stop-opacity": opacity },
          gradient,
        );
      paths.push(node("path", { fill: "url(#area-" + i + ")" }));
    });
    included.forEach(({ color }) => {
      paths.push(
        node("path", {
          fill: "none",
          stroke: color,
          "stroke-linecap": "round",
          "stroke-linejoin": "round",
          "stroke-width": 2.7,
        }),
      );
    });
    owners.forEach((project, stroke) => {
      const line = paths[size + stroke];
      const id = "project-line-fade-" + project;
      const gradient = node(
        "linearGradient",
        { id, gradientUnits: "userSpaceOnUse", x2: 390 },
        defs,
      );
      buckets.forEach((bucket, index) => {
        node(
          "stop",
          {
            offset: (index + 0.5) / buckets.length,
            "stop-color": included[project].color,
            "stop-opacity": bucket.counts[project] > 0 ? 1 : 0,
          },
          gradient,
        );
      });
      line.setAttribute("stroke", "url(#" + id + ")");
    });
    const curves = Array.from({ length: size + 1 }, () => []);
    const commands = Array.from(paths, () => []);
    function trace(points) {
      return points
        .slice(1)
        .map(([x, y], i) => {
          const [px, py] = points[i],
            mid = (px + x) / 2;
          return (
            " C " + mid + " " + py + " " + mid + " " + y + " " + x + " " + y
          );
        })
        .join("");
    }
    function finish(last) {
      if (!curves[0].length) return;
      const boundaries = curves.map((points) => [
        [points[0][0] - step / 2, points[0][1]],
        ...points,
        [last, points[points.length - 1][1]],
      ]);
      const lines = boundaries.map(
        (points) => "M " + points[0].join(" ") + trace(points),
      );
      for (let i = 0; i < size; i++) {
        const lower = boundaries[i].slice().reverse();
        commands[i].push(
          lines[i + 1] + " L " + lower[0].join(" ") + trace(lower) + " Z",
        );
      }
      owners.forEach((project, stroke) => {
        const points = boundaries[project + 1];
        let run = [];
        function flush() {
          if (run.length > 1)
            commands[size + stroke].push("M " + run[0].join(" ") + trace(run));
          run = [];
        }
        const present = (j) =>
          boundaries[project][j][1] > boundaries[project + 1][j][1];
        for (let j = 1; j < points.length; j++) {
          if (present(j - 1) || present(j)) {
            if (!run.length) run.push(points[j - 1]);
            run.push(points[j]);
          } else flush();
        }
        flush();
      });
      curves.forEach((points) => (points.length = 0));
    }
    labels.style.gridTemplateColumns =
      "repeat(" + buckets.length + ", minmax(0,1fr))";
    labels.setAttribute("aria-label", "Интервалы выбранного периода");
    const stride = Math.ceil(buckets.length / 6);
    buckets.forEach((b, i) => {
      const amount = sum(b.counts),
        x = (i + 0.5) * step;
      if (amount) {
        let y = 150;
        curves[0].push([x, y]);
        b.counts.forEach((v, j) => {
          y -= (132 * v) / amount;
          curves[j + 1].push([x, y]);
        });
      } else finish(i * step);
      if (i % stride === 0 || i === buckets.length - 1) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.dataset.pickWeek = i;
        btn.style.gridColumn = String(i + 1);
        const fmt = (d) =>
          day(d)
            .toLocaleDateString("ru-RU", {
              day: "numeric",
              month: "short",
              timeZone: "UTC",
            })
            .replace(".", "");
        btn.textContent =
          mode === "month"
            ? day(b.start).toLocaleDateString("ru-RU", {
                month: "short",
                timeZone: "UTC",
              })
            : fmt(b.start);
        btn.setAttribute("aria-label", fmt(b.start) + " – " + fmt(b.end));
        labels.append(btn);
      }
    });
    finish(390);
    paths.forEach((path, i) => path.setAttribute("d", commands[i].join(" ")));
    for (const project of owners) {
      const line = paths[size + project];
      line.id = "outline-" + project;
      const halo = node("use", {
        href: "#" + line.id,
        filter: "url(#upper-line-halo)",
        opacity: ".48",
        "pointer-events": "none",
        "aria-hidden": "true",
      });
      svg.insertBefore(halo, paths[size]);
    }
    if (wasVisible) planMotion.updateChart(viewport, previous);
    else planMotion.drawChart(viewport);
    planMotion.enter(labels, { y: 4, timing: "feedback" });
  }
  document.addEventListener("period-change", (e) => {
    activeRange = [e.detail.start, e.detail.end];
    render(...activeRange);
  });
  function initialize() {
    render(...activeRange);
  }
  document.addEventListener("tasks-loaded", initialize);
  initialize();
  window.addEventListener("load", initialize, { once: true });
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-pick-week]");
    if (b) update(Number(b.getAttribute("data-pick-week")));
  });
  document.addEventListener("change", function (e) {
    if (e.target.matches("[data-week]")) update(Number(e.target.value));
  });
})();

(function () {
  var [start, end] = window.planRange,
    month = date(start),
    choosingEnd = false,
    savedStart = start,
    savedEnd = end,
    editBoundary = null;
  el("[data-period-toggle]").textContent = display();
  function el(q) {
    return document.querySelector(q);
  }
  function iso(d) {
    return (
      d.getFullYear() +
      "-" +
      String(d.getMonth() + 1).padStart(2, "0") +
      "-" +
      String(d.getDate()).padStart(2, "0")
    );
  }
  function date(v) {
    var a = v.split("-").map(Number);
    return new Date(a[0], a[1] - 1, a[2]);
  }
  function fmt(v) {
    return date(v)
      .toLocaleDateString("ru-RU", { day: "numeric", month: "short" })
      .replace(".", "");
  }
  function display() {
    var a = date(start),
      b = date(end);
    return a.getMonth() === b.getMonth() && a.getFullYear() === b.getFullYear()
      ? a.getDate() +
          "–" +
          b.getDate() +
          " " +
          b.toLocaleDateString("ru-RU", { month: "long" })
      : fmt(start) + " – " + fmt(end);
  }
  let renderedMonth;
  function render() {
    var panel = el("[data-period-panel]");
    if (!panel) return;
    panel.querySelectorAll("[data-edit-boundary]").forEach(function (button) {
      button.setAttribute(
        "aria-pressed",
        String(button.getAttribute("data-edit-boundary") === editBoundary),
      );
    });
    panel.querySelector("[data-range-start]").textContent = fmt(start);
    panel.querySelector("[data-range-end]").textContent = end
      ? fmt(end)
      : "...";
    panel.querySelector("[data-month-label]").textContent =
      month.toLocaleDateString("ru-RU", { month: "long", year: "numeric" });
    var grid = panel.querySelector("[data-calendar-days]");
    const monthKey = month.getFullYear() * 12 + month.getMonth();
    const direction = renderedMonth === undefined ? 0 : Math.sign(monthKey - renderedMonth);
    renderedMonth = monthKey;
    grid.replaceChildren();
    var offset =
      (new Date(month.getFullYear(), month.getMonth(), 1).getDay() + 6) % 7;
    var prevLast = new Date(month.getFullYear(), month.getMonth(), 0).getDate();
    for (var x = 0; x < offset; x++) {
      var prev = document.createElement("span");
      prev.className = "period-adjacent";
      prev.setAttribute("aria-hidden", "true");
      prev.textContent = prevLast - offset + x + 1;
      grid.appendChild(prev);
    }
    var n = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
    for (var i = 1; i <= n; i++) {
      var value = iso(new Date(month.getFullYear(), month.getMonth(), i)),
        b = document.createElement("button");
      b.type = "button";
      b.textContent = i;
      b.setAttribute("data-cal-day", value);
      b.setAttribute(
        "aria-label",
        date(value).toLocaleDateString("ru-RU", {
          day: "numeric",
          month: "long",
          year: "numeric",
        }),
      );
      if (value === start || value === end)
        b.setAttribute("data-range-edge", "");
      else if (end && value > start && value < end)
        b.setAttribute("data-range-in", "");
      if (
        value === start ||
        (end &&
          value > start &&
          value <= end &&
          (i === 1 || (offset + i - 1) % 7 === 0))
      )
        b.setAttribute("data-range-first", "");
      if (
        value === end ||
        (!end && value === start) ||
        (end &&
          value >= start &&
          value < end &&
          (i === n || (offset + i - 1) % 7 === 6))
      )
        b.setAttribute("data-range-last", "");
      if (value === iso(new Date())) b.setAttribute("aria-current", "date");
      grid.appendChild(b);
    }
    var trailing = (7 - ((offset + n) % 7)) % 7;
    for (var j = 1; j <= trailing; j++) {
      var next = document.createElement("span");
      next.className = "period-adjacent";
      next.setAttribute("aria-hidden", "true");
      next.textContent = j;
      grid.appendChild(next);
    }
    if (direction) planMotion.enter(grid, { x: direction * 8, y: 0 });
  }
  function close() {
    start = savedStart;
    end = savedEnd;
    choosingEnd = false;
    editBoundary = null;
    month = new Date(date(start).getFullYear(), date(start).getMonth(), 1);
    el("[data-period-error]").textContent = "";
    var panel = el("[data-period-panel]"),
      toggle = el("[data-period-toggle]");
    if (panel) panel.hidden = true;
    if (toggle) toggle.setAttribute("aria-expanded", "false");
  }
  document.addEventListener("click", function (e) {
    var t = e.target,
      toggle = t.closest("[data-period-toggle]");
    if (toggle) {
      var panel = el("[data-period-panel]");
      if (!panel.hidden) {
        close();
      } else {
        savedStart = start;
        savedEnd = end;
        panel.hidden = false;
        toggle.setAttribute("aria-expanded", "true");
        render();
      }
      return;
    }
    if (t.closest("[data-period-close]")) {
      editBoundary = null;
      start = savedStart;
      end = savedEnd;
      choosingEnd = false;
      month = new Date(date(start).getFullYear(), date(start).getMonth(), 1);
      el("[data-period-error]").textContent = "";
      close();
      return;
    }
    var step = t.closest("[data-month-step]");
    if (step) {
      month = new Date(
        month.getFullYear(),
        month.getMonth() + Number(step.getAttribute("data-month-step")),
        1,
      );
      render();
      return;
    }
    var boundary = t.closest("[data-edit-boundary]");
    if (boundary) {
      editBoundary = boundary.getAttribute("data-edit-boundary");
      var selected = editBoundary === "start" ? start : end || start;
      month = new Date(
        date(selected).getFullYear(),
        date(selected).getMonth(),
        1,
      );
      render();
      return;
    }
    var day = t.closest("[data-cal-day]");
    if (day) {
      var v = day.getAttribute("data-cal-day");
      if (editBoundary) {
        if (editBoundary === "start") {
          start = v;
          if (end && end < start) end = start;
        } else {
          end = v;
          if (end < start) start = end;
        }
        editBoundary = null;
        choosingEnd = false;
      } else if (!choosingEnd) {
        start = v;
        end = "";
        choosingEnd = true;
      } else {
        if (v < start) {
          end = start;
          start = v;
        } else end = v;
        choosingEnd = false;
      }
      render();
      return;
    }
    if (t.closest("[data-period-apply]")) {
      editBoundary = null;
      if (!end) {
        el("[data-period-error]").textContent = "Выберите дату окончания";
        return;
      }
      el("[data-period-error]").textContent = "";
      el("[data-period-toggle]").textContent = display();
      savedStart = start;
      savedEnd = end;
      document.dispatchEvent(
        new CustomEvent("period-change", {
          detail: { start: start, end: end },
        }),
      );
      close();
      return;
    }
    var panel = el("[data-period-panel]");
    if (panel && !panel.hidden && !t.closest("[data-period-panel]")) close();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") close();
  });
})();
