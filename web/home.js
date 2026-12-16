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

(function () {
  var key = "home-custom-blocks-v1",
    names = [], sharedBlocks = false;
  try {
    names = JSON.parse(window.planLocal.getItem(key) || "[]");
    if (!Array.isArray(names)) names = [];
  } catch (e) {
    names = [];
  }
  function render() {
    var root = document.querySelector("[data-home-tasks]");
    if (!root) return false;
    names.forEach(function (name) {
      if (
        Array.from(root.querySelectorAll("section h2")).some(function (h) {
          return h.textContent.trim() === name;
        })
      )
        return;
      var section = document.createElement("section");
      section.dataset.blockName = name;
      section.style.cssText = "display:flex;flex-direction:column;gap:4px";
      var head = document.createElement("div");
      head.className = "home-block-heading";
      head.tabIndex = 0;
      head.style.cssText =
        "display:flex;gap:8px;align-items:center;justify-content:space-between;padding:0 10px 4px";
      var title = document.createElement("h2");
      title.textContent = name;
      title.style.cssText =
        "margin:0;font-size:14px;line-height:20px;font-weight:700;color:#141414";
      var plus = document.createElement("button");
      plus.type = "button";
      plus.setAttribute("aria-label", "Добавить в блок");
      plus.innerHTML =
        '<svg aria-hidden="true" width="9" height="9" viewBox="0 0 10 10"><path d="M4 0h2v4h4v2H6v4H4V6H0V4h4z"/></svg>';
      head.append(title, plus);
      section.appendChild(head);
      root.appendChild(section);
    });
    return true;
  }
  var press, menu;
  function cancelPress() {
    if (press) clearTimeout(press.timer);
    press = null;
  }
  function closeMenu() {
    if (menu) menu.remove();
    menu = null;
  }
  function showMenu(head) {
    closeMenu();
    var section = head.closest("section");
    var name = head.querySelector("h2").textContent.trim();
    menu = document.createElement("div");
    menu.className = "home-block-menu";
    menu.setAttribute("role", "group");
    menu.setAttribute("aria-label", "Действия с блоком «" + name + "»");
    var hint = document.createElement("span");
    hint.textContent = "Задачи останутся в плане дня";
    var remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Удалить блок";
    remove.onclick = async function () {
      if (sharedBlocks) {
        remove.disabled = true;
        try {
          await assistantJSON("/blocks?name=" + encodeURIComponent(name), "DELETE");
        } catch (error) {
          hint.textContent = error.message;
          remove.disabled = false;
          return;
        }
      }
      names = names.filter(function (item) { return item !== name; });
      if (!sharedBlocks) window.planLocal.setItem(key, JSON.stringify(names));
      section.remove();
      closeMenu();
      document.dispatchEvent(new CustomEvent("home-date-change"));
      document.querySelector("[data-create-block]").focus();
      if (sharedBlocks) loadTasks();
    };
    menu.append(hint, remove);
    head.after(menu);
    remove.focus({ preventScroll: true });
  }
  document.addEventListener("pointerdown", function (e) {
    cancelPress();
    if (menu && !menu.contains(e.target)) closeMenu();
    var head = e.target.closest(".home-block-heading");
    if (!head || e.target.closest("button") || e.button !== 0) return;
    press = { x: e.clientX, y: e.clientY, timer: setTimeout(function () {
      showMenu(head);
      cancelPress();
    }, 550) };
  });
  document.addEventListener("pointermove", function (e) {
    if (press && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 10)
      cancelPress();
  });
  ["pointerup", "pointercancel", "scroll"].forEach(function (type) {
    document.addEventListener(type, cancelPress, true);
  });
  document.addEventListener("contextmenu", function (e) {
    var head = e.target.closest(".home-block-heading");
    if (!head || e.target.closest("button")) return;
    e.preventDefault();
    cancelPress();
    showMenu(head);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") closeMenu();
    if (e.target.matches(".home-block-heading") &&
        (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      showMenu(e.target);
    }
  });
  function open() {
    var existing = document.querySelector("[data-home-block-overlay]");
    if (existing) {
      existing.hidden = false;
      existing.querySelector("input").focus();
      return;
    }
    var overlay = document.createElement("div");
    overlay.className = "home-block-overlay";
    overlay.dataset.homeBlockOverlay = "";
    overlay.innerHTML =
      '<form class="home-block-dialog" role="dialog" aria-modal="true" aria-label="Новый блок дня"><h2>Новый блок дня</h2><input name="blockName" placeholder="Название блока" aria-label="Название блока" maxlength="60" required autocomplete="off"><div class="home-block-actions"><button type="button" data-cancel-block>Отменить</button><button type="submit">Добавить</button></div></form>';
    document.body.appendChild(overlay);
    overlay.querySelector("input").focus();
  }
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-create-block]")) {
      open();
      return;
    }
    var overlay = e.target.closest("[data-home-block-overlay]");
    if (
      overlay &&
      (e.target === overlay || e.target.closest("[data-cancel-block]"))
    ) {
      overlay.querySelector("form").reset();
      overlay.querySelector("input").setCustomValidity("");
      overlay.hidden = true;
    }
  });
  document.addEventListener("submit", async function (e) {
    if (!e.target.matches(".home-block-dialog")) return;
    e.preventDefault();
    var form = e.target,
      name = form.elements.blockName.value.trim();
    if (!name) {
      form.elements.blockName.focus();
      return;
    }
    var root = document.querySelector("[data-home-tasks]");
    if (
      Array.from(root.querySelectorAll("section h2")).some(function (h) {
        return (
          h.textContent.trim().toLocaleLowerCase() === name.toLocaleLowerCase()
        );
      })
    ) {
      form.elements.blockName.setCustomValidity("Такой блок уже есть");
      form.elements.blockName.reportValidity();
      return;
    }
    if (sharedBlocks) {
      const submit = form.querySelector("[type=submit]");
      submit.disabled = true;
      try {
        await assistantJSON("/blocks", "POST", { name });
      } catch (error) {
        form.elements.blockName.setCustomValidity(error.message);
        form.elements.blockName.reportValidity();
        return;
      } finally {
        submit.disabled = false;
      }
    }
    names.push(name);
    try {
      if (!sharedBlocks) window.planLocal.setItem(key, JSON.stringify(names));
    } catch (err) {}
    render();
    document.dispatchEvent(new CustomEvent("home-date-change"));
    form.reset();
    form.closest("[data-home-block-overlay]").hidden = true;
    document.querySelector("[data-create-block]").focus();
  });
  document.addEventListener("input", function (e) {
    if (e.target.name === "blockName") e.target.setCustomValidity("");
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      var overlay = document.querySelector(
        "[data-home-block-overlay]:not([hidden])",
      );
      if (overlay) {
        overlay.hidden = true;
        document.querySelector("[data-create-block]").focus();
      }
    }
  });
  async function refreshBlocks() {
    try {
      const data = await sharedPlannerLocal();
      if (!data) return;
      sharedBlocks = true;
      names = data.blocks;
      document.querySelector(".assistant-link").hidden = false;
      document.querySelectorAll("[data-block-name]").forEach(section => {
        if (!names.includes(section.dataset.blockName)) section.remove();
      });
      render();
      document.dispatchEvent(new CustomEvent("home-date-change"));
    } catch (error) {
      status(error.message, refreshBlocks);
    }
  }
  function init() {
    if (!render()) return false;
    refreshBlocks();
    window.addEventListener("pageshow", event => { if (event.persisted) refreshBlocks(); });
    document.dispatchEvent(new CustomEvent("project-selection-change"));
    return true;
  }
  if (!init()) {
    var obs = new MutationObserver(function () {
      if (init()) obs.disconnect();
    });
    obs.observe(document.documentElement, { childList: true, subtree: true });
  }
})();
