(() => {
  document.addEventListener("input", function (e) {
    if (e.target.name !== "task") return;
    var form = e.target.closest("[data-task-composer]");
    if (!form) return;
    form.classList.toggle("has-text", e.target.value.length > 0);
    form.querySelector(".composer-send").disabled = !e.target.value.trim();
    e.target.style.height = "auto";
    var contentHeight = e.target.scrollHeight;
    form.classList.toggle(
      "multiline",
      e.target.value.length > 0 && contentHeight > 32,
    );
    e.target.style.height =
      (e.target.value.length ? Math.min(contentHeight, 120) : 24) + "px";
    e.target.style.overflowY = contentHeight > 120 ? "auto" : "hidden";
  });
  document.addEventListener("focusout", function (e) {
    if (e.target.name !== "task" || e.target.value.length) return;
    var form = e.target.closest("[data-task-composer]");
    if (!form) return;
    form.classList.remove("has-text", "multiline");
    e.target.style.height = "24px";
    e.target.style.overflowY = "hidden";
  });
  document.addEventListener("click", function (e) {
    var button = e.target.closest(".composer-add");
    if (button) {
      var form = button.closest("[data-task-composer]");
      if (form) form.elements.task.focus({ preventScroll: true });
    }
  });
  var SpeechInput = window.SpeechRecognition || window.webkitSpeechRecognition,
    recognizer = null;
  document.addEventListener("click", function (e) {
    var mic = e.target.closest(".composer-mic");
    if (!mic) return;
    var form = mic.closest("[data-task-composer]"),
      status = form.querySelector(".voice-status");
    if (!SpeechInput) {
      status.textContent = "Голосовой ввод не поддерживается этим браузером";
      status.hidden = false;
      return;
    }
    if (recognizer) {
      recognizer.stop();
      return;
    }
    status.hidden = true;
    var speech = new SpeechInput();
    recognizer = speech;
    speech.lang = "ru-RU";
    speech.interimResults = false;
    speech.onstart = function () {
      mic.setAttribute("aria-pressed", "true");
    };
    speech.onresult = function (event) {
      var text = event.results[0][0].transcript,
        field = form.elements.task;
      field.value = (field.value ? field.value.trim() + " " : "") + text;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.focus({ preventScroll: true });
    };
    speech.onerror = function () {
      status.textContent =
        "Не удалось распознать речь. Проверьте доступ к микрофону";
      status.hidden = false;
    };
    speech.onend = function () {
      mic.setAttribute("aria-pressed", "false");
      recognizer = null;
    };
    try {
      speech.start();
    } catch (error) {
      recognizer = null;
      status.textContent = "Не удалось запустить голосовой ввод";
      status.hidden = false;
    }
  });

  var initializedComposerForms = new WeakSet();
  function initializeComposerPanels(form) {
    form = form || document.querySelector("[data-task-composer]");
    if (!form) return false;
    if (initializedComposerForms.has(form)) return true;
    var projectPanel = form.querySelector("[data-composer-project-panel]"),
      datePanel = form.querySelector("[data-composer-date-panel]"),
      projectToggle = form.querySelector("[data-composer-project-toggle]"),
      dateToggle = form.querySelector("[data-composer-date-toggle]"),
      draft = "",
      month = new Date(),
      editTarget = null;
    if (
      !projectPanel ||
      !datePanel ||
      !projectToggle ||
      !dateToggle ||
      !form.elements.project ||
      !form.elements.date
    )
      return false;
    initializedComposerForms.add(form);
    datePanel.addEventListener("input", function (event) {
      if (
        !event.target.matches("[data-composer-time],[data-composer-time-end]")
      )
        return;
      var digits = event.target.value.replace(/\D/g, "").slice(0, 4);
      event.target.value =
        digits.length > 2 ? digits.slice(0, 2) + ":" + digits.slice(2) : digits;
      datePanel.querySelector(".composer-time-error").hidden = true;
    });
    function localIso(d) {
      return (
        d.getFullYear() +
        "-" +
        String(d.getMonth() + 1).padStart(2, "0") +
        "-" +
        String(d.getDate()).padStart(2, "0")
      );
    }
    function fromIso(v) {
      var a = v.split("-").map(Number);
      return new Date(a[0], a[1] - 1, a[2]);
    }
    function sync() {
      projectToggle.textContent =
        form.elements.project.selectedOptions[0]?.textContent || "Входящие";
      dateToggle.textContent =
        formatTaskDate(form.elements.date.value || defaultTaskDate()) +
        (form.elements.time.value
          ? " · " +
            form.elements.time.value +
            (form.elements.timeEnd.value
              ? "–" + form.elements.timeEnd.value
              : "")
          : "");
    }
    function showProjectList(value) {
      const options = visibleProjects();
      const counts = projectCounts();
      const list = projectPanel.querySelector(".composer-project-list");
      list.replaceChildren(
        ...options.map((project) => {
          const key = projectValue(project);
          const button = projectRow(project, counts.get(key) || 0);
          button.dataset.composerProject = key;
          button.setAttribute("aria-pressed", String(key === value));
          return button;
        }),
      );
      if (!options.length) {
        const empty = document.createElement("p");
        empty.className = "period-empty";
        empty.textContent = "Все проекты скрыты. Их можно вернуть в настройках.";
        list.append(empty);
      }
      projectPanel.hidden = false;
      projectToggle.setAttribute("aria-expanded", "true");
      list.querySelector("[aria-pressed=true]")?.focus();
    }
    function close() {
      projectPanel.hidden = datePanel.hidden = true;
      projectToggle.setAttribute("aria-expanded", "false");
      dateToggle.setAttribute("aria-expanded", "false");
    }
    let renderedMonth;
    function render() {
      datePanel.querySelector("[data-composer-month]").textContent =
        month.toLocaleDateString("ru-RU", { month: "long", year: "numeric" });
      var grid = datePanel.querySelector("[data-composer-days]");
      const calendarMonth = month.getFullYear() * 12 + month.getMonth();
      const direction = renderedMonth === undefined ? 0 : Math.sign(calendarMonth - renderedMonth);
      renderedMonth = calendarMonth;
      grid.replaceChildren();
      var offset =
          (new Date(month.getFullYear(), month.getMonth(), 1).getDay() + 6) % 7,
        n = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate(),
        prev = new Date(month.getFullYear(), month.getMonth(), 0).getDate();
      for (var i = 0; i < offset; i++) {
        var span = document.createElement("span");
        span.textContent = prev - offset + i + 1;
        span.setAttribute("aria-hidden", "true");
        grid.appendChild(span);
      }
      for (var d = 1; d <= n; d++) {
        var day = new Date(month.getFullYear(), month.getMonth(), d),
          value = localIso(day),
          button = document.createElement("button");
        button.type = "button";
        button.textContent = d;
        button.dataset.composerDay = value;
        button.setAttribute(
          "aria-label",
          day.toLocaleDateString("ru-RU", {
            day: "numeric",
            month: "long",
            year: "numeric",
          }),
        );
        button.setAttribute("aria-pressed", String(value === draft));
        if (value === draft) button.setAttribute("data-selected", "");
        if (value === localIso(new Date()))
          button.setAttribute("aria-current", "date");
        grid.appendChild(button);
      }
      for (var j = 1; j <= 42 - offset - n; j++) {
        var next = document.createElement("span");
        next.textContent = j;
        next.setAttribute("aria-hidden", "true");
        grid.appendChild(next);
      }
    }
    form.addEventListener("click", function (e) {
      var t = e.target;
      if (t === projectPanel || t === datePanel) {
        var focusTarget = t === datePanel ? dateToggle : projectToggle;
        close();
        focusTarget.focus();
        return;
      }
      if (t.closest("[data-composer-project-toggle]")) {
        editTarget = null;
        var show = projectPanel.hidden;
        close();
        if (show) {
          sync();
          showProjectList(form.elements.project.value);
        }
        return;
      }
      if (t.closest("[data-composer-date-toggle]")) {
        editTarget = null;
        var show = datePanel.hidden;
        close();
        if (show) {
          draft = form.elements.date.value || defaultTaskDate();
          datePanel.querySelector("[data-composer-time]").value =
            form.elements.time.value || "";
          datePanel.querySelector("[data-composer-time-end]").value =
            form.elements.timeEnd.value || "";
          datePanel.querySelector(".composer-time-error").hidden = true;
          var d = draft ? fromIso(draft) : new Date();
          month = new Date(d.getFullYear(), d.getMonth(), 1);
          render();
          datePanel.hidden = false;
          dateToggle.setAttribute("aria-expanded", "true");
          datePanel.querySelector("[data-composer-step]").focus();
        }
        return;
      }
      const project = t.closest("[data-composer-project]");
      if (project && !projectPanel.hidden) {
        const value = project.dataset.composerProject;
        const request = editTarget;
        editTarget = null;
        close();
        if (request) {
          request.trigger?.focus({ preventScroll: true });
          request.apply(value);
        } else {
          form.elements.project.value = value;
          sync();
          projectToggle.focus({ preventScroll: true });
        }
        return;
      }
      var step = t.closest("[data-composer-step]");
      if (step) {
        month = new Date(
          month.getFullYear(),
          month.getMonth() + Number(step.dataset.composerStep),
          1,
        );
        render();
        return;
      }
      var day = t.closest("[data-composer-day]");
      if (day) {
        draft = day.dataset.composerDay;
        render();
        return;
      }
      if (t.closest("[data-composer-clear]")) {
        draft = "";
        datePanel.querySelector("[data-composer-time]").value = "";
        datePanel.querySelector("[data-composer-time-end]").value = "";
        datePanel.querySelector(".composer-time-error").hidden = true;
        render();
        return;
      }
      if (t.closest("[data-composer-apply]")) {
        var startField = datePanel.querySelector("[data-composer-time]"),
          endField = datePanel.querySelector("[data-composer-time-end]"),
          time = startField.value.trim(),
          timeEnd = endField.value.trim(),
          valid = /^(?:[01]\d|2[0-3]):[0-5]\d$/,
          error = datePanel.querySelector(".composer-time-error");
        if (
          (time && !valid.test(time)) ||
          (timeEnd && !valid.test(timeEnd)) ||
          (timeEnd && !time) ||
          (time &&
            timeEnd &&
            valid.test(time) &&
            valid.test(timeEnd) &&
            timeEnd <= time)
        ) {
          error.textContent =
            timeEnd && !time
              ? "Сначала укажите время начала"
              : time &&
                  timeEnd &&
                  valid.test(time) &&
                  valid.test(timeEnd) &&
                  timeEnd <= time
                ? "Время окончания должно быть позже начала"
                : "Введите время в формате чч:мм от 00:00 до 23:59";
          error.hidden = false;
          ((!time && timeEnd) || (time && !valid.test(time))
            ? startField
            : endField
          ).focus();
          return;
        }
        error.hidden = true;
        if (editTarget) {
          var callback = editTarget.apply;
          editTarget = null;
          close();
          callback(draft, time, timeEnd);
        } else {
          form.elements.date.value = draft;
          form.elements.time.value = time;
          form.elements.timeEnd.value = timeEnd;
          sync();
          close();
          dateToggle.focus();
        }
        return;
      }
      if (t.closest("[data-composer-cancel]")) {
        var wasDate = !datePanel.hidden;
        close();
        (wasDate ? dateToggle : projectToggle).focus();
        if (direction) planMotion.enter(grid, { x: direction * 8, y: 0 });
    }
    });
    document.addEventListener("click", function (e) {
      var path = e.composedPath ? e.composedPath() : [];
      if (
        !path.includes(form) &&
        !form.contains(e.target) &&
        !e.target.closest("[data-task-edit], [data-project-heading-toggle]")
      )
        close();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && (!projectPanel.hidden || !datePanel.hidden)) {
        var focusTarget = !datePanel.hidden ? dateToggle : projectToggle;
        close();
        focusTarget.focus();
        e.stopPropagation();
      }
    });
    document.addEventListener("task-edit-menu", function (event) {
      if (!form.isConnected) return;
      var request = event.detail;
      close();
      editTarget = request;
      if (request.field === "project") {
        showProjectList(request.value);
      } else {
        draft = request.value || "";
        datePanel.querySelector("[data-composer-time]").value =
          request.time || "";
        datePanel.querySelector("[data-composer-time-end]").value =
          request.timeEnd || "";
        datePanel.querySelector(".composer-time-error").hidden = true;
        var d = /^\d{4}-\d{2}-\d{2}$/.test(draft) ? fromIso(draft) : new Date();
        month = new Date(d.getFullYear(), d.getMonth(), 1);
        render();
        datePanel.hidden = false;
        dateToggle.setAttribute("aria-expanded", "true");
        datePanel.querySelector("[data-composer-step]").focus();
      }
    });
    document.addEventListener("projects-loaded", () => {
      sync();
      if (!projectPanel.hidden) showProjectList(editTarget?.value ?? form.elements.project.value);
    });
    document.addEventListener("project-selection-change", sync);
    document.addEventListener("home-date-change", sync);
    document.addEventListener("calendar-date-change", sync);
    form.addEventListener("reset", function () {
      setTimeout(sync, 0);
    });
    sync();
    return true;
  }
  if (!initializeComposerPanels()) {
    var panelObserver = new MutationObserver(function () {
      if (initializeComposerPanels()) panelObserver.disconnect();
    });
    panelObserver.observe(document.documentElement, {
      childList: true,
      subtree: true,
    });
  }
  document.addEventListener(
    "click",
    function (event) {
      var form = event.target.closest("[data-task-composer]");
      if (form) initializeComposerPanels(form);
    },
    true,
  );
})();
