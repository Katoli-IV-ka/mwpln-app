(() => {
  "use strict";

  const telegram = window.Telegram?.WebApp;
  const launchData =
    telegram?.initData || sessionStorage.getItem("plan.launch") || "";
  if (telegram?.initData)
    sessionStorage.setItem("plan.launch", telegram.initData);
  telegram?.ready();
  telegram?.expand();

  const root = document.documentElement;
  const viewport = window.visualViewport;
  const editable = [
    "textarea:not([readonly])",
    'input:not([readonly]):is(:not([type]), [type="text"], [type="number"], [type="search"], [type="tel"], [type="email"], [type="url"], [type="password"])',
    '[contenteditable="true"]',
    '[contenteditable="plaintext-only"]',
  ].join(", ");
  let appHeight = window.innerHeight;
  let appWidth = window.innerWidth;
  let keyboardOpen = false;
  let resizeFrame = 0;

  function updateViewport() {
    resizeFrame = 0;
    const zoomed = viewport && Math.abs(viewport.scale - 1) > 0.02;
    const browserHeight = zoomed
      ? window.innerHeight
      : viewport?.height || window.innerHeight;
    const telegramHeight = launchData && telegram?.viewportHeight;
    const visibleHeight = Math.min(
      window.innerHeight,
      browserHeight,
      telegramHeight || Infinity,
    );
    const sameWidth = window.innerWidth === appWidth;
    const keyboardThreshold = keyboardOpen ? 24 : 90;
    // Keep the screen at its resting height when only the keyboard changes the viewport.
    keyboardOpen =
      sameWidth &&
      !zoomed &&
      appHeight - visibleHeight > keyboardThreshold &&
      (keyboardOpen || document.activeElement?.matches(editable));

    if (!keyboardOpen) appHeight = visibleHeight;
    appWidth = window.innerWidth;
    root.toggleAttribute("data-keyboard-open", keyboardOpen);
    root.style.setProperty("--app-height", appHeight + "px");
    root.style.setProperty("--app-visible-height", visibleHeight + "px");
    const visibleTop = zoomed ? 0 : viewport?.offsetTop || 0;
    root.style.setProperty("--app-visible-top", visibleTop + "px");
    // WKWebView can delay visualViewport scroll events until a gesture ends.
    // Follow its geometry during the gesture as well as keyboard animations.
    if (keyboardOpen && !document.hidden)
      resizeFrame = requestAnimationFrame(updateViewport);
  }

  function scheduleViewportUpdate() {
    if (!resizeFrame) resizeFrame = requestAnimationFrame(updateViewport);
  }

  window.addEventListener("resize", scheduleViewportUpdate);
  window.addEventListener("scroll", scheduleViewportUpdate, { passive: true });
  window.addEventListener("pageshow", scheduleViewportUpdate);
  viewport?.addEventListener("resize", scheduleViewportUpdate);
  viewport?.addEventListener("scroll", scheduleViewportUpdate);
  document.addEventListener("focusin", scheduleViewportUpdate);
  document.addEventListener("focusout", scheduleViewportUpdate);
  document.addEventListener("visibilitychange", scheduleViewportUpdate);
  if (launchData) telegram?.onEvent("viewportChanged", scheduleViewportUpdate);
  updateViewport();

  const localUser = new URLSearchParams(launchData).get("user");
  let namespace = "plan.demo.";
  if (localUser) {
    try {
      namespace = "plan.user." + JSON.parse(localUser).id + ".";
    } catch {}
  }
  window.planLocal = {
    getItem: (key) => localStorage.getItem(namespace + key),
    setItem: (key, value) => localStorage.setItem(namespace + key, value),
  };
  window.planRequest = async function (path, options = {}) {
    const headers = { ...options.headers };
    if (launchData) headers.Authorization = "tma " + launchData;
    let response;
    try {
      response = await fetch(path, { ...options, cache: "no-store", headers });
    } catch {
      throw new Error(
        "Нет связи с сервером. Проверьте подключение и повторите.",
      );
    }
    if (!response.ok) {
      const messages = {
        401: "Откройте приложение заново из Telegram.",
        409: "Задача уже изменена. Обновите список перед правкой.",
        422: "Проверьте название, дату и интервал времени.",
      };
      let detail;
      if (
        path.startsWith("/api/assistant") ||
        (path.startsWith("/api/habits") &&
          [404, 409].includes(response.status)) ||
        (path.startsWith("/api/projects") && response.status === 409)
      ) {
        const payload = await response.json().catch(() => null);
        if (typeof payload?.detail === "string") detail = payload.detail;
      }
      const error = new Error(
        detail || messages[response.status] || "Не удалось выполнить запрос.",
      );
      error.status = response.status;
      throw error;
    }
    if (response.status === 204) return null;
    return options.binary ? response.blob() : response.json();
  };

  if (launchData && telegram?.isVersionAtLeast("6.1")) {
    const panelActions = [
      [".project-color-picker[open]", "summary"],
      ["[data-project-form]:not([hidden])", "[data-project-cancel]"],
      ["[data-project-settings-panel]:not([hidden])", "[data-settings-close]"],
      [".habit-view-overlay:not([hidden])", "[data-view-cancel]"],
      ["[data-habit-settings-panel]:not([hidden])", "[data-habit-settings-close]"],
      ["dialog[open]", null],
      [
        "[data-composer-date-panel]:not([hidden]), [data-composer-project-panel]:not([hidden])",
        "[data-composer-cancel]",
      ],
      ["[data-home-block-overlay]:not([hidden])", "[data-cancel-block]"],
      ["[data-week-goal-overlay]:not([hidden])", "[data-week-goal-cancel]"],
      ["[data-period-panel]:not([hidden])", "[data-period-close]"],
      ["[data-habit-form]:not([hidden])", "[data-habit-cancel]"],
    ];
    function currentPanel() {
      for (const [selector, cancel] of panelActions) {
        const panel = document.querySelector(selector);
        if (panel) return { panel, cancel };
      }
    }
    function updateBack() {
      if (currentPanel()) telegram.BackButton.show();
      else telegram.BackButton.hide();
    }
    telegram.BackButton.onClick(() => {
      const active = currentPanel();
      if (!active) return;
      if (active.cancel) active.panel.querySelector(active.cancel)?.click();
      else active.panel.close();
    });
    new MutationObserver(updateBack).observe(document.body, {
      attributes: true,
      attributeFilter: ["hidden", "open"],
      childList: true,
      subtree: true,
    });
    updateBack();
  }
})();

window.planDate = (date) =>
  [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
// A tap on the backdrop after typing should only dismiss the keyboard.
(() => {
  const panels =
    ".habit-view-overlay,.habit-add-panel,.project-add-panel,.home-block-overlay,.composer-popover";
  const dirty = new WeakSet();
  let protectedPanel;
  document.addEventListener(
    "input",
    (event) => {
      if (
        event.target.closest(panels) &&
        event.target.matches(
          "textarea, input:not([type=checkbox]), [contenteditable]",
        )
      )
        dirty.add(event.target);
    },
    true,
  );
  document.addEventListener(
    "pointerdown",
    (event) => {
      protectedPanel = null;
      const field = document.activeElement;
      const panel = field?.closest(panels);
      if (!panel || field.contains(event.target) || !dirty.has(field)) return;
      dirty.delete(field);
      if (event.target === panel) {
        protectedPanel = panel;
        event.preventDefault();
      }
      field.blur();
    },
    true,
  );
  document.addEventListener(
    "click",
    (event) => {
      if (event.target === protectedPanel) {
        event.stopImmediatePropagation();
        event.preventDefault();
      }
      protectedPanel = null;
    },
    true,
  );
})();
