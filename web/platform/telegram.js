(() => {
  "use strict";

  const telegram = window.Telegram?.WebApp;
  const launchData =
    telegram?.initData || sessionStorage.getItem("plan.launch") || "";
  if (telegram?.initData)
    sessionStorage.setItem("plan.launch", telegram.initData);
  telegram?.ready();
  telegram?.expand();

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
      const error = new Error(
        messages[response.status] || "Не удалось выполнить запрос.",
      );
      error.status = response.status;
      throw error;
    }
    return response.json();
  };

  if (launchData && telegram?.isVersionAtLeast("6.1")) {
    const panelActions = [
      ["dialog[open]", null],
      [
        "[data-composer-date-panel]:not([hidden]), [data-composer-project-panel]:not([hidden])",
        "[data-composer-cancel]",
      ],
      ["[data-home-block-overlay]:not([hidden])", "[data-cancel-block]"],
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
